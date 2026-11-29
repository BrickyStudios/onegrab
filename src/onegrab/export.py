"""Section selection and export to standalone HTML / Markdown folders."""

from __future__ import annotations

import html
import json
import re
import shutil
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import quote

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _coerce_date(val: date | str | None) -> date | None:
    if val is None:
        return None
    if isinstance(val, date):
        return val
    if not isinstance(val, str) or not _ISO_DATE_RE.match(val):
        raise ValueError(f"Invalid ISO date: {val!r}")
    return date.fromisoformat(val)


def _page_in_range(page: dict, d_from: date | None, d_until: date | None) -> bool:
    for key in ("created", "updated"):
        raw = page.get(key)
        if not isinstance(raw, str) or not _ISO_DATE_RE.match(raw):
            continue
        try:
            d = date.fromisoformat(raw)
        except ValueError:
            continue
        if (d_from is None or d >= d_from) and (d_until is None or d < d_until):
            return True
    return False


def _section_matches_prefix(rel: str, prefix: str) -> bool:
    if not prefix:
        return False
    if rel == prefix or rel == f"{prefix}.one":
        return True
    trimmed = prefix.rstrip("/")
    return bool(trimmed) and rel.startswith(f"{trimmed}/")


def select_sections(
    manifest: dict,
    *,
    prefixes: Sequence[str] = (),
    date_from: date | str | None = None,
    date_until: date | str | None = None,
) -> list[str]:
    """Select converted section rels matching prefixes or [date_from, date_until)."""
    d_from = _coerce_date(date_from)
    d_until = _coerce_date(date_until)
    clean_prefixes = [p for p in prefixes if p]
    has_prefixes = len(clean_prefixes) > 0
    has_dates = d_from is not None or d_until is not None

    if not has_prefixes and not has_dates:
        return []

    selected: list[str] = []
    for sec in manifest.get("sections", []):
        if not isinstance(sec, dict) or not sec.get("converted"):
            continue
        rel = str(sec.get("rel") or "")
        if not rel:
            continue

        matched = False
        if has_prefixes and any(_section_matches_prefix(rel, p) for p in clean_prefixes):
            matched = True
        if not matched and has_dates:
            for page in sec.get("pages", []):
                if isinstance(page, dict) and _page_in_range(page, d_from, d_until):
                    matched = True
                    break

        if matched:
            selected.append(rel)

    return selected


def _copy_file(src: Path, dst: Path) -> int:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return dst.stat().st_size


def _copy_tree(src_dir: Path, dst_dir: Path) -> tuple[int, int]:
    files = 0
    total_bytes = 0
    if not src_dir.is_dir():
        return 0, 0
    for item in sorted(src_dir.rglob("*")):
        if item.is_file():
            rel = item.relative_to(src_dir)
            total_bytes += _copy_file(item, dst_dir / rel)
            files += 1
    return files, total_bytes


