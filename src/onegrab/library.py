"""Library index, manifest generation, and FTS5 search."""

from __future__ import annotations

import collections
import html
import json
import re
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from onegrab.markdown import page_to_markdown, section_pages_with_levels
from onegrab.models import Event, NotebookInfo, SearchHit
from onegrab.sync import load_index
from onegrab.toc import load_toc_data, order_sections


def _escape_snippet(snippet: str) -> str:
    """HTML-escape snippet text while preserving <mark> and </mark> tags."""
    parts = re.split(r"(</?mark>)", snippet)
    escaped = [html.escape(p) if p not in ("<mark>", "</mark>") else p for p in parts]
    return "".join(escaped)


_META_TAG_RE = re.compile(r"<meta\b[^>]*>", re.IGNORECASE)
_META_NAME_RE = re.compile(r"""\bname\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
_META_CONTENT_RE = re.compile(r"""\bcontent\s*=\s*["']([^"']+)["']""", re.IGNORECASE)


def parse_page_dates_from_html(html_head: str) -> tuple[str | None, str | None]:
    """Extract X-Created-Time and X-Updated-Time as local YYYY-MM-DD strings."""
    created: str | None = None
    updated: str | None = None
    for tag in _META_TAG_RE.findall(html_head[:4096]):
        name_m = _META_NAME_RE.search(tag)
        content_m = _META_CONTENT_RE.search(tag)
        if not name_m or not content_m:
            continue
        name = name_m.group(1)
        if name not in ("X-Created-Time", "X-Updated-Time"):
            continue
        try:
            ts = int(content_m.group(1).strip())
            iso = datetime.fromtimestamp(ts).date().isoformat()
        except (ValueError, OverflowError, OSError):
            iso = None
        if name == "X-Created-Time":
            created = iso
        else:
            updated = iso
    return created, updated


def _read_page_dates(html_file: Path) -> tuple[str | None, str | None]:
    try:
        with html_file.open("r", encoding="utf-8", errors="replace") as fh:
            head = fh.read(4096)
    except OSError:
        return None, None
    return parse_page_dates_from_html(head)


def build(
    out_dir: Path, slug: str, progress: Callable[[Event], None] | None = None
) -> dict:
    """Build markdown files, manifest.json, and search.db for notebook slug."""
    nb_dir = Path(out_dir) / slug
    raw_dir = nb_dir / "raw"
    convert_json_path = nb_dir / "convert.json"
    nb_json_path = nb_dir / "notebook.json"

    nb_name = slug
    if nb_json_path.is_file():
        try:
            nb_data = json.loads(nb_json_path.read_text(encoding="utf-8"))
            nb_name = str(nb_data.get("name") or slug)
        except (json.JSONDecodeError, OSError):
            pass

    convert_state: dict[str, dict] = {}
    if convert_json_path.is_file():
        try:
            loaded = json.loads(convert_json_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                convert_state = loaded
        except (json.JSONDecodeError, OSError):
            pass

    index = load_index(raw_dir)
    toc_order, toc_colors = load_toc_data(
        nb_dir, raw_dir, index, progress=progress, slug=slug
    )
    sections_out: list[dict] = []

    for rel in sorted(index.keys()):
        if not rel.lower().endswith(".one"):
            continue
        state = convert_state.get(rel, {})
        is_converted = bool(state.get("ok"))
        err = str(state.get("error") or "")
        rel_path = Path(rel)
        stem = rel_path.stem

        if str(rel_path.parent) == ".":
            group = ""
            rel_dir_prefix = ""
            html_dir = nb_dir / "html"
        else:
            group = str(rel_path.parent)
            rel_dir_prefix = f"{group}/"
            html_dir = nb_dir / "html" / group

        pages_out: list[dict] = []
        if is_converted:
            pages_found = section_pages_with_levels(html_dir, stem)
            seen_filenames: collections.Counter[str] = collections.Counter()
            for page_title, html_file, level in pages_found:
                safe_title = re.sub(r'[\\/*?:"<>|]', "_", page_title).strip() or stem
                safe_title = safe_title[:120]
                count = seen_filenames[safe_title]
                seen_filenames[safe_title] += 1
                if count == 0:
                    fn = f"{safe_title}.md"
                else:
                    fn = f"{safe_title} ({count + 1}).md"

                md_dir = nb_dir / "md" / group / stem if group else nb_dir / "md" / stem
                md_dir.mkdir(parents=True, exist_ok=True)
                md_path = md_dir / fn

                assets_dir = html_dir / stem
                md_content, meta = page_to_markdown(html_file, page_title, assets_dir)
                md_path.write_text(md_content, encoding="utf-8")
                created, updated = _read_page_dates(html_file)

                pages_out.append(
                    {
                        "title": page_title,
                        "level": level,
                        "html": f"html/{rel_dir_prefix}{stem}/{html_file.name}",
                        "md": f"md/{rel_dir_prefix}{stem}/{fn}",
                        "images": len(meta["images"]),
                        "attachments": len(meta["attachments"]),
                        "ink": meta["ink"],
                        "chars": len(md_content),
                        "created": created,
                        "updated": updated,
                    }
                )

        raw_meta = index.get(rel, {})
        raw_color = toc_colors.get(rel)
        color = raw_color if isinstance(raw_color, str) and raw_color else None
        sections_out.append(
            {
                "rel": rel,
                "name": stem,
                "group": group,
                "color": color,
                "converted": is_converted,
                "error": err,
                "modified": str(raw_meta.get("modified") or ""),
                "bytes": int(raw_meta.get("size", raw_meta.get("bytes", 0))),
                "pages": pages_out,
            }
        )

    sections_out = order_sections(sections_out, toc_order)

    built_time = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest_data = {
        "name": nb_name,
        "slug": slug,
        "built": built_time,
        "sections": sections_out,
    }

    manifest_path = nb_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest_data, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # Rebuild search.db
    db_path = nb_dir / "search.db"
    conn = sqlite3.connect(str(db_path))
    try:
        with conn:
            conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS pages USING fts5(
                    slug UNINDEXED,
                    section UNINDEXED,
                    title,
                    body,
                    md UNINDEXED,
                    html UNINDEXED,
                    tokenize='unicode61 remove_diacritics 2'
                )
                """
            )
            conn.execute("DELETE FROM pages")

            for s in sections_out:
                for p in s["pages"]:
                    page_md_file = nb_dir / p["md"]
                    body_text = ""
                    if page_md_file.is_file():
                        body_text = page_md_file.read_text(
                            encoding="utf-8", errors="replace"
                        )
                        # The title has its own column; drop the "# title" heading line.
                        if body_text.startswith("# "):
                            body_text = body_text.split("\n", 1)[-1].lstrip()

                    conn.execute(
                        """
                        INSERT INTO pages(slug, section, title, body, md, html)
                        VALUES(?, ?, ?, ?, ?, ?)
                        """,
                        (slug, s["name"], p["title"], body_text, p["md"], p["html"]),
                    )
    finally:
        conn.close()

    if progress:
        progress(Event("index", notebook=slug, message="Search index rebuilt"))

    return manifest_data


