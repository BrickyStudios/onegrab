"""Tests for sync_notebook and safe_join."""

from __future__ import annotations

import shutil
import threading
from pathlib import Path

import pytest

from onegrab.demo import FakeTransport
from onegrab.models import Event
from onegrab.sharepoint import discover
from onegrab.sync import safe_join, sync_notebook
from onegrab.transport import TransportError


def test_safe_join_valid(tmp_path: Path) -> None:
    base = tmp_path / "base"
    base.mkdir()
    joined = safe_join(base, "sub/file.txt")
    assert joined == (base / "sub" / "file.txt").resolve()


def test_safe_join_rejects_traversal(tmp_path: Path) -> None:
    base = tmp_path / "base"
    base.mkdir()

    with pytest.raises(ValueError):
        safe_join(base, "../x")

    with pytest.raises(ValueError):
        safe_join(base, "/etc/passwd")

    with pytest.raises(ValueError):
        safe_join(base, "a/../../b")

    with pytest.raises(ValueError):
        safe_join(base, "a\0b")


def test_sync_notebook_lifecycle(sample_root: Path, tmp_path: Path) -> None:
    fake_dir = tmp_path / "fake_remote"
    shutil.copytree(sample_root, fake_dir)

    site_url = "https://tenant.sharepoint.com/sites/Demo"
    base_folder = "/sites/Demo/Shared Documents"
    fake = FakeTransport.from_directory(fake_dir, site_url, base=base_folder)

    discovered = discover(fake, site_url)
    assert len(discovered) == 1
    nb = discovered[0]

    out_dir = tmp_path / "out"

    # 1. First run: downloads all 4 files byte-identical to samples
    res1 = sync_notebook(fake, nb, out_dir)
    assert res1.downloaded == 4
    assert res1.unchanged == 0
    assert res1.login_expired is False
    assert res1.cancelled is False

    raw_dir = out_dir / res1.slug / "raw"
    assert (out_dir / res1.slug / "notebook.json").is_file()
    assert (raw_dir / "index.json").is_file()

    for rf in nb.files:
        dl_path = raw_dir / rf.rel
        assert dl_path.is_file()
        orig_path = sample_root / "Notebook created on OneNote App" / rf.rel
        assert dl_path.read_bytes() == orig_path.read_bytes()

    # No temp files left behind
    assert list(raw_dir.glob("**/*.tmp*")) == []

    # 2. Second run: downloads 0, fake.downloads unchanged
    downloads_before = fake.downloads
    res2 = sync_notebook(fake, nb, out_dir)
    assert res2.downloaded == 0
    assert res2.unchanged == 4
    assert fake.downloads == downloads_before

    # 3. Touch one file: only that one is fetched
    fake.touch("Notebook created on OneNote App/Section.one", b"modified one content")
    res3 = sync_notebook(fake, nb, out_dir)
    assert res3.downloaded == 1
    assert res3.unchanged == 3
    assert fake.downloads == downloads_before + 1
    assert (raw_dir / "Section.one").read_bytes() == b"modified one content"

    # 4. Vanished remote file: stays on disk but is reported
    fake.remove("Notebook created on OneNote App/Section.one")
    events: list[Event] = []
    res4 = sync_notebook(fake, nb, out_dir, progress=events.append)
    assert res4.vanished == 1
    assert (raw_dir / "Section.one").is_file()  # Never delete data!
    assert any(e.kind == "warning" for e in events)


