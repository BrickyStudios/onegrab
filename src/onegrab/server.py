"""Local web server and REST/SSE API for onegrab."""

from __future__ import annotations

import collections
import json
import mimetypes
import os
import queue
import re
import shutil
import subprocess
import threading
import uuid
from collections.abc import AsyncGenerator
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from onegrab.auth import login as auth_login
from onegrab.convert import find_one2html
from onegrab.dates import exam_window, load_exams, save_exams
from onegrab.export import export_sections
from onegrab.models import Event
from onegrab.service import OneGrab
from onegrab.sharepoint import discover as sp_discover
from onegrab.sharepoint import list_libraries, split_url
from onegrab.sync import safe_join
from onegrab.transport import AuthExpired, TransportError

__version__ = "0.1.0"
STATIC_DIR = Path(__file__).resolve().parent / "static"


def _err(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"error": code, "message": message})


class Job:
    """In-memory representation of an asynchronous task (sync or login)."""

    def __init__(self, job_id: str, kind: str) -> None:
        self.id = job_id
        self.kind = kind
        self.status = "running"  # "running" | "done" | "failed" | "cancelled"
        self.results: list[dict] = []
        self.error: str | None = None
        self.cancel_event = threading.Event()
        self.events: list[tuple[int, str, dict]] = []
        self._next_event_id: int = 1
        self._subscribers: list[queue.Queue[tuple[int, str, dict]]] = []
        self._lock = threading.Lock()

    def add_event(self, ev_type: str, data: dict) -> None:
        with self._lock:
            ev_id = self._next_event_id
            self._next_event_id += 1
            item = (ev_id, ev_type, data)
            self.events.append(item)
            for sub in list(self._subscribers):
                try:
                    sub.put_nowait(item)
                except Exception:
                    pass

    def subscribe(self) -> queue.Queue[tuple[int, str, dict]]:
        q: queue.Queue[tuple[int, str, dict]] = queue.Queue()
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[tuple[int, str, dict]]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "results": self.results,
            "error": self.error,
        }


def _get_hostname(host_header: str) -> str:
    if not host_header:
        return ""
    if host_header.startswith("["):
        idx = host_header.find("]")
        if idx != -1:
            return host_header[1:idx].lower()
    return host_header.split(":")[0].strip().lower()


