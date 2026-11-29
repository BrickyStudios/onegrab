"""Tests for the CLI interface."""

from __future__ import annotations

import contextlib
from pathlib import Path

import pytest

from onegrab import cli
from onegrab.cli import main
from onegrab.demo import FakeTransport
from onegrab.service import OneGrab


def test_cli_list_empty_dir(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()

    ret = main(["list", "--out", str(empty_dir)])
    assert ret == 0

    captured = capsys.readouterr()
    assert "No notebooks found." in captured.out


def test_cli_list_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()

    ret = main(["list", "--out", str(empty_dir), "--json"])
    assert ret == 0

    captured = capsys.readouterr()
    assert captured.out.strip() == "[]"


def test_cli_doctor(capsys: pytest.CaptureFixture[str]) -> None:
    ret = main(["doctor"])
    assert ret == 0

    captured = capsys.readouterr()
    assert "one2html:" in captured.out
    assert "Playwright browser:" in captured.out
    assert "Profile directory:" in captured.out


def test_cli_search_empty(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()

    ret = main(["search", "notes", "--out", str(empty_dir)])
    assert ret == 0

    captured = capsys.readouterr()
    assert "No results found." in captured.out


def test_cli_sync_check_with_fake_transport(
    sample_root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    site_url = "https://tenant.sharepoint.com/sites/Demo"
    fake = FakeTransport.from_directory(sample_root, site_url)
    out_dir = tmp_path / "out"

    monkeypatch.setattr(
        cli,
        "OneGrab",
        lambda out_dir=None: OneGrab(
            out_dir=out_dir,
            transport_factory=lambda: contextlib.nullcontext(fake),
        ),
    )

    ret = main(["sync", site_url, "--check", "--out", str(out_dir)])
    assert ret == 0
    captured = capsys.readouterr()
    assert "would download 4 (4 new, 0 changed), unchanged 0" in captured.out
    assert fake.downloads == 0
    assert list(out_dir.rglob("*.one")) == []
