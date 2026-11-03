"""Command-line interface for onegrab."""

from __future__ import annotations

import argparse
import json
import signal
import sys
import threading
from collections.abc import Sequence
from pathlib import Path

from onegrab.auth import login
from onegrab.convert import run_doctor
from onegrab.models import Event
from onegrab.service import OneGrab


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for onegrab CLI."""
    if argv is None:
        argv = sys.argv[1:]

    parser = argparse.ArgumentParser(
        prog="onegrab",
        description="Scrape and archive OneNote notebooks from SharePoint/OneDrive.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # 1. login
    login_parser = subparsers.add_parser("login", help="Interactive sign-in via browser.")
    login_parser.add_argument("url", help="SharePoint or OneDrive site URL.")

    # 2. discover
    discover_parser = subparsers.add_parser("discover", help="Discover notebooks at site.")
    discover_parser.add_argument("url", help="SharePoint or OneDrive site URL.")
    discover_parser.add_argument(
        "--recycle-bin", action="store_true", help="Include OneNote recycle bin."
    )
    discover_parser.add_argument(
        "--json", dest="as_json", action="store_true", help="Output as JSON."
    )

    # 3. sync
    sync_parser = subparsers.add_parser("sync", help="Incrementally synchronize notebooks.")
    sync_parser.add_argument("url", help="SharePoint or OneDrive site URL.")
    sync_parser.add_argument(
        "--notebook",
        dest="notebooks",
        action="append",
        default=None,
        help="Notebook name to sync (repeatable).",
    )
    sync_parser.add_argument("--out", default=None, help="Output directory.")
    sync_parser.add_argument(
        "--no-convert", action="store_true", help="Skip HTML/Markdown conversion."
    )
    sync_parser.add_argument(
        "--force-convert", action="store_true", help="Force re-conversion of all sections."
    )
    sync_parser.add_argument(
        "--recycle-bin", action="store_true", help="Include OneNote recycle bin."
    )
    sync_parser.add_argument(
        "--check", action="store_true", help="Plan only, do not download."
    )

    # 4. list
    list_parser = subparsers.add_parser("list", help="List local notebooks.")
    list_parser.add_argument("--out", default=None, help="Output directory.")
    list_parser.add_argument(
        "--json", dest="as_json", action="store_true", help="Output as JSON."
    )

    # 5. search
    search_parser = subparsers.add_parser("search", help="Search archived notes.")
    search_parser.add_argument("query", help="Search terms.")
    search_parser.add_argument("--out", default=None, help="Output directory.")
    search_parser.add_argument("--notebook", dest="slug", default=None, help="Limit to slug.")
    search_parser.add_argument(
        "--json", dest="as_json", action="store_true", help="Output as JSON."
    )

    # 6. doctor
    subparsers.add_parser("doctor", help="Check system dependencies and tools.")

    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code)

    if args.command == "login":
        ok = login(args.url, on_status=print)
        if ok:
            print("Logged in.")
            return 0
        print("Login timed out.")
        return 1

    if args.command == "doctor":
        doc = run_doctor()
        print(f"one2html: {doc['one2html'] or 'not found'}")
        print(f"Playwright browser: {'installed' if doc['playwright_browser'] else 'missing'}")
        print(f"Profile directory: {doc['profile_dir']}")
        return 0

    if args.command == "discover":
        og = OneGrab()
        discovered = og.discover(args.url, include_recycle_bin=args.recycle_bin)
        if args.as_json:
            print(json.dumps([nb.to_dict() for nb in discovered], indent=2))
        else:
            if not discovered:
                print("No notebooks found.")
            for nb in discovered:
                print(f"{nb.name}: {nb.sections} sections ({nb.size} bytes) in {nb.folder}")
        return 0

    if args.command == "list":
        out_dir = Path(args.out) if args.out else None
        og = OneGrab(out_dir=out_dir)
        nbs = og.library()
        if args.as_json:
            print(json.dumps([nb.to_dict() for nb in nbs], indent=2))
        else:
            if not nbs:
                print("No notebooks found.")
            else:
                for nb in nbs:
                    print(
                        f"{nb.slug} ({nb.name}): {nb.sections} sections, {nb.pages} pages, "
                        f"{nb.size} bytes, last synced: {nb.last_sync or 'never'}"
                    )
        return 0

    if args.command == "search":
        out_dir = Path(args.out) if args.out else None
        og = OneGrab(out_dir=out_dir)
        hits = og.search(args.query, slug=args.slug)
        if args.as_json:
            print(json.dumps([h.to_dict() for h in hits], indent=2))
        else:
            if not hits:
                print("No results found.")
            else:
                for h in hits:
                    print(f"[{h.notebook}] {h.section} > {h.title}")
                    print(f"  {h.snippet}")
                    print(f"  {h.md_path}")
        return 0

    if args.command == "sync":
        out_dir = Path(args.out) if args.out else None
        og = OneGrab(out_dir=out_dir)
        cancel_event = threading.Event()

        def sigint_handler(signum: int, frame: object) -> None:
            cancel_event.set()

        prev_handler = signal.signal(signal.SIGINT, sigint_handler)
        try:

            def on_event(ev: Event) -> None:
                if ev.kind == "download":
                    print(f"[{ev.done}/{ev.total}] {ev.section}")
                elif ev.kind == "convert":
                    print(f"[convert {ev.done}/{ev.total}] {ev.section}")
                elif ev.kind == "plan":
                    print(f"Plan for {ev.notebook}: {ev.message}")
                elif ev.kind == "warning":
                    print(f"Warning: {ev.message}")
                elif ev.kind == "error":
                    print(f"Error: {ev.message}")

            results = og.sync(
                args.url,
                names=args.notebooks,
                include_recycle_bin=args.recycle_bin,
                convert=not args.no_convert and not args.check,
                force_convert=args.force_convert,
                progress=on_event,
                cancel=cancel_event,
            )

            for res in results:
                print(
                    f"{res.slug}: downloaded {res.downloaded}, unchanged {res.unchanged}, "
                    f"vanished {res.vanished}, converted {res.converted}"
                )
                for err in res.errors:
                    print(f"  Error: {err}")

            if cancel_event.is_set():
                return 130
            if any(r.login_expired or r.errors for r in results):
                return 1
            return 0
        finally:
            signal.signal(signal.SIGINT, prev_handler)

    return 0
