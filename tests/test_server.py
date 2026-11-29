"""Tests for onegrab web server, REST API, SSE, static files, and security guards."""

from __future__ import annotations

import contextlib
import json
import re
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from onegrab import server
from onegrab.demo import FakeTransport
from onegrab.server import STATIC_DIR, create_app
from onegrab.service import OneGrab


def parse_sse_events(raw_text: str) -> list[dict]:
    """Parse raw SSE text into structured events."""
    events = []
    blocks = raw_text.strip().split("\n\n")
    for block in blocks:
        if not block.strip() or block.startswith(":"):
            continue
        ev = {"id": None, "event": "message", "data": None}
        for line in block.split("\n"):
            if line.startswith("id:"):
                ev["id"] = int(line[3:].strip())
            elif line.startswith("event:"):
                ev["event"] = line[6:].strip()
            elif line.startswith("data:"):
                ev["data"] = json.loads(line[5:].strip())
        if ev["id"] is not None or ev["data"] is not None:
            events.append(ev)
    return events


def test_server_state_and_library_empty(sample_root: Path, tmp_path: Path) -> None:
    site_url = "https://demo.sharepoint.example/sites/Demo"
    fake = FakeTransport.from_directory(sample_root, site_url)
    og = OneGrab(out_dir=tmp_path / "data", transport_factory=lambda: contextlib.nullcontext(fake))
    app = create_app(og, demo=True, allow_hosts=("testserver",))
    client = TestClient(app)

    # 1. /api/state
    res = client.get("/api/state")
    assert res.status_code == 200
    st = res.json()
    assert "version" in st
    assert st["demo"] is True
    assert st["busy"] is False
    assert st["out_dir"] == str(tmp_path / "data")

    # /api/library empty
    res_lib = client.get("/api/library")
    assert res_lib.status_code == 200
    assert res_lib.json() == {"notebooks": []}


def test_server_discover_and_auth_expired(sample_root: Path, tmp_path: Path) -> None:
    site_url = "https://demo.sharepoint.example/sites/Demo"
    fake = FakeTransport.from_directory(sample_root, site_url)
    og = OneGrab(out_dir=tmp_path / "data", transport_factory=lambda: contextlib.nullcontext(fake))
    app = create_app(og, demo=True, allow_hosts=("testserver",))
    client = TestClient(app)

    # 2. Discover returns 1 notebook
    res = client.post("/api/discover", json={"url": site_url})
    assert res.status_code == 200
    nbs = res.json()["notebooks"]
    assert len(nbs) == 1
    assert nbs[0]["name"] == "Notebook created on OneNote App"

    # Expire auth -> 401 login_required
    fake.expire_auth()
    res_exp = client.post("/api/discover", json={"url": site_url})
    assert res_exp.status_code == 401
    err = res_exp.json()
    assert err["error"] == "login_required"


def test_server_full_sync_job_and_file_security(sample_root: Path, tmp_path: Path) -> None:
    site_url = "https://demo.sharepoint.example/sites/Demo"
    fake = FakeTransport.from_directory(sample_root, site_url)
    og = OneGrab(out_dir=tmp_path / "data", transport_factory=lambda: contextlib.nullcontext(fake))
    app = create_app(og, demo=True, allow_hosts=("testserver",))
    client = TestClient(app)

    # 3. Full job: POST /api/sync
    res = client.post("/api/sync", json={"url": site_url, "convert": True})
    assert res.status_code == 202
    job_id = res.json()["job"]

    deadline = time.time() + 60
    final_job = None
    while time.time() < deadline:
        res_job = client.get(f"/api/jobs/{job_id}")
        assert res_job.status_code == 200
        data = res_job.json()
        if data["status"] in ("done", "failed", "cancelled"):
            final_job = data
            break
        time.sleep(0.2)

    assert final_job is not None, "sync job timed out"
    assert final_job["status"] == "done"

    # /api/library has 1 notebook
    res_lib = client.get("/api/library")
    assert res_lib.status_code == 200
    notebooks = res_lib.json()["notebooks"]
    assert len(notebooks) == 1
    slug = notebooks[0]["slug"]
    assert notebooks[0]["url"] != ""

    # Manifest
    res_mf = client.get(f"/api/notebooks/{slug}/manifest")
    assert res_mf.status_code == 200
    mf = res_mf.json()
    assert len(mf["sections"]) >= 4

    # Search hit
    res_search = client.get(f"/api/search?q=note&slug={slug}")
    assert res_search.status_code == 200
    hits = res_search.json()["hits"]
    assert len(hits) >= 1

    # /files/... returns page with CSP header
    first_page_html = mf["sections"][0]["pages"][0]["html"]
    res_file = client.get(f"/files/{slug}/{first_page_html}")
    assert res_file.status_code == 200
    csp = res_file.headers.get("Content-Security-Policy", "")
    assert "default-src 'self'" in csp
    assert "script-src 'none'" in csp
    assert "frame-ancestors 'self'" in csp
    assert res_file.headers.get("X-Content-Type-Options") == "nosniff"

    # Traversal security: never 200
    res_trav1 = client.get(f"/files/{slug}/../../etc/passwd")
    assert res_trav1.status_code in (400, 404)
    res_trav2 = client.get(f"/files/{slug}/%2e%2e/%2e%2e/etc/passwd")
    assert res_trav2.status_code in (400, 404)
    res_trav3 = client.get(f"/files/{slug}/..%2f..%2fetc/passwd")
    assert res_trav3.status_code in (400, 404)