def test_sync_notebook_failure_and_auth(sample_root: Path, tmp_path: Path) -> None:
    fake_dir = tmp_path / "fake_remote"
    shutil.copytree(sample_root, fake_dir)

    site_url = "https://tenant.sharepoint.com/sites/Demo"
    fake = FakeTransport.from_directory(fake_dir, site_url)
    discovered = discover(fake, site_url)
    nb = discovered[0]

    # 5. One failing file: error recorded, others downloaded
    fake.fail_next("Section A1.one", TransportError("Network glitch"))
    out_dir_fail = tmp_path / "out_fail"
    res_fail = sync_notebook(fake, nb, out_dir_fail)
    assert len(res_fail.errors) >= 1
    assert any("Section A1.one" in err for err in res_fail.errors)
    assert res_fail.downloaded == 3  # Other 3 files succeeded

    # 6. Expire auth with refresh_ok=False -> login_expired=True, nothing deleted
    out_dir_auth = tmp_path / "out_auth"
    fake.expire_auth()
    fake.refresh_ok = False
    res_auth = sync_notebook(fake, nb, out_dir_auth)
    assert res_auth.login_expired is True
    assert res_auth.downloaded == 0

    # 7. Expire auth with refresh_ok=True -> success
    out_dir_ok = tmp_path / "out_ok"
    fake.expire_auth()
    fake.refresh_ok = True
    res_ok = sync_notebook(fake, nb, out_dir_ok)
    assert res_ok.login_expired is False
    assert res_ok.downloaded == 4


def test_sync_notebook_cancellation(sample_root: Path, tmp_path: Path) -> None:
    fake_dir = tmp_path / "fake_remote"
    shutil.copytree(sample_root, fake_dir)

    site_url = "https://tenant.sharepoint.com/sites/Demo"
    fake = FakeTransport.from_directory(fake_dir, site_url)
    discovered = discover(fake, site_url)
    nb = discovered[0]

    cancel_event = threading.Event()

    def on_progress(ev: Event) -> None:
        if ev.kind == "download":
            cancel_event.set()

    out_dir = tmp_path / "out_cancel"
    res = sync_notebook(fake, nb, out_dir, progress=on_progress, cancel=cancel_event)
    assert res.cancelled is True
    assert res.downloaded == 1

    # Index still saved for what was downloaded
    raw_dir = out_dir / res.slug / "raw"
    assert (raw_dir / "index.json").is_file()


def test_sync_downloads_onetoc2_and_ignores_in_convert_and_manifest(
    sample_root: Path, tmp_path: Path
) -> None:
    from onegrab.convert import convert_notebook, find_one2html
    from onegrab.library import build
    from onegrab.sync import load_index

    fake_dir = tmp_path / "fake_remote"
    shutil.copytree(sample_root, fake_dir)

    site_url = "https://tenant.sharepoint.com/sites/Demo"
    fake = FakeTransport.from_directory(fake_dir, site_url)
    nb = discover(fake, site_url)[0]

    toc_files = [f for f in nb.files if f.kind == "toc"]
    sec_files = [f for f in nb.files if f.kind == "section"]
    assert len(sec_files) == 4
    assert any(f.rel == "Abrir Bloco de Anotações.onetoc2" for f in toc_files)
    assert all("OneNote_RecycleBin" not in f.rel for f in toc_files)

    out_dir = tmp_path / "out"
    res1 = sync_notebook(fake, nb, out_dir)
    assert res1.downloaded == 4
    raw_dir = out_dir / res1.slug / "raw"
    toc_local = raw_dir / "Abrir Bloco de Anotações.onetoc2"
    assert toc_local.is_file()
    orig_toc = sample_root / "Notebook created on OneNote App" / "Abrir Bloco de Anotações.onetoc2"
    assert toc_local.read_bytes() == orig_toc.read_bytes()

    index = load_index(raw_dir)
    assert "Abrir Bloco de Anotações.onetoc2" in index
    assert index["Abrir Bloco de Anotações.onetoc2"]["size"] == orig_toc.stat().st_size

    # Touch .onetoc2 remotely -> re-downloaded on next sync without altering section count
    fake.touch(
        "Notebook created on OneNote App/Abrir Bloco de Anotações.onetoc2",
        b"updated toc bytes",
    )
    res2 = sync_notebook(fake, nb, out_dir)
    assert res2.downloaded == 0
    assert res2.unchanged == 4
    assert toc_local.read_bytes() == b"updated toc bytes"

    if find_one2html() is not None:
        conv_cnt, failed = convert_notebook(out_dir, res1.slug)
        assert conv_cnt == 4
        assert failed == []
        manifest = build(out_dir, res1.slug)
        assert len(manifest["sections"]) == 4
        assert all(s["rel"].lower().endswith(".one") for s in manifest["sections"])
