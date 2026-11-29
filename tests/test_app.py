"""Tests for onegrab app browser discovery and single-instance state handling."""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path

import pytest

from onegrab import app as app_mod


def test_find_app_browser_order(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("ONEGRAB_BROWSER", raising=False)

    # 1. Candidates checked in order; first found wins
    def fake_which_chrome(name: str) -> str | None:
        if name in ("google-chrome", "brave"):
            return f"/usr/bin/{name}"
        return None

    monkeypatch.setattr(app_mod.shutil, "which", fake_which_chrome)
    assert app_mod.find_app_browser() == "/usr/bin/google-chrome"

    # 2. ONEGRAB_BROWSER takes precedence over everything
    monkeypatch.setenv("ONEGRAB_BROWSER", "custom-chromium")
    monkeypatch.setattr(
        app_mod.shutil,
        "which",
        lambda name: f"/opt/{name}" if name in ("custom-chromium", "chromium") else None,
    )
    assert app_mod.find_app_browser() == "/opt/custom-chromium"

    # 3. Fallback to Playwright bundled Chromium when no PATH browser exists
    monkeypatch.delenv("ONEGRAB_BROWSER", raising=False)
    monkeypatch.setattr(app_mod.shutil, "which", lambda _name: None)

    fake_chrome = tmp_path / "chrome"
    fake_chrome.write_text("", encoding="utf-8")

    class FakePW:
        class chromium:
            executable_path = str(fake_chrome)

        def stop(self) -> None:
            pass

    class FakeStarter:
        def start(self) -> FakePW:
            return FakePW()

    fake_mod = types.ModuleType("playwright.sync_api")
    fake_mod.sync_playwright = lambda: FakeStarter()  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", fake_mod)

    assert app_mod.find_app_browser() == str(fake_chrome)

    # Missing Playwright executable returns None
    fake_chrome.unlink()
    assert app_mod.find_app_browser() is None


def test_stale_and_live_state_file(tmp_path: Path) -> None:
    state_file = tmp_path / "onegrab-app.json"

    # Missing file
    assert app_mod.check_running_instance(state_file) is None

    # Corrupt JSON
    state_file.write_text("{not json", encoding="utf-8")
    assert app_mod.check_running_instance(state_file) is None

    # Dead PID
    state_file.write_text(json.dumps({"pid": 999999, "port": 12345}), encoding="utf-8")
    assert (
        app_mod.check_running_instance(
            state_file,
            is_pid_alive=lambda _pid: False,
            probe=lambda _url: True,
        )
        is None
    )

    # Alive PID but unreachable port
    assert (
        app_mod.check_running_instance(
            state_file,
            is_pid_alive=lambda _pid: True,
            probe=lambda _url: False,
        )
        is None
    )

    # Alive PID and healthy probe
    assert (
        app_mod.check_running_instance(
            state_file,
            is_pid_alive=lambda _pid: True,
            probe=lambda url: url == "http://127.0.0.1:12345",
        )
        == "http://127.0.0.1:12345"
    )