def test_server_sse_monotonic_and_replay(sample_root: Path, tmp_path: Path) -> None:
    site_url = "https://demo.sharepoint.example/sites/Demo"
    fake = FakeTransport.from_directory(sample_root, site_url)
    og = OneGrab(out_dir=tmp_path / "data", transport_factory=lambda: contextlib.nullcontext(fake))
    app = create_app(og, demo=True, allow_hosts=("testserver",))
    client = TestClient(app)

    # Run sync to completion
    res = client.post("/api/sync", json={"url": site_url, "convert": True})
    assert res.status_code == 202
    job_id = res.json()["job"]

    for _ in range(120):
        if client.get(f"/api/jobs/{job_id}").json()["status"] == "done":
            break
        time.sleep(0.2)

    # 4. Read SSE events fully
    res_sse = client.get(f"/api/jobs/{job_id}/events")
    assert res_sse.status_code == 200
    events = parse_sse_events(res_sse.text)
    assert len(events) >= 5

    # Check monotonic IDs
    ids = [e["id"] for e in events]
    assert ids == sorted(ids)
    assert len(ids) == len(set(ids))

    # Last event must be 'end'
    assert events[-1]["event"] == "end"
    assert events[-1]["data"]["status"] == "done"

    # Replay with Last-Event-ID: 3 skips first 3
    res_replay = client.get(f"/api/jobs/{job_id}/events", headers={"Last-Event-ID": "3"})
    assert res_replay.status_code == 200
    replay_events = parse_sse_events(res_replay.text)
    replay_ids = [e["id"] for e in replay_events]
    assert len(replay_ids) > 0
    assert all(i > 3 for i in replay_ids)
    assert replay_events[-1]["event"] == "end"


def test_server_concurrency_lock_and_cancel(sample_root: Path, tmp_path: Path) -> None:
    site_url = "https://demo.sharepoint.example/sites/Demo"
    fake = FakeTransport.from_directory(sample_root, site_url)

    # Gated transport to pause sync
    gate = threading.Event()
    orig_get_bytes = fake.get_bytes

    def gated_get_bytes(url: str) -> bytes:
        gate.wait(timeout=10)
        return orig_get_bytes(url)

    fake.get_bytes = gated_get_bytes

    og = OneGrab(out_dir=tmp_path / "data", transport_factory=lambda: contextlib.nullcontext(fake))
    app = create_app(og, demo=True, allow_hosts=("testserver",))
    client = TestClient(app)

    try:
        # Start first sync
        res1 = client.post("/api/sync", json={"url": site_url, "convert": True})
        assert res1.status_code == 202
        job_id = res1.json()["job"]

        # Wait a moment for job thread to start and acquire lock
        time.sleep(0.1)

        # 5. While sync runs, a second POST /api/sync -> 409 busy
        res2 = client.post("/api/sync", json={"url": site_url, "convert": True})
        assert res2.status_code == 409
        assert res2.json()["error"] == "busy"

        # Cancel job
        res_cancel = client.post(f"/api/jobs/{job_id}/cancel")
        assert res_cancel.status_code == 200
        assert res_cancel.json() == {"ok": True}
    finally:
        gate.set()

    # Wait for job to finalize
    for _ in range(50):
        st = client.get(f"/api/jobs/{job_id}").json()["status"]
        if st in ("cancelled", "done"):
            break
        time.sleep(0.1)

    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "cancelled"


