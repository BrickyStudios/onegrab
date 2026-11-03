"""Tests for notebook discovery and fallback."""

from __future__ import annotations

from pathlib import Path

from onegrab.demo import FakeTransport
from onegrab.sharepoint import discover


def test_discover_sample_notebook(sample_root: Path) -> None:
    fake = FakeTransport.from_directory(
        sample_root,
        "https://tenant.sharepoint.com/sites/Demo",
        base="/sites/Demo/Shared Documents",
    )
    # Default: recycle bin excluded
    discovered = discover(fake, "https://tenant.sharepoint.com/sites/Demo")
    assert len(discovered) == 1

    nb = discovered[0]
    assert nb.name == "Notebook created on OneNote App"

    rels = {f.rel for f in nb.files}
    assert "Section.one" in rels
    assert "Section A/Section A1.one" in rels
    assert "Section A/Section B/Section B1.one" in rels
    assert "Section D/Section D1.one" in rels
    assert "OneNote_RecycleBin/OneNote_DeletedPages.one" not in rels
    assert nb.sections == 4


def test_discover_with_recycle_bin(sample_root: Path) -> None:
    fake = FakeTransport.from_directory(
        sample_root,
        "https://tenant.sharepoint.com/sites/Demo",
        base="/sites/Demo/Shared Documents",
    )
    discovered = discover(
        fake, "https://tenant.sharepoint.com/sites/Demo", include_recycle_bin=True
    )
    assert len(discovered) == 1

    nb = discovered[0]
    rels = {f.rel for f in nb.files}
    assert "OneNote_RecycleBin/OneNote_DeletedPages.one" in rels
    assert nb.sections == 5


def test_discover_fallback_without_onetoc2(tmp_path: Path) -> None:
    # Tree with .one files but no .onetoc2
    nb_dir = tmp_path / "My Course Notes"
    nb_dir.mkdir()
    sec_file = nb_dir / "Overview.one"
    sec_file.write_bytes(b"\xe4\x52\x5c\x7b" * 10)

    fake = FakeTransport.from_directory(
        tmp_path,
        "https://tenant.sharepoint.com/sites/Demo",
        base="/sites/Demo/Shared Documents",
    )
    discovered = discover(fake, "https://tenant.sharepoint.com/sites/Demo")
    assert len(discovered) == 1
    nb = discovered[0]
    assert nb.name == "My Course Notes"
    assert len(nb.files) == 1
    assert nb.files[0].rel == "Overview.one"
