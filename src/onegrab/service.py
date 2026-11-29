"""Service facade for onegrab operations."""

from __future__ import annotations

import contextlib
import json
import os
from collections.abc import Callable
from pathlib import Path
from threading import Event as ThreadingEvent

from onegrab.auth import Session
from onegrab.convert import convert_notebook
from onegrab.library import build, list_notebooks, search
from onegrab.models import DiscoveredNotebook, Event, NotebookInfo, SearchHit, SyncResult
from onegrab.sharepoint import discover
from onegrab.sync import safe_join, sync_notebook


def default_out_dir() -> Path:
    """Return the default library directory."""
    if env_out := os.environ.get("ONEGRAB_OUT"):
        return Path(env_out)
    if xdg := os.environ.get("XDG_DATA_HOME"):
        return Path(xdg) / "onegrab" / "notebooks"
    return Path.home() / ".local" / "share" / "onegrab" / "notebooks"


class OneGrab:
    """High-level facade for discovery, sync, conversion, and querying."""

    def __init__(
        self,
        out_dir: Path | str | None = None,
        profile_dir: Path | None = None,
        transport_factory: Callable[[], contextlib.AbstractContextManager] | None = None,
    ) -> None:
        self.out_dir = Path(out_dir) if out_dir is not None else default_out_dir()

        self.profile_dir = profile_dir

        if transport_factory is not None:
            self.transport_factory = transport_factory
        else:

            @contextlib.contextmanager
            def default_transport():
                with Session(profile_dir=self.profile_dir, headless=True) as session:
                    yield session.transport()

            self.transport_factory = default_transport

    def discover(self, url: str, include_recycle_bin: bool = False) -> list[DiscoveredNotebook]:
        """Discover notebooks available at URL."""
        with self.transport_factory() as transport:
            return discover(transport, url, include_recycle_bin=include_recycle_bin)

    def sync(
        self,
        url: str,
        names: list[str] | None = None,
        *,
        include_recycle_bin: bool = False,
        only_check: bool = False,
        convert: bool = True,
        force_convert: bool = False,
        progress: Callable[[Event], None] | None = None,
        cancel: ThreadingEvent | None = None,
    ) -> list[SyncResult]:
        """Sync notebooks from URL, optionally converting and building index."""
        with self.transport_factory() as transport:
            discovered = discover(transport, url, include_recycle_bin=include_recycle_bin)
            if names is not None:
                name_set = set(names)
                discovered = [nb for nb in discovered if nb.name in name_set]

            results: list[SyncResult] = []
            for nb in discovered:
                res = sync_notebook(
                    transport,
                    nb,
                    self.out_dir,
                    include_recycle_bin=include_recycle_bin,
                    only_check=only_check,
                    progress=progress,
                    cancel=cancel,
                )
                if convert and not only_check and not res.cancelled and not res.login_expired:
                    try:
                        converted_cnt, failed_rels = convert_notebook(
                            self.out_dir,
                            res.slug,
                            force=force_convert,
                            progress=progress,
                            cancel=cancel,
                        )
                        res.converted = converted_cnt
                        res.failed_sections = failed_rels
                        build(self.out_dir, res.slug, progress=progress)
                    except RuntimeError as exc:
                        res.errors.append(str(exc))

                results.append(res)

            return results

    def library(self) -> list[NotebookInfo]:
        """List all downloaded notebooks."""
        return list_notebooks(self.out_dir)

    def search(
        self, query: str, slug: str | None = None, limit: int = 30
    ) -> list[SearchHit]:
        """Search across notebooks in the library."""
        return search(self.out_dir, query, slug=slug, limit=limit)

    def manifest(self, slug: str) -> dict:
        """Read manifest.json for slug."""
        manifest_path = self.out_dir / slug / "manifest.json"
        if not manifest_path.is_file():
            raise FileNotFoundError(f"Manifest not found for slug {slug!r}")
        return json.loads(manifest_path.read_text(encoding="utf-8"))

    def resolve_file(self, slug: str, rel_path: str) -> Path:
        """Resolve a file inside out_dir / slug."""
        nb_dir = self.out_dir / slug
        resolved = safe_join(nb_dir, rel_path)
        if not resolved.exists():
            raise FileNotFoundError(f"File not found: {rel_path!r} in {slug!r}")
        return resolved
