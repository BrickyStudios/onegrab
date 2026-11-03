"""Tests for the OneGrab service facade."""

from __future__ import annotations

import contextlib
from pathlib import Path

import pytest

from onegrab.demo import FakeTransport
from onegrab.service import OneGrab


def test_onegrab_service_end_to_end(sample_root: Path, tmp_path: Path) -> None:
    site_url = "https://tenant.sharepoint.com/sites/Demo"
    fake = FakeTransport.from_directory(sample_root, site_url)
    out_dir = tmp_path / "data"

    og = OneGrab(
        out_dir=out_dir,
        transport_factory=lambda: contextlib.nullcontext(fake),
    )

    # 1. Discover
    discovered = og.discover(site_url)
    assert len(discovered) == 1
    assert discovered[0].name == "Notebook created on OneNote App"

    # 2. Sync (with conversion and indexing)
    results = og.sync(site_url)
    assert len(results) == 1
    res = results[0]
    assert res.downloaded == 4
    assert res.converted == 4
    assert res.errors == []

    # 3. Library
    library = og.library()
    assert len(library) == 1
    info = library[0]
    assert info.slug == res.slug
    assert info.sections == 4
    assert info.pages > 0

    # 4. Search
    first_sec = og.manifest(res.slug)["sections"][0]
    first_title = first_sec["pages"][0]["title"]
    query_word = first_title.split()[0]
    hits = og.search(query_word)
    assert len(hits) > 0
    assert hits[0].slug == res.slug

    # 5. Resolve file
    manifest_file = og.resolve_file(res.slug, "manifest.json")
    assert manifest_file.is_file()

    # resolve_file rejects directory traversal
    with pytest.raises(ValueError):
        og.resolve_file(res.slug, "../outside.txt")

    with pytest.raises(ValueError):
        og.resolve_file(res.slug, "sub/../../escaped.txt")

    # resolve_file raises FileNotFoundError for missing file
    with pytest.raises(FileNotFoundError):
        og.resolve_file(res.slug, "does_not_exist.txt")
