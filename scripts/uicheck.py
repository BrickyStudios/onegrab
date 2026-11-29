#!/usr/bin/env python3
"""Hang-proof UI checks for onegrab. Every call starts its own demo server, runs one headless
Chromium job under a hard timeout, and stops everything again. Nothing is left running.

  uv run python scripts/uicheck.py shot ROUTE WxH OUT.png [--dark] [--empty]
  uv run python scripts/uicheck.py overflow ROUTE W [--empty]     prints "<sw> <cw> OK|OVERFLOW"
  uv run python scripts/uicheck.py eval ROUTE W 'js expression'   evaluates in the page after load
  uv run python scripts/uicheck.py flow [--shots DIR]             full click-through with assertions

ROUTE is a hash route such as '#/', '#/add' or '#/nb/{slug}' ({slug} is the demo notebook).
Unless --empty is given the demo notebook is synced through the HTTP API first.
Env: UICHECK_TIMEOUT = seconds for the whole call (default 150).
Needs tests/samples (run scripts/fetch_samples.sh).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "tests" / "samples"
DEMO_URL = "https://demo.sharepoint.example/sites/Demo"
SLUG = "notebook-created-on-onenote-app"
TIMEOUT = int(os.environ.get("UICHECK_TIMEOUT", "150"))


def _alarm(_sig, _frm):
    print("uicheck: hard timeout", file=sys.stderr)
    os._exit(124)


class Server:
    def __enter__(self):
        if not SAMPLES.is_dir():
            sys.exit("tests/samples missing - run scripts/fetch_samples.sh")
        self.tmp = tempfile.TemporaryDirectory(prefix="uicheck-")
        self.log = Path(self.tmp.name) / "server.log"
        self.proc = subprocess.Popen(
            [
                "uv",
                "run",
                "--project",
                str(ROOT),
                "onegrab",
                "serve",
                "--demo",
                str(SAMPLES),
                "--port",
                "0",
                "--no-open",
                "--out",
                str(Path(self.tmp.name) / "out"),
            ],
            # isolate from the user's own config (user.css theme)
            env={**os.environ, "XDG_CONFIG_HOME": str(Path(self.tmp.name) / "config")},
            stdout=open(self.log, "w"),
            stderr=subprocess.STDOUT,
            cwd=ROOT,
            start_new_session=True,
        )
        deadline = time.time() + 30
        self.url = ""
        while time.time() < deadline:
            m = re.search(r"http://127\.0\.0\.1:\d+/?", self.log.read_text())
            if m:
                self.url = m.group(0).rstrip("/")
                break
            if self.proc.poll() is not None:
                sys.exit("server exited:\n" + self.log.read_text())
            time.sleep(0.2)
        if not self.url:
            sys.exit("server did not print its URL:\n" + self.log.read_text())
        for _ in range(50):
            try:
                urllib.request.urlopen(self.url + "/api/state", timeout=2).read()
                break
            except Exception:
                time.sleep(0.2)
        return self

    def __exit__(self, *exc):
        try:
            os.killpg(self.proc.pid, signal.SIGTERM)
            self.proc.wait(timeout=5)
        except Exception:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except Exception:
                pass
        self.tmp.cleanup()

    def api(self, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            self.url + path, data=data, headers={"Content-Type": "application/json"} if data else {}
        )
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())

    def seed(self):
        job = self.api(
            "/api/sync", {"url": DEMO_URL, "names": None, "recycle_bin": False, "convert": True}
        )["job"]
        for _ in range(240):
            st = self.api(f"/api/jobs/{job}")
            if st["status"] != "running":
                if st["status"] != "done":
                    sys.exit(f"seed failed: {st}")
                return
            time.sleep(0.5)
        sys.exit("seed timed out")


def browser(pw, w, h, dark):
    b = pw.chromium.launch(headless=True)
    ctx = b.new_context(
        viewport={"width": w, "height": h}, color_scheme="dark" if dark else "light"
    )
    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(f"pageerror: {e}"))
    page.on("console", lambda m: m.type == "error" and page.errors.append(f"console: {m.text}"))
    page.on("requestfailed", lambda r: page.errors.append(f"requestfailed: {r.url}"))
    page.on(
        "response",
        lambda r: (
            r.status >= 400
            and not r.url.endswith("favicon.ico")
            and page.errors.append(f"http {r.status}: {r.url}")
        ),
    )
    return b, page


def route_url(srv, route):
    return srv.url + "/" + route.replace("{slug}", SLUG)


def cmd_shot(a):
    from playwright.sync_api import sync_playwright

    w, h = (int(x) for x in a.size.split("x"))
    with Server() as srv, sync_playwright() as pw:
        if not a.empty:
            srv.seed()
        b, page = browser(pw, w, h, a.dark)
        page.goto(route_url(srv, a.route))
        page.wait_for_load_state("networkidle")
        time.sleep(0.6)
        page.screenshot(path=a.out, full_page=a.full)
        print(
            f"saved {a.out} ({w}x{h}, {'dark' if a.dark else 'light'}); errors: {len(page.errors)}"
        )
        for e in page.errors:
            print("  ", e)
        b.close()


def cmd_overflow(a):
    from playwright.sync_api import sync_playwright

    with Server() as srv, sync_playwright() as pw:
        if not a.empty:
            srv.seed()
        b, page = browser(pw, int(a.width), 800, False)
        page.goto(route_url(srv, a.route))
        page.wait_for_load_state("networkidle")
        time.sleep(0.5)
        sw, cw = page.evaluate(
            "[document.documentElement.scrollWidth, document.documentElement.clientWidth]"
        )
        print(sw, cw, "OK" if sw <= cw else "OVERFLOW")
        b.close()
        sys.exit(0 if sw <= cw else 1)


def cmd_eval(a):
    from playwright.sync_api import sync_playwright

    with Server() as srv, sync_playwright() as pw:
        srv.seed()
        b, page = browser(pw, int(a.width), 800, False)
        page.goto(route_url(srv, a.route))
        page.wait_for_load_state("networkidle")
        time.sleep(0.5)
        print(json.dumps(page.evaluate(a.expr), indent=1, default=str))
        b.close()


def cmd_flow(a):
    from playwright.sync_api import expect, sync_playwright

    shots = Path(a.shots) if a.shots else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    failures = []

    def step(name, fn):
        try:
            fn()
            print(f"PASS {name}")
        except Exception as e:  # noqa: BLE001
            failures.append(name)
            print(f"FAIL {name}: {str(e).splitlines()[0][:300]}")

    def tid(page, t):
        return page.get_by_test_id(t)

    def shot(page, name):
        time.sleep(0.5)  # let CSS transitions settle
        if shots:
            page.screenshot(path=str(shots / f"{name}.png"))

    with Server() as srv, sync_playwright() as pw:
        b, page = browser(pw, 1280, 800, a.dark)
        page.set_default_timeout(15000)
        page.goto(srv.url + "/")

        def empty_library():
            expect(tid(page, "library-empty")).to_be_visible()
            expect(tid(page, "demo-banner")).to_be_visible()
            shot(page, "01-library-empty")

        def find():
            tid(page, "nav-add").click()
            tid(page, "url-input").fill(DEMO_URL)
            tid(page, "find-btn").click()
            expect(tid(page, "nb-item")).to_have_count(1)
            expect(tid(page, "nb-item")).to_contain_text("Notebook created on OneNote App")
            expect(tid(page, "download-btn")).to_be_enabled()
            shot(page, "02-add-found")

        def download():
            tid(page, "download-btn").click()
            page.wait_for_url(re.compile(r"#/sync/"))
            expect(tid(page, "sync-status")).to_have_attribute("data-state", "done", timeout=90000)
            assert tid(page, "sync-row").count() >= 4, "expected >= 4 sync rows"
            assert re.search(r"\d+\s*/\s*\d+", tid(page, "sync-total").inner_text()), (
                "counter format"
            )
            expect(tid(page, "open-notebook-btn").first).to_be_visible()
            shot(page, "03-sync-done")

        def browse():
            tid(page, "open-notebook-btn").first.click()
            page.wait_for_url(re.compile(r"#/nb/"))
            expect(tid(page, "section-tab").first).to_be_visible()
            assert tid(page, "section-tab").count() >= 4, "expected >= 4 section tabs"
            tid(page, "section-tab").first.click()
            expect(tid(page, "page-item").first).to_be_visible()
            tid(page, "page-item").first.click()
            frame = page.frame_locator("[data-testid=page-frame]")
            expect(frame.locator("body")).not_to_be_empty()
            assert len(frame.locator("body").inner_text()) > 0, "empty page"
            shot(page, "04-browse")

        def search():
            tid(page, "rail-search").click()
            tid(page, "search-input").fill("note")
            expect(tid(page, "search-hit").first).to_be_visible()
            assert page.locator("mark").count() >= 1, "no <mark> in hits"
            shot(page, "05-search")
            tid(page, "search-hit").first.click()
            frame = page.frame_locator("[data-testid=page-frame]")
            expect(frame.locator("body")).not_to_be_empty()
            page.keyboard.press("Escape")

        def browse_pane():
            expect(tid(page, "rail")).to_be_visible()
            expect(tid(page, "section-tree")).to_be_visible()
            expect(tid(page, "nb-switch")).to_be_visible()
            assert tid(page, "section-group").count() >= 2, "expected >= 2 section groups"

            first_collapsed = page.locator(
                '[data-testid="section-group"][aria-expanded="false"]:visible'
            ).first
            expect(first_collapsed).to_be_visible()
            group_path = first_collapsed.get_attribute("data-path")
            collapsed_group = page.locator(
                f'[data-testid="section-group"][data-path="{group_path}"]'
            )
            child_tab = collapsed_group.locator("..").locator('[data-testid="section-tab"]').first
            expect(child_tab).not_to_be_visible()
            collapsed_group.click()
            expect(child_tab).to_be_visible()
            collapsed_group.click()
            expect(child_tab).not_to_be_visible()

            tid(page, "section-tab").first.click()
            expect(tid(page, "page-item").first).to_be_visible()
            paddings = tid(page, "page-item").evaluate_all(
                "els => els.map(el => parseFloat(getComputedStyle(el).paddingLeft))"
            )
            assert paddings and all(p >= 12 for p in paddings), (
                f"unexpected paddingLeft: {paddings}"
            )
            frame = page.frame_locator("[data-testid=page-frame]")
            expect(frame.locator("body")).not_to_be_empty()

            tid(page, "nb-switch").click()
            expect(tid(page, "nb-switch-item").first).to_be_visible()
            assert tid(page, "nb-switch-item").count() >= 1, "expected >= 1 nb-switch-item"
            page.keyboard.press("Escape")
            expect(tid(page, "nb-switch-item").first).not_to_be_visible()

            page.set_viewport_size({"width": 390, "height": 844})
            tid(page, "rail-nav").click()
            expect(tid(page, "page-item").first).to_be_visible()
            tid(page, "page-item").first.click()
            expect(tid(page, "page-item").first).not_to_be_visible()
            expect(frame.locator("body")).not_to_be_empty()
            sw, cw = page.evaluate(
                "[document.documentElement.scrollWidth, document.documentElement.clientWidth]"
            )
            assert sw <= cw, f"horizontal overflow at 390px: {sw} > {cw}"
            page.set_viewport_size({"width": 1280, "height": 800})

        def library():
            tid(page, "nav-library").click()
            expect(tid(page, "nb-card")).to_have_count(1)
            expect(tid(page, "library-empty")).to_have_count(0)
            shot(page, "06-library")

        def resync():
            tid(page, "sync-now-btn").first.click()
            page.wait_for_url(re.compile(r"#/sync/"))
            expect(tid(page, "sync-status")).to_have_attribute("data-state", "done", timeout=90000)

        def no_overflow_mobile():
            page.set_viewport_size({"width": 390, "height": 844})
            for r in ("#/", "#/add", f"#/nb/{SLUG}"):
                page.goto(srv.url + "/" + r)
                page.wait_for_load_state("networkidle")
                time.sleep(0.3)
                sw, cw = page.evaluate(
                    "[document.documentElement.scrollWidth, document.documentElement.clientWidth]"
                )
                assert sw <= cw, f"horizontal overflow on {r}: {sw} > {cw}"
                shot(page, "m-" + (r.strip("#/").replace("/", "-") or "library"))

        def api_guard():
            req = urllib.request.Request(srv.url + "/api/state", headers={"Host": "evil.example"})
            try:
                urllib.request.urlopen(req, timeout=5)
                raise AssertionError("evil Host accepted")
            except urllib.error.HTTPError as e:
                assert e.code == 403, e.code

        def export_flow():
            page.set_viewport_size({"width": 1280, "height": 800})
            page.goto(srv.url + f"/#/nb/{SLUG}")
            page.wait_for_load_state("networkidle")
            tid(page, "export-btn").click()
            page.wait_for_url(re.compile(rf"#/nb/{SLUG}/export$"))
            expect(tid(page, "export-tree")).to_be_visible()
            assert tid(page, "export-section").count() >= 1, "expected >= 1 export-section"

            tid(page, "exam-date").fill("2000-01-01")
            tid(page, "exam-label").fill("Baseline")
            tid(page, "exam-add").click()
            expect(tid(page, "exams-card")).to_contain_text("Baseline")
            expect(tid(page, "range-last-exam")).to_be_enabled()

            tid(page, "range-last-exam").click()
            tid(page, "range-tick").click()
            expect(tid(page, "export-summary")).to_contain_text(re.compile(r"[1-9]\d*\s+section"))

            export_tmp = Path(tempfile.mkdtemp(prefix="uicheck-export-"))
            try:
                tid(page, "export-target").fill(str(export_tmp))
                tid(page, "export-run").click()
                expect(tid(page, "export-result")).to_contain_text("Exported")
                assert (export_tmp / "index.html").is_file(), "exported index.html missing"
            finally:
                shutil.rmtree(export_tmp, ignore_errors=True)

            if shots:
                page.emulate_media(color_scheme="light")
                shot(page, "export-light")
                page.emulate_media(color_scheme="dark")
                shot(page, "export-dark")
                page.emulate_media(color_scheme="dark" if a.dark else "light")

        step("empty library + demo banner", empty_library)
        step("find notebooks", find)
        step("download + live progress", download)
        step("browse notebook, open page", browse)
        step("search + highlight", search)
        step("browse pane layout, tree, switcher, mobile drawer", browse_pane)
        step("library shows card", library)
        step("sync now again", resync)
        step("no horizontal overflow at 390px", no_overflow_mobile)
        step("host guard rejects foreign Host header", api_guard)
        step("export view + exam preset + export", export_flow)
        print(f"console errors: {len(page.errors)}")
        for e in page.errors:
            print("  ", e)
        b.close()
    ok = not failures and not page.errors
    print(
        "RESULT:",
        "ALL PASS" if ok else f"FAILED ({len(failures)} steps, {len(page.errors)} console errors)",
    )
    sys.exit(0 if ok else 1)


def main():
    signal.signal(signal.SIGALRM, _alarm)
    signal.alarm(TIMEOUT)
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("shot")
    s.add_argument("route")
    s.add_argument("size")
    s.add_argument("out")
    s.add_argument("--dark", action="store_true")
    s.add_argument("--empty", action="store_true")
    s.add_argument("--full", action="store_true")
    s.set_defaults(fn=cmd_shot)
    o = sub.add_parser("overflow")
    o.add_argument("route")
    o.add_argument("width")
    o.add_argument("--empty", action="store_true")
    o.set_defaults(fn=cmd_overflow)
    e = sub.add_parser("eval")
    e.add_argument("route")
    e.add_argument("width")
    e.add_argument("expr")
    e.set_defaults(fn=cmd_eval)
    f = sub.add_parser("flow")
    f.add_argument("--shots")
    f.add_argument("--dark", action="store_true")
    f.set_defaults(fn=cmd_flow)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
