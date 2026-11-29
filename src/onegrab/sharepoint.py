"""SharePoint / OneDrive REST API client and discovery."""

from __future__ import annotations

import collections
import re
from urllib.parse import quote, unquote, urlsplit

from onegrab.models import DiscoveredNotebook, RemoteFile
from onegrab.transport import AuthExpired, Transport, TransportError

SKIP_FOLDERS = frozenset({"Forms", "Templates", "Templates (de-DE)", "_catalogs", "_private"})


def split_url(url: str) -> tuple[str, str, str]:
    """Split a SharePoint/OneDrive URL into (tenant_url, web_path, folder_path).

    Rules:
    - tenant_url = scheme://host (no trailing slash)
    - Strip sharing-link prefixes: leading path segments matching ^:[a-z]:$ plus following
      segment (r, s, g, t)
    - web_path = first two segments if first is sites, teams, or personal (case-insensitive),
      else ""
    - folder_path = everything after web path, dropping query/fragment and any segment
      starting with _layouts/_api or Doc.aspx, URL-decoded, no leading/trailing slash,
      "" if none.
    """
    parts = urlsplit(url)
    if not parts.scheme or not parts.netloc:
        raise ValueError(f"Invalid URL: {url}")

    tenant_url = f"{parts.scheme}://{parts.netloc}".rstrip("/")
    raw_path = parts.path.strip("/")
    if not raw_path:
        return tenant_url, "", ""

    raw_segments = [s for s in raw_path.split("/") if s]

    # Strip sharing-link prefixes, e.g. /:o:/r/...
    if (
        len(raw_segments) >= 2
        and re.match(r"^:[a-z]:$", raw_segments[0], re.IGNORECASE)
        and raw_segments[1].lower() in {"r", "s", "g", "t"}
    ):
        raw_segments = raw_segments[2:]

    if not raw_segments:
        return tenant_url, "", ""

    # Check for web path (sites, teams, personal)
    first_seg = raw_segments[0].lower()
    if first_seg in {"sites", "teams", "personal"} and len(raw_segments) >= 2:
        web_path = f"/{raw_segments[0]}/{raw_segments[1]}"
        remaining = raw_segments[2:]
    else:
        web_path = ""
        remaining = raw_segments

    # Check folder segments
    folder_segments: list[str] = []
    for seg in remaining:
        seg_lower = seg.lower()
        if seg_lower.startswith(("_layouts", "_api", "doc.aspx")):
            break
        folder_segments.append(unquote(seg))

    folder_path = "/".join(folder_segments).strip("/")
    return tenant_url, web_path, folder_path


def api_folder(
    transport: Transport, site_url: str, folder_server_rel: str
) -> tuple[list[dict], list[dict]]:
    """Return (files, folders) in folder_server_rel via SharePoint REST API."""
    q = quote(folder_server_rel.replace("'", "''"), safe="/")
    files_url = (
        f"{site_url}/_api/web/GetFolderByServerRelativeUrl('{q}')/Files"
        "?$select=Name,ServerRelativeUrl,Length,TimeLastModified"
    )
    folders_url = (
        f"{site_url}/_api/web/GetFolderByServerRelativeUrl('{q}')/Folders"
        "?$select=Name,ServerRelativeUrl"
    )

    def fetch_all(url: str) -> list[dict]:
        items: list[dict] = []
        current_url: str | None = url

        while current_url:
            attempts = 2
            data = None
            for attempt in range(attempts):
                try:
                    data = transport.get_json(current_url)
                    break
                except AuthExpired:
                    raise
                except TransportError:
                    if attempt == attempts - 1:
                        raise

            if not data or not isinstance(data, dict):
                break

            val = data.get("value")
            if isinstance(val, list):
                items.extend(val)

            next_link = data.get("odata.nextLink") or data.get("@odata.nextLink")
            if not next_link:
                break
            if next_link.startswith("http://") or next_link.startswith("https://"):
                current_url = next_link
            elif next_link.startswith("/"):
                parts = urlsplit(site_url)
                tenant = f"{parts.scheme}://{parts.netloc}"
                current_url = f"{tenant}{next_link}"
            else:
                current_url = f"{site_url}/{next_link}"

        return items

    files = fetch_all(files_url)
    folders = fetch_all(folders_url)
    return files, folders


def list_libraries(transport: Transport, site_url: str) -> list[str]:
    """Return server-relative root folders of non-hidden document libraries."""
    filter_q = quote("BaseTemplate eq 101 and Hidden eq false")
    select_q = quote("Title,RootFolder/ServerRelativeUrl")
    expand_q = quote("RootFolder")
    url = f"{site_url}/_api/web/lists?$filter={filter_q}&$select={select_q}&$expand={expand_q}"

    skipped = {"Form Templates", "Style Library", "Site Pages"}
    libraries: list[str] = []

    current_url: str | None = url
    while current_url:
        try:
            data = transport.get_json(current_url)
        except AuthExpired:
            raise
        except TransportError:
            break

        if not data or not isinstance(data, dict):
            break

        val = data.get("value", [])
        for item in val:
            title = item.get("Title") or ""
            if title in skipped:
                continue
            rf = item.get("RootFolder")
            if isinstance(rf, dict) and rf.get("ServerRelativeUrl"):
                libraries.append(rf["ServerRelativeUrl"])

        next_link = data.get("odata.nextLink") or data.get("@odata.nextLink")
        if not next_link:
            break
        if next_link.startswith("http://") or next_link.startswith("https://"):
            current_url = next_link
        elif next_link.startswith("/"):
            parts = urlsplit(site_url)
            tenant = f"{parts.scheme}://{parts.netloc}"
            current_url = f"{tenant}{next_link}"
        else:
            current_url = f"{site_url}/{next_link}"

    return libraries