def test_server_host_and_csrf_guard(sample_root: Path, tmp_path: Path) -> None:
    site_url = "https://demo.sharepoint.example/sites/Demo"
    fake = FakeTransport.from_directory(sample_root, site_url)
    og = OneGrab(out_dir=tmp_path / "data", transport_factory=lambda: contextlib.nullcontext(fake))

    # 6. Guard with testserver allowed
    app = create_app(og, demo=True, allow_hosts=("testserver",))
    client = TestClient(app)

    # Normal request on testserver -> 200
    res_ok = client.get("/api/state")
    assert res_ok.status_code == 200

    # Host: evil.example -> 403
    res_evil_host = client.get("/api/state", headers={"Host": "evil.example"})
    assert res_evil_host.status_code == 403
    assert res_evil_host.json()["error"] == "forbidden_host"

    # POST with Origin: http://evil.example -> 403
    res_evil_origin = client.post(
        "/api/discover",
        json={"url": site_url},
        headers={"Origin": "http://evil.example"},
    )
    assert res_evil_origin.status_code == 403
    assert res_evil_origin.json()["error"] == "forbidden_host"

    # App without testserver in allow_hosts rejects testserver
    app_no_testserver = create_app(og, demo=True)
    client_no_testserver = TestClient(app_no_testserver)
    res_reject = client_no_testserver.get("/api/state")
    assert res_reject.status_code == 403


def test_server_static_files_and_regex_check(sample_root: Path, tmp_path: Path) -> None:
    site_url = "https://demo.sharepoint.example/sites/Demo"
    fake = FakeTransport.from_directory(sample_root, site_url)
    og = OneGrab(out_dir=tmp_path / "data", transport_factory=lambda: contextlib.nullcontext(fake))
    app = create_app(og, demo=True, allow_hosts=("testserver",))
    client = TestClient(app)

    # 7. Static / returns HTML containing 'onegrab'
    res_root = client.get("/")
    assert res_root.status_code == 200
    html_content = res_root.text
    assert "onegrab" in html_content

    # Every file referenced from index.html exists
    index_html_path = STATIC_DIR / "index.html"
    assert index_html_path.is_file()
    index_text = index_html_path.read_text(encoding="utf-8")

    src_refs = re.findall(r'(?:src|href)=["\'](/[^"\']+)["\']', index_text)
    assert len(src_refs) >= 2
    for ref in src_refs:
        rel_path = ref.lstrip("/")
        file_path = STATIC_DIR / rel_path
        assert file_path.is_file(), f"Referenced file {ref} does not exist"

    # Scan static directory for forbidden constructs
    forbidden_js_pattern = re.compile(
        r"innerHTML|insertAdjacentHTML|outerHTML|document\.write|eval\(|new Function"
    )
    url_pattern = re.compile(r"https?://[^\s\"'>]+")

    # Documented allow-list for URLs: only in placeholder and SVG namespace
    allowed_urls = {
        "https://contoso.sharepoint.com/sites/Class-2026",
        "http://www.w3.org/2000/svg",
    }

    for file_path in STATIC_DIR.rglob("*"):
        if not file_path.is_file():
            continue
        text = file_path.read_text(encoding="utf-8", errors="replace")

        # No forbidden JS
        match_js = forbidden_js_pattern.search(text)
        assert (
            match_js is None
        ), f"Forbidden JS construct {match_js.group(0)!r} in {file_path.name}"

        # No unexpected external URLs
        urls = url_pattern.findall(text)
        for u in urls:
            assert u in allowed_urls, f"Forbidden external URL {u!r} found in {file_path.name}"


