"""Tests for section selection and export."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from onegrab.convert import convert_notebook, find_one2html
from onegrab.demo import FakeTransport
from onegrab.export import export_sections, select_sections
from onegrab.library import build
from onegrab.sharepoint import discover
from onegrab.sync import sync_notebook


def test_select_sections_prefixes_and_dates() -> None:
    manifest = {
        "name": "Demo",
        "slug": "demo",
        "sections": [
            {
                "rel": "Section.one",
                "name": "Section",
                "group": "",
                "converted": True,
                "pages": [{"title": "P1", "created": "2026-09-10", "updated": "2026-09-12"}],
            },
            {
                "rel": "Section A/Section A1.one",
                "name": "Section A1",
                "group": "Section A",
                "converted": True,
                "pages": [{"title": "P2", "created": "2026-10-01", "updated": "2026-10-20"}],
            },
            {
                "rel": "Section A/Section B/Section B1.one",
                "name": "Section B1",
                "group": "Section A/Section B",
                "converted": True,
                "pages": [{"title": "P3", "created": "2026-11-01", "updated": "2026-11-01"}],
            },
            {
                "rel": "Broken.one",
                "name": "Broken",
                "group": "",
                "converted": False,
                "pages": [{"title": "Ignored", "created": "2026-10-15", "updated": "2026-10-15"}],
            },
        ],
    }

    # Neither prefixes nor dates -> empty
    assert select_sections(manifest) == []

    # Prefix matching on group and stem
    assert select_sections(manifest, prefixes=["Section"]) == ["Section.one"]
    assert select_sections(manifest, prefixes=["Section A"]) == [
        "Section A/Section A1.one",
        "Section A/Section B/Section B1.one",
    ]
    assert select_sections(manifest, prefixes=["Section A/Section B/Section B1.one"]) == [
        "Section A/Section B/Section B1.one"
    ]

    # Date range [date_from, date_until)
    assert select_sections(manifest, date_from="2026-10-15", date_until="2026-11-01") == [
        "Section A/Section A1.one"
    ]
    # Open bounds
    assert select_sections(manifest, date_from="2026-11-01") == [
        "Section A/Section B/Section B1.one"
    ]
    assert select_sections(manifest, date_until="2026-09-15") == ["Section.one"]

    # Union of prefixes and dates, preserving manifest order, ignoring unconverted
    assert select_sections(
        manifest,
        prefixes=["Section"],
        date_from="2026-11-01",
    ) == ["Section.one", "Section A/Section B/Section B1.one"]


def test_export_sections_end_to_end(sample_root: Path, tmp_path: Path) -> None:
    if find_one2html() is None:
        pytest.skip("one2html not available")

    site_url = "https://tenant.sharepoint.com/sites/Demo"
    fake = FakeTransport.from_directory(sample_root, site_url)
    nb = discover(fake, site_url)[0]
    out_dir = tmp_path / "library"
    res = sync_notebook(fake, nb, out_dir)
    slug = res.slug
    convert_notebook(out_dir, slug)
    manifest = build(out_dir, slug)

    rels = select_sections(manifest, prefixes=["Section A"])
    assert len(rels) == 2

    target = tmp_path / "exported"
    target.mkdir()
    sentinel = target / "keep-me.txt"
    sentinel.write_text("existing", encoding="utf-8")

    result = export_sections(
        out_dir,
        slug,
        rels,
        target,
        formats=("html", "md"),
        exported_at="2026-11-29T12:00:00Z",
    )
    assert result["sections"] == 2
    assert result["pages"] >= 2
    assert result["files"] > 0
    assert result["bytes"] > 0
    assert sentinel.read_text(encoding="utf-8") == "existing"

    assert (target / "html" / "Section A" / "Section A1.html").is_file()
    assert (target / "html" / "Section A" / "Section A1").is_dir()
    assert (target / "md" / "Section A" / "Section A1").is_dir()
    assert (target / "html" / "Section A" / "Section B" / "Section B1.html").is_file()
    assert (target / "md" / "Section A" / "Section B" / "Section B1").is_dir()
    assert not (target / "html" / "Section.html").exists()

    index_html = (target / "index.html").read_text(encoding="utf-8")
    assert "Notebook created on OneNote App — export" in index_html
    assert "<script" not in index_html.lower()

    export_meta = json.loads((target / "export.json").read_text(encoding="utf-8"))
    assert export_meta["slug"] == slug
    assert export_meta["exported_at"] == "2026-11-29T12:00:00Z"
    assert [s["rel"] for s in export_meta["sections"]] == rels

    # Refusals
    with pytest.raises(ValueError):
        export_sections(out_dir, slug, [], target)
    with pytest.raises(ValueError):
        export_sections(out_dir, slug, ["Does/Not/Exist.one"], target)
    with pytest.raises(ValueError):
        export_sections(out_dir, slug, rels, out_dir / slug / "sub")