def notebook_files(
    transport: Transport, site_url: str, folder: str, *, include_recycle_bin: bool = False
) -> list[RemoteFile]:
    """Collect all *.one and *.onetoc2 files below folder recursively."""
    prefix = folder.rstrip("/") + "/"
    unquoted_prefix = unquote(prefix).rstrip("/") + "/"

    result: list[RemoteFile] = []
    queue = collections.deque([folder])
    visited = {folder}

    while queue:
        current = queue.popleft()
        try:
            files, subfolders = api_folder(transport, site_url, current)
        except AuthExpired:
            raise
        except TransportError:
            continue

        for f in files:
            name = str(f.get("Name") or "")
            lower_name = name.lower()
            if lower_name.endswith(".one"):
                kind = "section"
            elif lower_name.endswith(".onetoc2"):
                kind = "toc"
            else:
                continue

            server_rel = str(f.get("ServerRelativeUrl") or "")
            unquoted_file = unquote(server_rel)
            if unquoted_file.startswith(unquoted_prefix):
                rel = unquoted_file[len(unquoted_prefix) :]
            elif server_rel.startswith(prefix):
                rel = unquote(server_rel[len(prefix) :])
            else:
                rel = unquote(server_rel.split("/")[-1])
            rel = rel.lstrip("/")
            result.append(
                RemoteFile(
                    path=server_rel,
                    rel=rel,
                    size=int(f.get("Length") or 0),
                    modified=str(f.get("TimeLastModified") or ""),
                    kind=kind,
                )
            )

        for subf in subfolders:
            sub_name = str(subf.get("Name") or "")
            if sub_name in SKIP_FOLDERS:
                continue
            if not include_recycle_bin and sub_name == "OneNote_RecycleBin":
                continue
            sub_path = str(subf.get("ServerRelativeUrl") or "")
            if sub_path and sub_path not in visited:
                visited.add(sub_path)
                queue.append(sub_path)

    return sorted(result, key=lambda f: f.rel)


def discover(
    transport: Transport, url: str, *, include_recycle_bin: bool = False, max_depth: int = 8
) -> list[DiscoveredNotebook]:
    """Discover notebooks at SharePoint/OneDrive site."""
    tenant_url, web_path, folder_path = split_url(url)
    site_url = tenant_url + web_path

    if folder_path:
        if folder_path.startswith(web_path):
            start_folder = folder_path if folder_path.startswith("/") else f"/{folder_path}"
        else:
            combined = f"{web_path}/{folder_path}".replace("//", "/")
            start_folder = combined if combined.startswith("/") else f"/{combined}"
        start_folders = [start_folder.rstrip("/")]
    else:
        start_folders = list_libraries(transport, site_url)

    discovered: list[DiscoveredNotebook] = []
    # Queue items: (folder_server_rel, depth, library_root)
    queue: collections.deque[tuple[str, int, str]] = collections.deque()
    visited: set[str] = set()

    for sf in start_folders:
        visited.add(sf)
        queue.append((sf, 0, sf))

    # To support fallback rule 4: track top-level folders and folders checked
    top_level_candidates: list[str] = []

    while queue:
        current_folder, depth, lib_root = queue.popleft()
        try:
            files, subfolders = api_folder(transport, site_url, current_folder)
        except AuthExpired:
            raise
        except TransportError:
            continue

        has_onetoc2 = any(str(f.get("Name") or "").lower().endswith(".onetoc2") for f in files)
        if has_onetoc2:
            # Rule 3: Found notebook! Do not recurse into subfolders.
            files_list = notebook_files(
                transport, site_url, current_folder, include_recycle_bin=include_recycle_bin
            )
            folder_name = unquote(current_folder).rstrip("/").split("/")[-1]
            section_count = sum(1 for f in files_list if f.kind == "section")
            discovered.append(
                DiscoveredNotebook(
                    name=folder_name,
                    site_url=site_url,
                    folder=current_folder,
                    sections=section_count,
                    size=sum(f.size for f in files_list),
                    files=files_list,
                )
            )
            continue

        # If not a notebook, continue BFS
        if depth < max_depth:
            for subf in subfolders:
                sub_name = str(subf.get("Name") or "")
                if sub_name in SKIP_FOLDERS:
                    continue
                if not include_recycle_bin and sub_name == "OneNote_RecycleBin":
                    continue
                sub_path = str(subf.get("ServerRelativeUrl") or "")
                if sub_path and sub_path not in visited:
                    visited.add(sub_path)
                    queue.append((sub_path, depth + 1, lib_root))
                    if depth == 0:
                        top_level_candidates.append(sub_path)

    # Fallback (Rule 4 & 6): only if step 3 found nothing at all
    if not discovered:
        # Check start_folders themselves if specific folder was targeted or top-level candidates
        candidates = top_level_candidates if not folder_path else start_folders
        if not candidates and start_folders:
            candidates = start_folders

        for cand in candidates:
            cand_files = notebook_files(
                transport, site_url, cand, include_recycle_bin=include_recycle_bin
            )
            cand_sections = sum(1 for f in cand_files if f.kind == "section")
            if cand_sections:
                cand_name = unquote(cand).rstrip("/").split("/")[-1]
                discovered.append(
                    DiscoveredNotebook(
                        name=cand_name,
                        site_url=site_url,
                        folder=cand,
                        sections=cand_sections,
                        size=sum(f.size for f in cand_files),
                        files=cand_files,
                    )
                )

    discovered.sort(key=lambda nb: nb.name)
    return discovered