def test_server_dates_api(tmp_path: Path) -> None:
    out_dir = tmp_path / "data"
    nb_dir = out_dir / "math"
    nb_dir.mkdir(parents=True)
    (nb_dir / "notebook.json").write_text('{"name": "Math", "slug": "math"}', encoding="utf-8")

    og = OneGrab(out_dir=out_dir)
    app = create_app(og, demo=True, allow_hosts=("testserver",))
    client = TestClient(app)

    # 404 on unknown slug
    assert client.get("/api/notebooks/unknown/dates").status_code == 404

    # Empty initially
    res = client.get("/api/notebooks/math/dates")
    assert res.status_code == 200
    assert res.json() == {"exams": [], "window": {"from": None, "until": None}}

    # PUT invalid date -> 400
    bad = client.put(
        "/api/notebooks/math/dates",
        json={"exams": [{"date": "not-a-date", "label": "X"}]},
    )
    assert bad.status_code == 400

    # PUT valid dates
    put_res = client.put(
        "/api/notebooks/math/dates",
        json={
            "exams": [
                {"date": "2099-05-01", "label": "Final"},
                {"date": "2020-01-10", "label": "Midterm"},
            ]
        },
    )
    assert put_res.status_code == 200
    payload = put_res.json()
    assert payload["exams"] == [
        {"date": "2020-01-10", "label": "Midterm"},
        {"date": "2099-05-01", "label": "Final"},
    ]
    assert payload["window"] == {"from": "2020-01-10", "until": "2099-05-01"}

    # GET returns saved data
    get_res = client.get("/api/notebooks/math/dates")
    assert get_res.status_code == 200
    assert get_res.json() == payload


def test_server_export_open_path_and_pick_folder(
    sample_root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from onegrab.convert import find_one2html

    if find_one2html() is None:
        pytest.skip("one2html not available")

    site_url = "https://demo.sharepoint.example/sites/Demo"
    fake = FakeTransport.from_directory(sample_root, site_url)
    og = OneGrab(out_dir=tmp_path / "data", transport_factory=lambda: contextlib.nullcontext(fake))
    res = og.sync(site_url)[0]
    slug = res.slug

    monkeypatch.setattr(server.shutil, "which", lambda name: None)
    app = create_app(og, demo=True, allow_hosts=("testserver",))
    client = TestClient(app)

    state = client.get("/api/state").json()
    assert state["folder_picker"] is False
    assert "export_dir" in state

    # pick-folder returns 501 when zenity missing
    pick_res = client.post("/api/pick-folder", json={"start": None})
    assert pick_res.status_code == 501
    assert pick_res.json()["error"] == "no_picker"

    # open-path returns 403 for non-target path
    forbidden = client.post("/api/open-path", json={"path": str(tmp_path / "other")})
    assert forbidden.status_code == 403

    # Export one section
    mf = client.get(f"/api/notebooks/{slug}/manifest").json()
    first_rel = mf["sections"][0]["rel"]
    export_target = tmp_path / "out_export"

    exp_res = client.post(
        f"/api/notebooks/{slug}/export",
        json={"sections": [first_rel], "target": str(export_target), "formats": ["html", "md"]},
    )
    assert exp_res.status_code == 200
    assert exp_res.json()["sections"] == 1
    assert (export_target / "index.html").is_file()

    # Invalid export (inside out_dir) -> 400
    bad_exp = client.post(
        f"/api/notebooks/{slug}/export",
        json={"sections": [first_rel], "target": str(tmp_path / "data" / "inside")},
    )
    assert bad_exp.status_code == 400

    # Now open-path sees export_target as allowed (returns 501 because xdg-open is mocked None)
    open_allowed = client.post("/api/open-path", json={"path": str(export_target)})
    assert open_allowed.status_code == 501


def test_server_user_css(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    og = OneGrab(out_dir=tmp_path / "data")
    app = create_app(og, demo=True, allow_hosts=("testserver",))
    client = TestClient(app)

    cfg_dir = tmp_path / "xdg-config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(cfg_dir))

    res_missing = client.get("/user.css")
    assert res_missing.status_code == 200
    assert res_missing.headers["content-type"].startswith("text/css")
    assert res_missing.text == ""

    css_file = cfg_dir / "onegrab" / "user.css"
    css_file.parent.mkdir(parents=True)
    css_file.write_text(":root { --primary: #112233; }\n", encoding="utf-8")

    res_present = client.get("/user.css")
    assert res_present.status_code == 200
    assert "--primary: #112233" in res_present.text
