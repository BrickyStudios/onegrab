"""Incremental synchronization of OneNote notebooks from SharePoint."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from threading import Event as ThreadingEvent
from urllib.parse import quote

from onegrab.models import DiscoveredNotebook, Event, RemoteFile, SyncPlan, SyncResult
from onegrab.sharepoint import notebook_files
from onegrab.transport import AuthExpired, Transport


def slugify(name: str) -> str:
    """Convert a notebook name to a filesystem-safe slug."""
    s = re.sub(r"[^a-zA-Z0-9]+", "-", name.lower()).strip("-")
    return s or "notebook"


def resolve_slug(out_dir: Path, nb: DiscoveredNotebook) -> str:
    """Resolve a unique folder slug under out_dir for nb."""
    base = slugify(nb.name)
    candidate = base
    counter = 2

    while True:
        nb_json_file = out_dir / candidate / "notebook.json"
        if not nb_json_file.is_file():
            return candidate

        try:
            data = json.loads(nb_json_file.read_text(encoding="utf-8"))
            if data.get("site_url") == nb.site_url and data.get("folder") == nb.folder:
                return candidate
        except (json.JSONDecodeError, OSError):
            return candidate

        candidate = f"{base}-{counter}"
        counter += 1


def safe_join(base: Path, rel: str) -> Path:
    """Safely join rel to base path, preventing directory traversal."""
    if not rel or "\0" in rel:
        raise ValueError(f"Invalid path: {rel!r}")

    rel_path = Path(rel)
    if rel_path.is_absolute() or rel.startswith("/") or rel.startswith("\\"):
        raise ValueError(f"Absolute paths not allowed: {rel!r}")

    for part in rel_path.parts:
        if part == "..":
            raise ValueError(f"Directory traversal not allowed: {rel!r}")

    base_resolved = base.resolve()
    target = (base / rel_path).resolve()

    try:
        target.relative_to(base_resolved)
    except ValueError:
        raise ValueError(f"Path escapes base directory: {rel!r}") from None

    return target


def plan(remote: list[RemoteFile], local: dict[str, dict]) -> SyncPlan:
    """Compare remote files against local index to produce a SyncPlan."""
    sync_plan = SyncPlan()

    for r in remote:
        loc = local.get(r.rel)
        if loc is None:
            sync_plan.new.append(r)
        else:
            loc_size = int(loc.get("size", loc.get("bytes", 0)))
            loc_mod = str(loc.get("modified") or "")

            if loc_size == r.size and (not loc_mod or not r.modified or loc_mod == r.modified):
                sync_plan.unchanged.append(r)
            else:
                sync_plan.changed.append(r)

    remote_rels = {r.rel for r in remote}
    sync_plan.vanished = sorted(rel for rel in local if rel not in remote_rels)
    return sync_plan


def load_index(raw_dir: Path) -> dict[str, dict]:
    """Load raw/index.json into a dict mapping rel -> file dict."""
    index_file = raw_dir / "index.json"
    if not index_file.is_file():
        return {}

    try:
        data = json.loads(index_file.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return {
                str(item["rel"]): item
                for item in data
                if isinstance(item, dict) and item.get("rel")
            }
    except (json.JSONDecodeError, OSError):
        pass
    return {}


def save_index(raw_dir: Path, files: list[RemoteFile] | list[dict]) -> None:
    """Atomically save index.json in raw_dir containing only files present on disk."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    entries: list[dict] = []

    for f in files:
        if isinstance(f, RemoteFile):
            rel = f.rel
            size = f.size
            modified = f.modified
        else:
            rel = str(f.get("rel") or "")
            size = int(f.get("size", f.get("bytes", 0)))
            modified = str(f.get("modified") or "")

        if not rel:
            continue

        target = raw_dir / rel
        if target.is_file():
            entries.append({"rel": rel, "size": size, "modified": modified})

    entries.sort(key=lambda item: item["rel"])

    tmp_file = raw_dir / f"index.json.tmp.{os.getpid()}"
    try:
        tmp_file.write_text(json.dumps(entries, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp_file, raw_dir / "index.json")
    finally:
        if tmp_file.exists():
            tmp_file.unlink()


def sync_notebook(
    transport: Transport,
    nb: DiscoveredNotebook,
    out_dir: Path,
    *,
    include_recycle_bin: bool = False,
    only_check: bool = False,
    progress: Callable[[Event], None] | None = None,
    cancel: ThreadingEvent | None = None,
) -> SyncResult:
    """Incrementally download remote files for a notebook into out_dir."""
    slug = resolve_slug(out_dir, nb)
    nb_dir = out_dir / slug
    raw_dir = nb_dir / "raw"

    # Refresh listing
    try:
        remote = notebook_files(
            transport, nb.site_url, nb.folder, include_recycle_bin=include_recycle_bin
        )
    except AuthExpired:
        remote = []

    if not remote and (nb.files or load_index(raw_dir)):
        refreshed = transport.refresh_login(nb.site_url)
        if refreshed:
            try:
                remote = notebook_files(
                    transport, nb.site_url, nb.folder, include_recycle_bin=include_recycle_bin
                )
            except AuthExpired:
                remote = []
        if not remote:
            return SyncResult(
                notebook=nb.name,
                slug=slug,
                downloaded=0,
                unchanged=0,
                vanished=0,
                converted=0,
                failed_sections=[],
                errors=["No sections found - login expired or site no longer shared?"],
                login_expired=True,
                cancelled=False,
            )

    local = load_index(raw_dir)
    sync_plan = plan(remote, local)

    sec_new = [r for r in sync_plan.new if r.kind == "section"]
    sec_changed = [r for r in sync_plan.changed if r.kind == "section"]
    sec_unchanged = [r for r in sync_plan.unchanged if r.kind == "section"]
    sec_vanished = [rel for rel in sync_plan.vanished if rel.lower().endswith(".one")]
    sec_to_download = sec_new + sec_changed

    if progress:
        progress(
            Event(
                "plan",
                notebook=nb.name,
                total=len(sec_to_download),
                message=(
                    f"{len(sec_new)} new, {len(sec_changed)} changed, "
                    f"{len(sec_unchanged)} unchanged"
                ),
            )
        )

    if sec_vanished and progress:
        progress(
            Event(
                "warning",
                notebook=nb.name,
                message=f"{len(sec_vanished)} vanished remote files kept on disk",
            )
        )

    if only_check:
        return SyncResult(
            notebook=nb.name,
            slug=slug,
            downloaded=0,
            unchanged=len(sec_unchanged),
            vanished=len(sec_vanished),
            converted=0,
            to_download=len(sec_to_download),
            new=len(sec_new),
            changed=len(sec_changed),
            failed_sections=[],
            errors=[],
            login_expired=False,
            cancelled=False,
        )

    raw_dir.mkdir(parents=True, exist_ok=True)
    downloaded = 0
    errors: list[str] = []
    cancelled = False
    login_expired = False
    to_download = [r for r in sync_plan.to_download if r.kind == "section"] + [
        r for r in sync_plan.to_download if r.kind != "section"
    ]

    for d in to_download:
        if cancel and cancel.is_set():
            cancelled = True
            break

        target = safe_join(raw_dir, d.rel)
        target.parent.mkdir(parents=True, exist_ok=True)

        q_path = quote(d.path.replace("'", "''"), safe="/")
        file_url = f"{nb.site_url}/_api/web/GetFileByServerRelativeUrl('{q_path}')/$value"

        data: bytes | None = None
        try:
            data = transport.get_bytes(file_url)
        except AuthExpired:
            if transport.refresh_login(nb.site_url):
                try:
                    data = transport.get_bytes(file_url)
                except AuthExpired:
                    login_expired = True
                    errors.append(f"{d.rel}: login expired")
                    break
                except Exception as exc:
                    errors.append(f"{d.rel}: {exc}")
                    continue
            else:
                login_expired = True
                errors.append(f"{d.rel}: login expired")
                break
        except Exception as exc:
            errors.append(f"{d.rel}: {exc}")
            continue

        tmp_target = target.with_suffix(target.suffix + f".tmp.{os.getpid()}")
        try:
            tmp_target.write_bytes(data)
            os.replace(tmp_target, target)
            if d.kind == "section":
                downloaded += 1
        finally:
            if tmp_target.exists():
                tmp_target.unlink()

        if progress and d.kind == "section":
            progress(
                Event(
                    "download",
                    notebook=nb.name,
                    section=d.rel,
                    done=downloaded,
                    total=len(sec_to_download),
                )
            )

    save_index(raw_dir, remote)

    last_sync = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    nb_json_file = nb_dir / "notebook.json"
    nb_json_file.write_text(
        json.dumps(
            {
                "name": nb.name,
                "slug": slug,
                "site_url": nb.site_url,
                "folder": nb.folder,
                "last_sync": last_sync,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    return SyncResult(
        notebook=nb.name,
        slug=slug,
        downloaded=downloaded,
        unchanged=len(sec_unchanged),
        vanished=len(sec_vanished),
        converted=0,
        failed_sections=[],
        errors=errors,
        login_expired=login_expired,
        cancelled=cancelled,
    )
