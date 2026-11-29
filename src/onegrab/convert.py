"""Section conversion via one2html external tool."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from threading import Event as ThreadingEvent

from onegrab.auth import default_profile_dir
from onegrab.models import Event
from onegrab.sync import load_index, safe_join


def find_one2html() -> Path | None:
    """Find the one2html executable."""
    if env := os.environ.get("ONEGRAB_ONE2HTML"):
        p = Path(env)
        if p.is_file() and os.access(p, os.X_OK):
            return p

    from onegrab.converter_build import built_converter

    own = built_converter()
    if own.is_file() and os.access(own, os.X_OK):
        return own

    which = shutil.which("one2html")
    if which:
        return Path(which)

    cargo = Path.home() / ".cargo" / "bin" / "one2html"
    if cargo.is_file() and os.access(cargo, os.X_OK):
        return cargo

    return None


def find_toc_tool() -> Path | None:
    """Find the onegrab-toc executable."""
    if env := os.environ.get("ONEGRAB_TOC_TOOL"):
        p = Path(env)
        if p.is_file() and os.access(p, os.X_OK):
            return p

    from onegrab.converter_build import built_toc_tool

    own = built_toc_tool()
    if own.is_file() and os.access(own, os.X_OK):
        return own

    which = shutil.which("onegrab-toc")
    if which:
        return Path(which)

    cargo = Path.home() / ".cargo" / "bin" / "onegrab-toc"
    if cargo.is_file() and os.access(cargo, os.X_OK):
        return cargo

    return None


def convert_section(one_file: Path, html_dir: Path, timeout_s: int = 300) -> tuple[bool, str]:
    """Convert a single .one file into HTML tree under html_dir."""
    bin_path = find_one2html()
    if not bin_path:
        raise RuntimeError("one2html not found - install it with: onegrab install-converter")

    html_dir.mkdir(parents=True, exist_ok=True)
    cmd = [str(bin_path), "--input", str(one_file), "--output", str(html_dir)]

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
    except subprocess.TimeoutExpired:
        return False, "timeout"

    index_html = html_dir / f"{one_file.stem}.html"
    if proc.returncode == 0 and index_html.is_file():
        return True, ""

    stderr_tail = (proc.stderr or proc.stdout or "").strip()[-500:]
    return False, stderr_tail or "conversion failed"


def convert_notebook(
    out_dir: Path,
    slug: str,
    *,
    force: bool = False,
    progress: Callable[[Event], None] | None = None,
    cancel: ThreadingEvent | None = None,
) -> tuple[int, list[str]]:
    """Convert all sections in a notebook incrementally."""
    if not find_one2html():
        raise RuntimeError("one2html not found - install it with: onegrab install-converter")

    nb_dir = Path(out_dir) / slug
    raw_dir = nb_dir / "raw"
    convert_json_path = nb_dir / "convert.json"

    convert_state: dict[str, dict] = {}
    if convert_json_path.is_file():
        try:
            loaded = json.loads(convert_json_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                convert_state = loaded
        except (json.JSONDecodeError, OSError):
            pass

    index = load_index(raw_dir)
    section_items = [
        (rel, meta) for rel, meta in index.items() if rel.lower().endswith(".one")
    ]
    total = len(section_items)
    converted_count = 0
    failed_rels: list[str] = []

    for rel, meta in section_items:
        if cancel and cancel.is_set():
            break

        size = int(meta.get("size", meta.get("bytes", 0)))
        modified = str(meta.get("modified") or "")

        existing = convert_state.get(rel)
        if not force and existing and existing.get("ok"):
            if existing.get("size") == size and existing.get("modified") == modified:
                continue

        try:
            one_file = safe_join(raw_dir, rel)
        except ValueError:
            failed_rels.append(rel)
            continue

        if not one_file.is_file():
            failed_rels.append(rel)
            continue

        rel_dir = Path(rel).parent
        target_html_dir = nb_dir / "html" / rel_dir

        ok, err = convert_section(one_file, target_html_dir)
        convert_state[rel] = {
            "size": size,
            "modified": modified,
            "ok": ok,
            "error": err,
        }

        # Save convert.json atomically
        tmp_json = nb_dir / f"convert.json.tmp.{os.getpid()}"
        try:
            tmp_json.write_text(
                json.dumps(convert_state, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            os.replace(tmp_json, convert_json_path)
        finally:
            if tmp_json.exists():
                tmp_json.unlink()

        if ok:
            converted_count += 1
        else:
            failed_rels.append(rel)

        if progress:
            progress(
                Event(
                    "convert",
                    notebook=slug,
                    section=rel,
                    done=converted_count,
                    total=total,
                )
            )

    return converted_count, failed_rels


def run_doctor() -> dict:
    """Check availability of external tools and environment."""
    one2html_bin = find_one2html()
    toc_bin = find_toc_tool()
    ms_playwright = Path.home() / ".cache" / "ms-playwright"
    has_browser = False
    if ms_playwright.is_dir():
        has_browser = any(ms_playwright.glob("chromium-*"))

    from onegrab.converter_build import built_converter

    return {
        "one2html": str(one2html_bin) if one2html_bin else None,
        "one2html_patched": bool(one2html_bin and one2html_bin == built_converter()),
        "onegrab_toc": str(toc_bin) if toc_bin else None,
        "playwright_browser": has_browser,
        "profile_dir": str(default_profile_dir()),
    }
