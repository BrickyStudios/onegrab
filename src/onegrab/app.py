"""Standalone desktop app-window runner for onegrab."""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from collections.abc import Callable
from pathlib import Path

import uvicorn

from onegrab.server import STATIC_DIR, create_app
from onegrab.service import OneGrab

BROWSER_CANDIDATES = (
    "chromium",
    "chromium-browser",
    "google-chrome-stable",
    "google-chrome",
    "brave",
    "brave-browser",
    "microsoft-edge-stable",
)


def default_app_data_dir() -> Path:
    """Return the user data dir for the standalone Chromium app window."""
    if xdg := os.environ.get("XDG_DATA_HOME"):
        return Path(xdg) / "onegrab" / "app-window"
    return Path.home() / ".local" / "share" / "onegrab" / "app-window"


def app_state_file() -> Path:
    """Return the path to the single-instance app state JSON file."""
    if runtime := os.environ.get("XDG_RUNTIME_DIR"):
        return Path(runtime) / "onegrab-app.json"
    return Path(tempfile.gettempdir()) / "onegrab-app.json"


def _resolve_executable(cmd: str) -> str | None:
    if not cmd:
        return None
    which = shutil.which(cmd)
    if which:
        return which
    p = Path(cmd)
    if p.is_file() and os.access(p, os.X_OK):
        return str(p)
    return None


