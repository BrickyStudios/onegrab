"""Tests for section conversion, library building, and search."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from onegrab.convert import convert_notebook, find_one2html
from onegrab.demo import FakeTransport
from onegrab.library import build, search
from onegrab.sharepoint import discover
from onegrab.sync import load_index, sync_notebook


def test_convert_and_library_build(sample_root: Path, tmp_path: Path) -> None:
    if find_one2html() is None:
        pytest.skip("one2html not available")

    site_url = "https://tenant.sharepoint.com/sites/Demo"
    fake = FakeTransport.from_directory(sample_root, site_url)
    discovered = discover(fake, site_url)
    assert len(discovered) == 1
    nb = discovered[0]

    out_dir = tmp_path / "out"
    sync_res = sync_notebook(fake, nb, out_dir)
    assert sync_res.downloaded == 4
    slug = sync_res.slug

    # 1. First conversion
    converted_cnt, failed = convert_notebook(out_dir, slug)
    assert converted_cnt == 4
    assert failed == []

    # 2. Build library manifest and search index
    manifest = build(out_dir, slug)
    assert len(manifest["sections"]) == 4

    # Every section should be converted and pages should have non-empty titles
    total_pages = 0
    for s in manifest["sections"]:
        assert s["converted"] is True
        assert "modified" in s
        assert isinstance(s["bytes"], int)
        for p in s["pages"]:
            total_pages += 1
            assert p["title"].strip() != ""
            assert "created" in p
            assert "updated" in p
            # Verify md and html files exist on disk
            md_file = out_dir / slug / p["md"]
            html_file = out_dir / slug / p["html"]
            assert md_file.is_file(), f"Missing markdown file: {md_file}"
            assert html_file.is_file(), f"Missing HTML file: {html_file}"

    assert total_pages > 0

    # 3. Second run converts 0
    second_cnt, second_failed = convert_notebook(out_dir, slug)
    assert second_cnt == 0
    assert second_failed == []

    # 4. Search query returns a hit with <mark> snippet and valid paths
    # Search for common term like "note" or "section" or page title
    first_page_title = manifest["sections"][0]["pages"][0]["title"]
    query_word = first_page_title.split()[0]
    hits = search(out_dir, query_word)
    assert len(hits) > 0

    first_hit = hits[0]
    assert "<mark>" in first_hit.snippet
    assert "</mark>" in first_hit.snippet
    assert (out_dir / first_hit.md_path).is_file()
    assert (out_dir / first_hit.html_path).is_file()

    # 5. Section whose conversion fails (garbage .one file) is converted:false
    raw_dir = out_dir / slug / "raw"
    garbage_file = raw_dir / "Broken.one"
    garbage_file.write_bytes(b"NOT A VALID ONENOTE FILE TRASH")

    raw_index = load_index(raw_dir)
    raw_index["Broken.one"] = {
        "rel": "Broken.one",
        "size": len(b"NOT A VALID ONENOTE FILE TRASH"),
        "modified": "",
    }
    (raw_dir / "index.json").write_text(json.dumps(list(raw_index.values())), encoding="utf-8")

    conv_cnt, conv_failed = convert_notebook(out_dir, slug)
    assert "Broken.one" in conv_failed

    manifest2 = build(out_dir, slug)
    broken_sec = next(s for s in manifest2["sections"] if s["rel"] == "Broken.one")
    assert broken_sec["converted"] is False
    assert broken_sec["pages"] == []

    # Other sections remain converted
    good_secs = [s for s in manifest2["sections"] if s["rel"] != "Broken.one"]
    assert len(good_secs) == 4
    for gs in good_secs:
        assert gs["converted"] is True
        assert len(gs["pages"]) > 0
