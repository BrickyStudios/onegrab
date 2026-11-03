"""Tests for the CLI interface."""

from __future__ import annotations

from pathlib import Path

import pytest

from onegrab.cli import main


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
