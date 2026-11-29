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


def test_cli_doctor_reports_toc_tool(capsys: pytest.CaptureFixture[str]) -> None:
    ret = main(["doctor"])
    assert ret == 0

    captured = capsys.readouterr()
    assert "onegrab-toc:" in captured.out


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


def test_cli_dates_add_list_remove(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out_dir = tmp_path / "out"
    nb_dir = out_dir / "physics"
    nb_dir.mkdir(parents=True)
    (nb_dir / "notebook.json").write_text(
        '{"name": "Physics", "slug": "physics"}', encoding="utf-8"
    )

    assert main(["dates", "physics", "--out", str(out_dir)]) == 0
    out0 = capsys.readouterr().out
    assert "No exams recorded." in out0
    assert "Window:" in out0

    assert (
        main(
            [
                "dates",
                "physics",
                "--add",
                "2020-03-15",
                "--label",
                "Exam 1",
                "--out",
                str(out_dir),
            ]
        )
        == 0
    )
    capsys.readouterr()

    assert main(["dates", "physics", "--out", str(out_dir)]) == 0
    out1 = capsys.readouterr().out
    assert "2020-03-15" in out1
    assert "Exam 1" in out1
    assert "Window: 2020-03-15 .. none" in out1

    assert main(["dates", "physics", "--remove", "2020-03-15", "--out", str(out_dir)]) == 0
    capsys.readouterr()

    assert main(["dates", "physics", "--out", str(out_dir)]) == 0
    out2 = capsys.readouterr().out
    assert "No exams recorded." in out2


def test_cli_export_list(
    sample_root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from onegrab.convert import find_one2html

    if find_one2html() is None:
        pytest.skip("one2html not available")

    site_url = "https://tenant.sharepoint.com/sites/Demo"
    fake = FakeTransport.from_directory(sample_root, site_url)
    out_dir = tmp_path / "lib"
    og = OneGrab(out_dir=out_dir, transport_factory=lambda: contextlib.nullcontext(fake))
    slug = og.sync(site_url)[0].slug

    target = tmp_path / "export-dest"
    ret = main(
        [
            "export",
            slug,
            "--to",
            str(target),
            "--section",
            "Section A",
            "--list",
            "--out",
            str(out_dir),
        ]
    )
    assert ret == 0
    captured = capsys.readouterr().out
    assert "Section A/Section A1.one" in captured
    assert "pages," in captured
    assert not target.exists()

    # Empty selection exits 1
    ret_empty = main(
        [
            "export",
            slug,
            "--to",
            str(target),
            "--section",
            "NoSuchSection",
            "--out",
            str(out_dir),
        ]
    )
    assert ret_empty == 1


def test_cli_install_desktop_and_uninstall(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    xdg_data = tmp_path / "xdg-data"
    monkeypatch.setenv("XDG_DATA_HOME", str(xdg_data))
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)

    ret = main(["install-desktop"])
    assert ret == 0
    out = capsys.readouterr().out

    desktop_file = xdg_data / "applications" / "onegrab.desktop"
    icon_file = xdg_data / "icons" / "hicolor" / "scalable" / "apps" / "onegrab.svg"
    assert str(desktop_file) in out
    assert str(icon_file) in out
    assert desktop_file.is_file()
    assert icon_file.is_file()

    content = desktop_file.read_text(encoding="utf-8")
    assert "[Desktop Entry]" in content
    assert "Icon=onegrab" in content
    assert "StartupWMClass=onegrab" in content
    assert " app\n" in content

    ret_un = main(["install-desktop", "--uninstall"])
    assert ret_un == 0
    assert not desktop_file.exists()
    assert not icon_file.exists()


def test_install_desktop_wayland_wm_class(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Under Wayland the entry must match Chromium's --app window app_id."""
    from onegrab.app import WAYLAND_APP_ID

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
    assert main(["install-desktop"]) == 0
    content = (tmp_path / "applications" / "onegrab.desktop").read_text(encoding="utf-8")
    assert f"StartupWMClass={WAYLAND_APP_ID}" in content
