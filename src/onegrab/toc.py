"""OneNote table-of-contents ordering and color extraction."""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable
from pathlib import Path

from onegrab.convert import find_toc_tool
from onegrab.models import Event

CONTENT_LIBRARY_NAMES = frozenset(
    {
        "_content library",
        "_inhaltsbibliothek",
        "_bibliothèque de contenu",
        "_biblioteca de contenido",
        "_biblioteca de conteúdo",
        "_biblioteca di contenuti",
        "_inhoudsbibliotheek",
    }
)


def _root_rank(sec: dict) -> int:
    group = str(sec.get("group") or "")
    if not group:
        rel = str(sec.get("rel") or "")
        if "/" in rel:
            group = rel.split("/", 1)[0]
    if not group:
        return 2
    top = group.split("/", 1)[0]
    if top.lower() in CONTENT_LIBRARY_NAMES:
        return 0
    if top.startswith("_"):
        return 1
    return 2


def order_sections(sections: list[dict], toc_order: list[str] | None) -> list[dict]:
    """Order manifest sections by OneNote TOC order and apply the root group rule."""
    if toc_order is None:
        ordered = sorted(sections, key=lambda s: str(s.get("rel") or ""))
    else:
        rank: dict[str, int] = {}
        for idx, rel in enumerate(toc_order):
            if rel not in rank:
                rank[rel] = idx
        ordered = sorted(
            sections,
            key=lambda s: (
                (0, rank[rel])
                if (rel := str(s.get("rel") or "")) in rank
                else (1, rel)
            ),
        )

    return sorted(_sections_before_groups(ordered), key=_root_rank)


def _sections_before_groups(ordered: list[dict]) -> list[dict]:
    """Within every level list sections first, then section groups, as OneNote does.

    Both keep their relative (TOC) order; a group sits at the position of its first section.
    """
    first_pos: dict[str, int] = {}
    parts_of: list[list[str]] = []
    for pos, sec in enumerate(ordered):
        parts = str(sec.get("rel") or "").split("/")
        parts_of.append(parts)
        for depth in range(1, len(parts)):
            first_pos.setdefault("/".join(parts[:depth]), pos)

    def key(item: tuple[int, dict]) -> list[tuple[int, int]]:
        pos, _sec = item
        parts = parts_of[pos]
        levels = [(1, first_pos["/".join(parts[: d + 1])]) for d in range(len(parts) - 1)]
        return [*levels, (0, pos)]

    return [sec for _pos, sec in sorted(enumerate(ordered), key=key)]


def load_toc_data(
    nb_dir: Path,
    raw_dir: Path,
    index: dict[str, dict],
    *,
    progress: Callable[[Event], None] | None = None,
    slug: str = "",
) -> tuple[list[str] | None, dict[str, str | None]]:
    """Load section order and colors from cache or the onegrab-toc helper."""
    toc_tool = find_toc_tool()
    if toc_tool is None or not raw_dir.is_dir():
        return None, {}

    root_tocs = sorted(
        (p for p in raw_dir.iterdir() if p.is_file() and p.name.lower().endswith(".onetoc2")),
        key=lambda p: p.name,
    )
    if not root_tocs:
        return None, {}

    root_toc = root_tocs[0]
    fingerprint = [
        [
            rel,
            int(meta.get("size", meta.get("bytes", 0))),
            str(meta.get("modified") or ""),
        ]
        for rel, meta in sorted(index.items())
        if rel.lower().endswith(".onetoc2")
    ]

    cache_path = nb_dir / "toc_order.json"
    if cache_path.is_file():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if (
                isinstance(cached, dict)
                and cached.get("fingerprint") == fingerprint
                and isinstance(cached.get("order"), list)
                and isinstance(cached.get("colors"), dict)
            ):
                return cached["order"], cached["colors"]
        except (json.JSONDecodeError, OSError):
            pass

    def warn(msg: str) -> None:
        if progress:
            progress(Event("warning", notebook=slug, message=msg))

    try:
        proc = subprocess.run(
            [str(toc_tool), str(root_toc)],
            capture_output=True,
            text=True,
            timeout=300,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        warn(f"onegrab-toc failed: {exc}")
        return None, {}

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
        warn(f"onegrab-toc failed: {detail}")
        return None, {}

    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        warn(f"onegrab-toc returned invalid JSON: {exc}")
        return None, {}

    order = data.get("order")
    colors = data.get("colors")
    if not isinstance(order, list) or not isinstance(colors, dict):
        warn("onegrab-toc output missing order or colors")
        return None, {}

    warnings = data.get("warnings")
    cache_payload = {
        "fingerprint": fingerprint,
        "order": order,
        "colors": colors,
        "warnings": warnings if isinstance(warnings, list) else [],
    }
    tmp_cache = nb_dir / f"toc_order.json.tmp.{os.getpid()}"
    try:
        tmp_cache.write_text(
            json.dumps(cache_payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(tmp_cache, cache_path)
    except OSError:
        pass
    finally:
        if tmp_cache.exists():
            tmp_cache.unlink()

    return order, colors