def list_notebooks(out_dir: Path) -> list[NotebookInfo]:
    """List all notebooks in out_dir."""
    out_path = Path(out_dir)
    if not out_path.is_dir():
        return []

    notebooks: list[NotebookInfo] = []
    for sub in sorted(out_path.iterdir()):
        if not sub.is_dir():
            continue
        nb_json_file = sub / "notebook.json"
        if not nb_json_file.is_file():
            continue

        try:
            nb_data = json.loads(nb_json_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue

        name = str(nb_data.get("name") or sub.name)
        slug = str(nb_data.get("slug") or sub.name)
        site_url = str(nb_data.get("site_url") or "")
        folder = str(nb_data.get("folder") or "")
        last_sync = nb_data.get("last_sync")

        raw_index = load_index(sub / "raw")
        size = sum(int(item.get("size", item.get("bytes", 0))) for item in raw_index.values())

        manifest_file = sub / "manifest.json"
        sections_count = sum(1 for rel in raw_index if rel.lower().endswith(".one"))
        pages_count = 0
        if manifest_file.is_file():
            try:
                m_data = json.loads(manifest_file.read_text(encoding="utf-8"))
                m_sections = m_data.get("sections")
                if isinstance(m_sections, list):
                    sections_count = len(m_sections)
                    pages_count = sum(
                        len(s.get("pages", [])) for s in m_sections if isinstance(s, dict)
                    )
            except (json.JSONDecodeError, OSError):
                pass

        full_url = ""
        if site_url:
            parts = urlsplit(site_url)
            tenant = f"{parts.scheme}://{parts.netloc}" if parts.scheme and parts.netloc else ""
            if tenant and folder:
                full_url = f"{tenant}/{folder.lstrip('/')}"
            else:
                full_url = site_url

        notebooks.append(
            NotebookInfo(
                name=name,
                slug=slug,
                site_url=site_url,
                folder=folder,
                last_sync=last_sync,
                sections=sections_count,
                pages=pages_count,
                size=size,
                url=full_url,
            )
        )

    notebooks.sort(key=lambda nb: nb.name)
    return notebooks


def search(
    out_dir: Path, query: str, *, slug: str | None = None, limit: int = 30
) -> list[SearchHit]:
    """Search pages using SQLite FTS5 across notebooks."""
    tokens = query.strip().split()
    if not tokens:
        return []

    # Build safe FTS5 query
    parts: list[str] = []
    for t in tokens[:-1]:
        esc = t.replace('"', '""')
        parts.append(f'"{esc}"')
    last_esc = tokens[-1].replace('"', '""')
    parts.append(f'"{last_esc}"*')

    fts5_query = " AND ".join(parts)

    out_path = Path(out_dir)
    if slug is not None:
        db_candidates = [out_path / slug / "search.db"]
    else:
        db_candidates = sorted(out_path.glob("*/search.db"))

    hits: list[SearchHit] = []

    for db_file in db_candidates:
        if not db_file.is_file():
            continue

        nb_dir = db_file.parent
        nb_slug = nb_dir.name
        nb_name = nb_slug
        nb_json_file = nb_dir / "notebook.json"
        if nb_json_file.is_file():
            try:
                nb_data = json.loads(nb_json_file.read_text(encoding="utf-8"))
                nb_name = str(nb_data.get("name") or nb_slug)
            except (json.JSONDecodeError, OSError):
                pass

        conn = sqlite3.connect(str(db_file))
        try:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT slug, section, title,
                       snippet(pages, 3, '<mark>', '</mark>', '…', 12),
                       md, html
                FROM pages
                WHERE pages MATCH ?
                ORDER BY rank
                LIMIT ?
                """,
                (fts5_query, limit - len(hits)),
            )
            for r_slug, r_sec, r_title, r_snip, r_md, r_html in cur.fetchall():
                escaped_snip = _escape_snippet(r_snip or "")
                hits.append(
                    SearchHit(
                        notebook=nb_name,
                        slug=r_slug,
                        section=r_sec,
                        title=r_title,
                        snippet=escaped_snip,
                        md_path=f"{nb_slug}/{r_md}",
                        html_path=f"{nb_slug}/{r_html}",
                    )
                )
                if len(hits) >= limit:
                    break
        except sqlite3.OperationalError:
            # Table might not exist or invalid query
            pass
        finally:
            conn.close()

        if len(hits) >= limit:
            break

    return hits