def _default_export_dir() -> Path:
    if env_docs := os.environ.get("XDG_DOCUMENTS_DIR"):
        return Path(env_docs) / "onegrab"
    if xdg_user_dir := shutil.which("xdg-user-dir"):
        try:
            proc = subprocess.run(
                [xdg_user_dir, "DOCUMENTS"],
                capture_output=True,
                text=True,
                timeout=2,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return Path(proc.stdout.strip()) / "onegrab"
        except (OSError, subprocess.SubprocessError):
            pass
    return Path.home() / "Documents" / "onegrab"


def create_app(
    service: OneGrab,
    *,
    demo: bool = False,
    allow_hosts: tuple[str, ...] = (),
    skip_host_check: bool = False,
) -> FastAPI:
    """Create and configure the FastAPI application."""
    app = FastAPI(title="onegrab", docs_url=None, redoc_url=None, openapi_url=None)

    global_lock = threading.Lock()
    jobs_lock = threading.Lock()
    jobs: collections.OrderedDict[str, Job] = collections.OrderedDict()
    export_targets_lock = threading.Lock()
    export_targets: set[Path] = set()

    allowed_hostnames = {"localhost", "127.0.0.1", "::1", "[::1]"} | {
        h.lower() for h in allow_hosts
    }

    def store_job(job: Job) -> None:
        with jobs_lock:
            jobs[job.id] = job
            while len(jobs) > 20:
                jobs.popitem(last=False)

    def get_job(job_id: str) -> Job | None:
        with jobs_lock:
            return jobs.get(job_id)

    # 1. DNS-rebinding & CSRF guard middleware
    @app.middleware("http")
    async def guard_middleware(request: Request, call_next) -> Response:
        if not skip_host_check:
            host_header = request.headers.get("host", "")
            req_hostname = _get_hostname(host_header)
            if not req_hostname or req_hostname not in allowed_hostnames:
                return _err(403, "forbidden_host", "Forbidden host")

            if request.method in ("POST", "PUT", "PATCH", "DELETE"):
                origin = request.headers.get("origin")
                if origin:
                    parsed = urlsplit(origin)
                    origin_hostname = (parsed.hostname or "").lower()
                    if origin_hostname != req_hostname:
                        return _err(403, "forbidden_host", "Origin host forbidden")

        return await call_next(request)

    # Exception handlers
    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(_req: Request, exc: StarletteHTTPException) -> JSONResponse:
        code_map = {
            400: "bad_request",
            401: "login_required",
            403: "forbidden_host",
            404: "not_found",
            409: "busy",
        }
        return _err(exc.status_code, code_map.get(exc.status_code, "internal"), str(exc.detail))

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        _req: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return _err(400, "bad_request", str(exc))

    @app.exception_handler(Exception)
    async def general_exception_handler(_req: Request, exc: Exception) -> JSONResponse:
        return _err(500, "internal", str(exc))

    # --- API Endpoints ---

    @app.get("/api/state")
    async def get_state() -> dict:
        one2html_path = find_one2html()
        export_dir = await run_in_threadpool(_default_export_dir)
        return {
            "version": __version__,
            "out_dir": str(service.out_dir),
            "demo": demo,
            "one2html": str(one2html_path) if one2html_path else None,
            "busy": global_lock.locked(),
            "folder_picker": bool(shutil.which("zenity")),
            "export_dir": str(export_dir),
        }

    @app.post("/api/login")
    async def post_login(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad_request", "Invalid JSON body")

        url = body.get("url")
        if not url or not isinstance(url, str):
            return _err(400, "bad_request", "Missing required field: url")

        if not global_lock.acquire(blocking=False):
            return _err(409, "busy", "Another operation is in progress")

        job_id = uuid.uuid4().hex[:12]
        job = Job(job_id=job_id, kind="login")
        store_job(job)

        def run_login() -> None:
            try:
                if demo:
                    job.add_event(
                        "progress",
                        {"kind": "status", "message": "Demo mode: sign-in succeeded"},
                    )
                    job.status = "done"
                    job.add_event("progress", {"kind": "done", "ok": True})
                else:

                    def on_status(msg: str) -> None:
                        job.add_event("progress", {"kind": "status", "message": str(msg)})

                    ok = auth_login(url, on_status=on_status)
                    job.status = "done" if ok else "failed"
                    if not ok:
                        job.error = "Login timed out"
                    job.add_event("progress", {"kind": "done", "ok": ok})
            except Exception as exc:
                job.status = "failed"
                job.error = str(exc)
                job.add_event("progress", {"kind": "done", "ok": False})
            finally:
                global_lock.release()
                job.add_event("end", job.to_dict())

        threading.Thread(target=run_login, daemon=True).start()
        return JSONResponse(status_code=202, content={"job": job_id})

    @app.post("/api/discover")
    async def post_discover(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad_request", "Invalid JSON body")

        url = body.get("url")
        if not url or not isinstance(url, str):
            return _err(400, "bad_request", "Missing required field: url")

        include_recycle_bin = bool(body.get("recycle_bin", False))

        if not global_lock.acquire(blocking=False):
            return _err(409, "busy", "Another operation is in progress")

        def do_discover() -> JSONResponse:
            try:
                with service.transport_factory() as transport:
                    tenant_url, web_path, folder_path = split_url(url)
                    site_url = tenant_url + web_path
                    libs = []
                    if not folder_path:
                        libs = list_libraries(transport, site_url)
                    discovered = sp_discover(
                        transport, url, include_recycle_bin=include_recycle_bin
                    )
                    if not folder_path and not libs and not discovered:
                        return _err(401, "login_required", "You are not signed in for this site.")
                    return JSONResponse(
                        status_code=200,
                        content={"notebooks": [nb.to_dict() for nb in discovered]},
                    )
            except AuthExpired:
                return _err(401, "login_required", "You are not signed in for this site.")
            except TransportError as exc:
                msg = str(exc)
                if "401" in msg or "403" in msg:
                    return _err(401, "login_required", "You are not signed in for this site.")
                return _err(400, "bad_request", msg)
            except Exception as exc:
                return _err(500, "internal", str(exc))
            finally:
                global_lock.release()

        return await run_in_threadpool(do_discover)

    @app.post("/api/sync")
    async def post_sync(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad_request", "Invalid JSON body")

        url = body.get("url")
        if not url or not isinstance(url, str):
            return _err(400, "bad_request", "Missing required field: url")

        names = body.get("names")
        if names is not None and not isinstance(names, list):
            return _err(400, "bad_request", "names must be a list of strings or null")

        recycle_bin = bool(body.get("recycle_bin", False))
        convert = bool(body.get("convert", True))

        if convert and not find_one2html():
            return _err(409, "no_converter", "one2html is not installed")

        if not global_lock.acquire(blocking=False):
            return _err(409, "busy", "Another operation is in progress")

        job_id = uuid.uuid4().hex[:12]
        job = Job(job_id=job_id, kind="sync")
        store_job(job)

        def run_sync() -> None:
            try:

                def on_progress(ev: Event) -> None:
                    job.add_event("progress", ev.to_dict())

                results = service.sync(
                    url,
                    names=names,
                    include_recycle_bin=recycle_bin,
                    convert=convert,
                    progress=on_progress,
                    cancel=job.cancel_event,
                )
                job.results = [r.to_dict() for r in results]
                if job.cancel_event.is_set():
                    job.status = "cancelled"
                elif any(r.login_expired for r in results):
                    job.status = "failed"
                    job.error = "login_expired"
                elif any(r.errors for r in results):
                    job.status = "failed"
                    job.error = "; ".join(e for r in results for e in r.errors)
                else:
                    job.status = "done"
            except Exception as exc:
                job.status = "failed"
                job.error = str(exc)
            finally:
                global_lock.release()
                job.add_event("end", job.to_dict())

        threading.Thread(target=run_sync, daemon=True).start()
        return JSONResponse(status_code=202, content={"job": job_id})

    @app.get("/api/jobs/{job_id}")
    async def get_job_status(job_id: str) -> JSONResponse:
        job = get_job(job_id)
        if not job:
            return _err(404, "not_found", f"Job not found: {job_id}")
        return JSONResponse(status_code=200, content=job.to_dict())

    @app.post("/api/jobs/{job_id}/cancel")
    async def cancel_job(job_id: str) -> JSONResponse:
        job = get_job(job_id)
        if not job:
            return _err(404, "not_found", f"Job not found: {job_id}")
        job.cancel_event.set()
        return JSONResponse(status_code=200, content={"ok": True})

    @app.get("/api/jobs/{job_id}/events")
    async def get_job_events(job_id: str, request: Request) -> Response:
        job = get_job(job_id)
        if not job:
            return _err(404, "not_found", f"Job not found: {job_id}")

        last_id = 0
        last_id_hdr = request.headers.get("last-event-id")
        if last_id_hdr:
            try:
                last_id = int(last_id_hdr)
            except ValueError:
                last_id = 0

        async def event_generator() -> AsyncGenerator[str, None]:
            q = job.subscribe()
            try:
                # 1. Replay historical events
                with job._lock:
                    history = [e for e in job.events if e[0] > last_id]

                max_sent_id = last_id
                for ev_id, ev_type, data in history:
                    max_sent_id = max(max_sent_id, ev_id)
                    yield f"id: {ev_id}\nevent: {ev_type}\ndata: {json.dumps(data)}\n\n"
                    if ev_type == "end":
                        return

                # 2. Follow live events
                while True:
                    try:
                        item = await run_in_threadpool(q.get, timeout=15.0)
                        ev_id, ev_type, data = item
                        if ev_id > max_sent_id:
                            max_sent_id = ev_id
                            yield f"id: {ev_id}\nevent: {ev_type}\ndata: {json.dumps(data)}\n\n"
                            if ev_type == "end":
                                return
                    except queue.Empty:
                        yield ": ping\n\n"
            finally:
                job.unsubscribe(q)

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/api/library")
    async def get_library() -> dict:
        notebooks = await run_in_threadpool(service.library)
        return {"notebooks": [nb.to_dict() for nb in notebooks]}

    @app.get("/api/notebooks/{slug}/manifest")
    async def get_manifest(slug: str) -> JSONResponse:
        try:
            manifest_data = await run_in_threadpool(service.manifest, slug)
            return JSONResponse(status_code=200, content=manifest_data)
        except FileNotFoundError as exc:
            return _err(404, "not_found", str(exc))
        except ValueError as exc:
            return _err(400, "bad_request", str(exc))

    def _resolve_nb_dir(slug: str) -> Path:
        nb_dir = safe_join(service.out_dir, slug)
        if not (nb_dir / "notebook.json").is_file() and not (nb_dir / "manifest.json").is_file():
            raise FileNotFoundError(f"Notebook not found for slug {slug!r}")
        return nb_dir

    def _dates_payload(exams: list[dict]) -> dict:
        w_from, w_until = exam_window(exams, date.today())
        return {
            "exams": exams,
            "window": {
                "from": w_from.isoformat() if w_from else None,
                "until": w_until.isoformat() if w_until else None,
            },
        }

    @app.get("/api/notebooks/{slug}/dates")
    async def get_dates(slug: str) -> JSONResponse:
        try:
            nb_dir = await run_in_threadpool(_resolve_nb_dir, slug)
            exams = await run_in_threadpool(load_exams, nb_dir)
            return JSONResponse(status_code=200, content=_dates_payload(exams))
        except FileNotFoundError as exc:
            return _err(404, "not_found", str(exc))
        except ValueError as exc:
            return _err(400, "bad_request", str(exc))

    @app.put("/api/notebooks/{slug}/dates")
    async def put_dates(slug: str, request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad_request", "Invalid JSON body")
        if not isinstance(body, dict) or not isinstance(body.get("exams"), list):
            return _err(400, "bad_request", "Body must be an object with an 'exams' list")

        try:
            nb_dir = await run_in_threadpool(_resolve_nb_dir, slug)
            saved = await run_in_threadpool(save_exams, nb_dir, body["exams"])
            return JSONResponse(status_code=200, content=_dates_payload(saved))
        except FileNotFoundError as exc:
            return _err(404, "not_found", str(exc))
        except ValueError as exc:
            return _err(400, "bad_request", str(exc))

    @app.post("/api/notebooks/{slug}/export")
    async def post_export(slug: str, request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad_request", "Invalid JSON body")
        if not isinstance(body, dict):
            return _err(400, "bad_request", "Body must be a JSON object")

        sections = body.get("sections")
        target = body.get("target")
        formats = body.get("formats", ["html", "md"])
        if not isinstance(sections, list) or not all(isinstance(s, str) for s in sections):
            return _err(400, "bad_request", "sections must be a list of strings")
        if not isinstance(target, str) or not target.strip():
            return _err(400, "bad_request", "Missing required field: target")
        if not isinstance(formats, list) or not all(isinstance(f, str) for f in formats):
            return _err(400, "bad_request", "formats must be a list of strings")

        target_path = Path(target.strip()).expanduser()
        try:
            await run_in_threadpool(_resolve_nb_dir, slug)
            res = await run_in_threadpool(
                export_sections,
                service.out_dir,
                slug,
                sections,
                target_path,
                formats=formats,
            )
            with export_targets_lock:
                export_targets.add(Path(res["target"]).resolve())
            return JSONResponse(status_code=200, content=res)
        except FileNotFoundError as exc:
            return _err(404, "not_found", str(exc))
        except ValueError as exc:
            return _err(400, "bad_request", str(exc))

    @app.post("/api/open-path")
    async def post_open_path(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad_request", "Invalid JSON body")
        path_val = body.get("path") if isinstance(body, dict) else None
        if not isinstance(path_val, str) or not path_val.strip():
            return _err(400, "bad_request", "Missing required field: path")

        resolved = Path(path_val.strip()).expanduser().resolve()
        with export_targets_lock:
            allowed = resolved in export_targets
        if not allowed:
            return _err(403, "forbidden", "Path is not an export target of this session")

        xdg_open = shutil.which("xdg-open")
        if not xdg_open:
            return JSONResponse(
                status_code=501,
                content={"error": "no_opener", "message": "xdg-open is not installed"},
            )
        subprocess.Popen(
            [xdg_open, str(resolved)],
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return JSONResponse(status_code=200, content={"ok": True})

    @app.post("/api/pick-folder")
    async def post_pick_folder(request: Request) -> JSONResponse:
        zenity = shutil.which("zenity")
        if not zenity:
            return JSONResponse(status_code=501, content={"error": "no_picker"})

        start_val: str | None = None
        try:
            raw = await request.body()
            if raw.strip():
                body = json.loads(raw)
                if isinstance(body, dict) and isinstance(body.get("start"), str):
                    start_val = body["start"].strip() or None
        except Exception:
            return _err(400, "bad_request", "Invalid JSON body")

        cmd = [zenity, "--file-selection", "--directory", "--title=Export to"]
        if start_val:
            start_path = Path(start_val).expanduser()
            if start_path.exists():
                cmd.append(f"--filename={str(start_path).rstrip('/')}/")
            elif start_path.parent.exists():
                cmd.append(f"--filename={str(start_path.parent).rstrip('/')}/")

        def run_zenity() -> str | None:
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
            except subprocess.TimeoutExpired:
                return None
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip()
            return None

        chosen = await run_in_threadpool(run_zenity)
        return JSONResponse(status_code=200, content={"path": chosen})

    @app.get("/api/search")
    async def search_notes(q: str = "", slug: str | None = None, limit: int = 30) -> dict:
        hits = await run_in_threadpool(service.search, query=q, slug=slug, limit=limit)
        return {"hits": [h.to_dict() for h in hits]}

    @app.get("/files/{slug}/{file_path:path}")
    async def get_file(slug: str, file_path: str) -> Response:
        try:
            safe_join(service.out_dir, slug)
            target = await run_in_threadpool(service.resolve_file, slug, file_path)
        except FileNotFoundError as exc:
            return _err(404, "not_found", str(exc))
        except ValueError as exc:
            return _err(400, "bad_request", str(exc))

        if not target.is_file():
            return _err(404, "not_found", f"File not found: {file_path!r}")

        headers = {
            "X-Content-Type-Options": "nosniff",
        }
        ext = target.suffix.lower()
        if ext == ".html":
            csp = (
                "default-src 'self' data: blob:; "
                "script-src 'none'; style-src 'self' 'unsafe-inline'; "
                "frame-ancestors 'self'"
            )
            headers["Content-Security-Policy"] = csp
            media_type = "text/html; charset=utf-8"
            raw_text = await run_in_threadpool(target.read_text, encoding="utf-8", errors="replace")
            clean_html = re.sub(
                r"<script\b[^<]*(?:(?!<\/script>)<[^<]*)*<\/script\s*>",
                "",
                raw_text,
                flags=re.IGNORECASE,
            )
            return Response(content=clean_html, headers=headers, media_type=media_type)
        elif ext == ".md":
            media_type = "text/markdown; charset=utf-8"
        elif ext == ".txt":
            media_type = "text/plain; charset=utf-8"
        elif ext == ".pdf":
            media_type = "application/pdf"
        elif ext in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico"):
            media_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        else:
            media_type = "application/octet-stream"
            headers["Content-Disposition"] = f'attachment; filename="{target.name}"'

        return FileResponse(target, headers=headers, media_type=media_type)

    # --- Static files & SPA routing ---

    @app.get("/user.css")
    async def get_user_css() -> Response:
        xdg_cfg = os.environ.get("XDG_CONFIG_HOME")
        cfg_base = Path(xdg_cfg) if xdg_cfg else (Path.home() / ".config")
        user_css = cfg_base / "onegrab" / "user.css"
        content = ""
        if user_css.is_file():
            try:
                content = await run_in_threadpool(user_css.read_text, encoding="utf-8")
            except OSError:
                content = ""
        return Response(content=content, media_type="text/css; charset=utf-8")

    @app.get("/static/{asset_path:path}")
    async def get_static_asset(asset_path: str) -> Response:
        try:
            target = safe_join(STATIC_DIR, asset_path)
        except ValueError:
            return _err(404, "not_found", "Asset not found")

        if not target.is_file():
            return _err(404, "not_found", "Asset not found")

        media_type = mimetypes.guess_type(str(target))[0]
        return FileResponse(target, media_type=media_type)

    @app.get("/{full_path:path}")
    async def get_root_or_spa(full_path: str) -> Response:
        clean = full_path.lstrip("/")

        # Check if direct file inside static directory exists (e.g. app.css, js/main.js)
        if clean:
            try:
                candidate = safe_join(STATIC_DIR, clean)
                if candidate.is_file():
                    media_type = mimetypes.guess_type(str(candidate))[0]
                    return FileResponse(candidate, media_type=media_type)
            except ValueError:
                pass

        # Disallow system paths or traversals
        if clean.startswith(
            ("etc", "usr", "bin", "var", "proc", "sys", "dev", "tmp", "root", "home")
        ):
            return _err(404, "not_found", "File not found")

        # If has file extension, it was a file request that didn't exist
        if "." in Path(clean).name:
            return _err(404, "not_found", "File not found")

        # Otherwise serve index.html for SPA hash routes / root
        index_file = STATIC_DIR / "index.html"
        if not index_file.is_file():
            return _err(404, "not_found", "index.html not found")
        return FileResponse(index_file, media_type="text/html; charset=utf-8")

    return app