def _render_export_index(
    nb_name: str,
    exported_at: str,
    sections: list[dict],
    formats: set[str],
) -> str:
    esc_title = html.escape(f"{nb_name} — export")
    esc_name = html.escape(nb_name)
    esc_date = html.escape(exported_at)

    section_blocks: list[str] = []
    for sec in sections:
        group = str(sec.get("group") or "")
        sec_name = str(sec.get("name") or "")
        group_html = (
            f'<div class="group">{html.escape(group)}</div>' if group else ""
        )
        items_html: list[str] = []
        for page in sec.get("pages", []):
            p_title = html.escape(str(page.get("title") or "Untitled"))
            rel_href = (
                str(page.get("html") or "") if "html" in formats else str(page.get("md") or "")
            )
            href_attr = html.escape(quote(rel_href, safe="/"), quote=True)
            created = page.get("created")
            updated = page.get("updated")
            dates_parts: list[str] = []
            if created:
                dates_parts.append(f"created {html.escape(str(created))}")
            if updated:
                dates_parts.append(f"updated {html.escape(str(updated))}")
            dates_str = (
                f'<span class="dates">{" · ".join(dates_parts)}</span>' if dates_parts else ""
            )
            items_html.append(
                f'<li><a href="{href_attr}">{p_title}</a>{dates_str}</li>'
            )

        pages_ul = (
            f"<ul>{''.join(items_html)}</ul>" if items_html else "<p class='empty'>No pages</p>"
        )
        section_blocks.append(
            f"<section class='sec'>{group_html}<h2>{html.escape(sec_name)}</h2>{pages_ul}</section>"
        )

    body_sections = "\n".join(section_blocks)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc_title}</title>
  <style>
    :root {{ color-scheme: light dark; }}
    body {{
      font-family: system-ui, "Segoe UI", Roboto, sans-serif;
      max-width: 860px;
      margin: 2rem auto;
      padding: 0 1.25rem;
      line-height: 1.5;
      color: #151830;
      background: #F2F3F8;
    }}
    @media (prefers-color-scheme: dark) {{
      body {{ color: #E8EAF6; background: #0E1120; }}
      .sec {{ background: #171B30 !important; border-color: #2A3050 !important; }}
      a {{ color: #7C8CFF !important; }}
      .group, .meta, .dates {{ color: #9AA0C4 !important; }}
    }}
    h1 {{ font-size: 1.6rem; margin-bottom: 0.25rem; }}
    .meta {{ font-size: 0.85rem; color: #5B6080; margin-bottom: 1.5rem; }}
    .sec {{
      background: #FFFFFF;
      border: 1px solid #D9DCEB;
      border-radius: 8px;
      padding: 1rem 1.25rem;
      margin-bottom: 1rem;
    }}
    .group {{ font-size: 0.8rem; color: #5B6080; margin-bottom: 0.15rem; }}
    h2 {{ font-size: 1.15rem; margin: 0 0 0.5rem 0; }}
    ul {{ margin: 0; padding-left: 1.25rem; }}
    li {{ margin: 0.25rem 0; }}
    a {{ color: #2F4BFF; text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
    .dates {{ font-size: 0.82rem; color: #5B6080; margin-left: 0.6rem; }}
  </style>
</head>
<body>
  <h1>{esc_name} — export</h1>
  <div class="meta">Exported {esc_date} · {len(sections)} sections</div>
  {body_sections}
</body>
</html>
"""


def export_sections(
    out_dir: Path,
    slug: str,
    rels: Sequence[str],
    target: Path,
    formats: Sequence[str] = ("html", "md"),
    exported_at: str | None = None,
) -> dict:
    """Export selected sections from out_dir/slug into target directory."""
    if not rels:
        raise ValueError("No sections selected for export")

    fmt_set = set(formats)
    if not fmt_set or not fmt_set.issubset({"html", "md"}):
        raise ValueError(f"Unsupported export formats: {formats!r}")

    out_resolved = Path(out_dir).resolve()
    target_path = Path(target)
    target_resolved = target_path.resolve()
    if target_resolved == out_resolved or target_resolved.is_relative_to(out_resolved):
        raise ValueError("Export target cannot be inside the onegrab library directory")

    nb_dir = Path(out_dir) / slug
    manifest_path = nb_dir / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Manifest not found for slug {slug!r}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    nb_name = str(manifest.get("name") or slug)

    sec_map: dict[str, dict] = {
        str(sec.get("rel")): sec
        for sec in manifest.get("sections", [])
        if isinstance(sec, dict) and sec.get("rel")
    }

    unique_rels: list[str] = []
    seen_rels: set[str] = set()
    for rel in rels:
        if rel not in sec_map:
            raise ValueError(f"Section not in manifest: {rel!r}")
        if not sec_map[rel].get("converted"):
            raise ValueError(f"Section is not converted: {rel!r}")
        if rel not in seen_rels:
            seen_rels.add(rel)
            unique_rels.append(rel)

    target_resolved.mkdir(parents=True, exist_ok=True)

    files_count = 0
    bytes_count = 0
    pages_count = 0
    exported_sections_meta: list[dict] = []

    for rel in unique_rels:
        sec = sec_map[rel]
        group = str(sec.get("group") or "")
        stem = str(sec.get("name") or Path(rel).stem)
        pages = [p for p in sec.get("pages", []) if isinstance(p, dict)]
        pages_count += len(pages)

        if "html" in fmt_set:
            src_html_base = nb_dir / "html" / group if group else nb_dir / "html"
            dst_html_base = target_resolved / "html" / group if group else target_resolved / "html"

            src_idx = src_html_base / f"{stem}.html"
            if src_idx.is_file():
                bytes_count += _copy_file(src_idx, dst_html_base / f"{stem}.html")
                files_count += 1

            f_cnt, b_cnt = _copy_tree(src_html_base / stem, dst_html_base / stem)
            files_count += f_cnt
            bytes_count += b_cnt

        if "md" in fmt_set:
            src_md_base = nb_dir / "md" / group if group else nb_dir / "md"
            dst_md_base = target_resolved / "md" / group if group else target_resolved / "md"

            f_cnt, b_cnt = _copy_tree(src_md_base / stem, dst_md_base / stem)
            files_count += f_cnt
            bytes_count += b_cnt

        exported_sections_meta.append(
            {
                "rel": rel,
                "name": stem,
                "group": group,
                "pages": pages,
            }
        )

    ts = exported_at or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    index_html = _render_export_index(nb_name, ts, exported_sections_meta, fmt_set)
    index_path = target_resolved / "index.html"
    index_path.write_text(index_html, encoding="utf-8")
    files_count += 1
    bytes_count += index_path.stat().st_size

    counts = {
        "sections": len(unique_rels),
        "pages": pages_count,
        "files": files_count,
        "bytes": bytes_count,
    }
    export_json_data = {
        "notebook": nb_name,
        "slug": slug,
        "exported_at": ts,
        "formats": sorted(fmt_set),
        "sections": [
            {"rel": s["rel"], "pages": s["pages"]}
            for s in exported_sections_meta
        ],
        "counts": counts,
    }
    export_json_path = target_resolved / "export.json"
    export_json_path.write_text(
        json.dumps(export_json_data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    files_count += 1
    bytes_count += export_json_path.stat().st_size

    return {
        "sections": len(unique_rels),
        "pages": pages_count,
        "files": files_count,
        "bytes": bytes_count,
        "target": str(target_resolved),
    }