def find_app_browser() -> str | None:
    """Locate a Chromium-family browser for app-window mode."""
    if env_browser := os.environ.get("ONEGRAB_BROWSER"):
        resolved = _resolve_executable(env_browser.strip())
        if resolved:
            return resolved

    for candidate in BROWSER_CANDIDATES:
        if found := shutil.which(candidate):
            return found

    try:
        from playwright.sync_api import sync_playwright

        pw = sync_playwright().start()
        try:
            exe = pw.chromium.executable_path
        finally:
            pw.stop()
        if exe and Path(exe).is_file():
            return str(exe)
    except Exception:
        pass

    return None


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def probe_state_endpoint(url: str, timeout: float = 2.0) -> bool:
    """Return True if <url>/api/state responds with HTTP 200."""
    try:
        with urllib.request.urlopen(f"{url.rstrip('/')}/api/state", timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def check_running_instance(
    state_path: Path,
    *,
    is_pid_alive: Callable[[int], bool] = _pid_alive,
    probe: Callable[[str], bool] = probe_state_endpoint,
) -> str | None:
    """Return the running instance's URL if state_path points to a live app, else None."""
    if not state_path.is_file():
        return None
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None

    if not isinstance(data, dict):
        return None
    pid = data.get("pid")
    port = data.get("port")
    if not isinstance(pid, int) or not isinstance(port, int) or port <= 0:
        return None
    if not is_pid_alive(pid):
        return None

    url = f"http://127.0.0.1:{port}"
    if probe(url):
        return url
    return None


WAYLAND_APP_ID = "chrome-127.0.0.1__-onegrab"


def build_browser_args(browser: str, url: str, user_data_dir: Path | None = None) -> list[str]:
    """Build Chromium --app launch arguments."""
    data_dir = user_data_dir if user_data_dir is not None else default_app_data_dir()
    return [
        browser,
        f"--app={url}",
        f"--user-data-dir={data_dir}",
        "--class=onegrab",  # X11 window class
        # Wayland ignores --class; the app_id of an --app window is
        # chrome-<host>__-<profile directory>, so this makes it WAYLAND_APP_ID
        "--profile-directory=onegrab",
        "--no-first-run",
        "--no-default-browser-check",
        "--window-size=1280,860",
    ]


def run_app(out_dir: Path | None = None) -> int:
    """Launch onegrab in its own app window, keeping the server alive for the window."""
    state_path = app_state_file()
    existing_url = check_running_instance(state_path)
    if existing_url:
        browser = find_app_browser()
        if browser:
            subprocess.Popen(build_browser_args(browser, existing_url))
        else:
            webbrowser.open(existing_url)
        return 0

    og = OneGrab(out_dir=out_dir)
    app = create_app(og)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"

    cfg = uvicorn.Config(app, log_level="warning")
    srv = uvicorn.Server(cfg)
    srv.install_signal_handlers = lambda: None  # type: ignore[method-assign]

    srv_thread = threading.Thread(target=lambda: srv.run(sockets=[sock]), daemon=True)
    srv_thread.start()

    stop_event = threading.Event()
    browser_proc: subprocess.Popen | None = None

    def handle_signal(_signum: int, _frame: object) -> None:
        stop_event.set()
        if browser_proc is not None and browser_proc.poll() is None:
            try:
                browser_proc.terminate()
            except OSError:
                pass

    prev_int = signal.signal(signal.SIGINT, handle_signal)
    prev_term = signal.signal(signal.SIGTERM, handle_signal)

    wrote_state = False
    try:
        deadline = time.monotonic() + 10.0
        ready = False
        while time.monotonic() < deadline and not stop_event.is_set():
            if probe_state_endpoint(url, timeout=1.0):
                ready = True
                break
            time.sleep(0.05)

        if not ready:
            print("Error: onegrab server failed to start.")
            return 1

        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(
            json.dumps({"pid": os.getpid(), "port": port}),
            encoding="utf-8",
        )
        wrote_state = True

        browser = find_app_browser()
        if browser:
            browser_proc = subprocess.Popen(build_browser_args(browser, url))
            while browser_proc.poll() is None and not stop_event.is_set():
                try:
                    browser_proc.wait(timeout=0.25)
                except subprocess.TimeoutExpired:
                    continue
            if stop_event.is_set() and browser_proc.poll() is None:
                browser_proc.terminate()
                try:
                    browser_proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    browser_proc.kill()
        else:
            print(
                "No Chromium-family browser found (set ONEGRAB_BROWSER or run "
                "`onegrab install-browser`). Opening in default browser instead."
            )
            print(f"Serving at {url}")
            webbrowser.open(url)
            while not stop_event.is_set():
                stop_event.wait(0.5)

        return 0
    finally:
        signal.signal(signal.SIGINT, prev_int)
        signal.signal(signal.SIGTERM, prev_term)
        srv.should_exit = True
        srv_thread.join(timeout=5)
        sock.close()
        if wrote_state:
            try:
                current = json.loads(state_path.read_text(encoding="utf-8"))
                if current.get("pid") == os.getpid():
                    state_path.unlink(missing_ok=True)
            except Exception:
                state_path.unlink(missing_ok=True)


def _xdg_data_home() -> Path:
    if xdg := os.environ.get("XDG_DATA_HOME"):
        return Path(xdg)
    return Path.home() / ".local" / "share"


def _desktop_paths() -> tuple[Path, Path]:
    data_home = _xdg_data_home()
    apps_dir = data_home / "applications"
    icon_path = data_home / "icons" / "hicolor" / "scalable" / "apps" / "onegrab.svg"
    return apps_dir / "onegrab.desktop", icon_path


def _refresh_desktop_database(apps_dir: Path) -> None:
    if updater := shutil.which("update-desktop-database"):
        try:
            subprocess.run(
                [updater, str(apps_dir)],
                capture_output=True,
                check=False,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            pass


def install_desktop() -> tuple[Path, Path]:
    """Install XDG desktop launcher entry and icon for onegrab."""
    desktop_path, icon_dst = _desktop_paths()
    icon_src = STATIC_DIR / "icon.svg"

    desktop_path.parent.mkdir(parents=True, exist_ok=True)
    icon_dst.parent.mkdir(parents=True, exist_ok=True)

    exe = shutil.which("onegrab") or sys.argv[0]
    exe_resolved = str(Path(exe).resolve())
    exec_cmd = f'"{exe_resolved}" app' if " " in exe_resolved else f"{exe_resolved} app"

    wm_class = WAYLAND_APP_ID if os.environ.get("WAYLAND_DISPLAY") else "onegrab"
    desktop_content = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=onegrab\n"
        "GenericName=OneNote downloader\n"
        "Comment=Download, browse and export OneNote notebooks\n"
        f"Exec={exec_cmd}\n"
        "Icon=onegrab\n"
        "Terminal=false\n"
        "Categories=Office;Viewer;\n"
        "Keywords=onenote;notebook;sharepoint;export;notes;\n"
        f"StartupWMClass={wm_class}\n"
        "StartupNotify=true\n"
    )
    desktop_path.write_text(desktop_content, encoding="utf-8")
    shutil.copy2(icon_src, icon_dst)
    _refresh_desktop_database(desktop_path.parent)
    return desktop_path, icon_dst


def uninstall_desktop() -> tuple[Path, Path]:
    """Remove XDG desktop launcher entry and icon for onegrab."""
    desktop_path, icon_dst = _desktop_paths()
    desktop_path.unlink(missing_ok=True)
    icon_dst.unlink(missing_ok=True)
    if desktop_path.parent.is_dir():
        _refresh_desktop_database(desktop_path.parent)
    return desktop_path, icon_dst

