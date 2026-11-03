"""In-memory and filesystem fake transport for tests and demo mode."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import unquote

from onegrab.transport import AuthExpired, TransportError


class FakeTransport:
    """Fake Transport serving a local filesystem tree as SharePoint REST API."""

    def __init__(
        self,
        root: Path,
        site_url: str,
        base: str = "/sites/Demo/Shared Documents",
    ) -> None:
        self.root = Path(root).resolve()
        self.site_url = site_url.rstrip("/")
        self.base = base.rstrip("/")
        self.calls: int = 0
        self.downloads: int = 0
        self.refresh_ok: bool = True
        self._auth_expired: bool = False
        self._fail_next: list[tuple[str, Exception]] = []

    @classmethod
    def from_directory(
        cls,
        root: Path,
        site_url: str,
        base: str = "/sites/Demo/Shared Documents",
    ) -> FakeTransport:
        return cls(root=root, site_url=site_url, base=base)

    def expire_auth(self) -> None:
        """Force all future requests to raise AuthExpired until refreshed."""
        self._auth_expired = True

    def fail_next(self, url_substring: str, error: Exception) -> None:
        """Schedule an error to be raised on the next request containing url_substring."""
        self._fail_next.append((url_substring, error))

    def touch(self, path: str | Path, content: bytes | str | None = None) -> Path:
        """Touch or write a file in the fake tree."""
        target = self.root / path if not Path(path).is_absolute() else Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        if content is not None:
            if isinstance(content, str):
                target.write_text(content, encoding="utf-8")
            else:
                target.write_bytes(content)
        else:
            if not target.exists():
                target.write_bytes(b"")
            else:
                target.touch()
        # Set mtime explicitly
        now = datetime.now(UTC).timestamp()
        os.utime(target, (now + 10, now + 10))
        return target

    def remove(self, path: str | Path) -> None:
        """Remove a file from the fake tree."""
        target = self.root / path if not Path(path).is_absolute() else Path(path)
        if target.is_file():
            target.unlink()

    def refresh_login(self, site_url: str) -> bool:
        """Attempt to refresh login."""
        self.calls += 1
        if self.refresh_ok:
            self._auth_expired = False
            return True
        return False

    def _check_fail(self, url: str) -> None:
        self.calls += 1
        if self._auth_expired:
            raise AuthExpired("Authentication expired")

        unquoted_url = unquote(url)
        for i, (substr, err) in enumerate(self._fail_next):
            if substr in url or substr in unquoted_url:
                self._fail_next.pop(i)
                raise err

    def _resolve_server_rel(self, server_rel: str) -> Path:
        clean = unquote(server_rel).replace("''", "'").rstrip("/")
        clean_base = unquote(self.base).rstrip("/")

        if clean == clean_base:
            return self.root

        if clean.startswith(clean_base + "/"):
            sub = clean[len(clean_base) + 1 :]
            return self.root / sub

        # Fallback
        return self.root / clean.lstrip("/")

    def get_json(self, url: str) -> dict:
        self._check_fail(url)

        # 1. Document libraries
        if "/_api/web/lists" in url:
            return {
                "value": [
                    {
                        "Title": "Documents",
                        "RootFolder": {
                            "ServerRelativeUrl": self.base,
                        },
                    }
                ]
            }

        # 2. Folder files
        if "/Files" in url and "GetFolderByServerRelativeUrl('" in url:
            start = url.index("GetFolderByServerRelativeUrl('") + len(
                "GetFolderByServerRelativeUrl('"
            )
            end = url.index("')", start)
            raw_folder = url[start:end]
            local_dir = self._resolve_server_rel(raw_folder)

            if not local_dir.is_dir():
                return {"value": []}

            files: list[dict] = []
            for item in sorted(local_dir.iterdir()):
                if item.is_file():
                    mtime = datetime.fromtimestamp(item.stat().st_mtime, tz=UTC).strftime(
                        "%Y-%m-%dT%H:%M:%SZ"
                    )
                    rel_to_root = item.relative_to(self.root)
                    server_rel = f"{self.base}/{rel_to_root}"
                    files.append(
                        {
                            "Name": item.name,
                            "ServerRelativeUrl": server_rel,
                            "Length": item.stat().st_size,
                            "TimeLastModified": mtime,
                        }
                    )
            return {"value": files}

        # 3. Folder subfolders
        if "/Folders" in url and "GetFolderByServerRelativeUrl('" in url:
            start = url.index("GetFolderByServerRelativeUrl('") + len(
                "GetFolderByServerRelativeUrl('"
            )
            end = url.index("')", start)
            raw_folder = url[start:end]
            local_dir = self._resolve_server_rel(raw_folder)

            if not local_dir.is_dir():
                return {"value": []}

            folders: list[dict] = []
            for item in sorted(local_dir.iterdir()):
                if item.is_dir():
                    rel_to_root = item.relative_to(self.root)
                    server_rel = f"{self.base}/{rel_to_root}"
                    folders.append(
                        {
                            "Name": item.name,
                            "ServerRelativeUrl": server_rel,
                        }
                    )
            return {"value": folders}

        raise TransportError(f"FakeTransport: unknown JSON endpoint: {url}")

    def get_bytes(self, url: str) -> bytes:
        self._check_fail(url)

        if "GetFileByServerRelativeUrl('" in url and "')/$value" in url:
            start = url.index("GetFileByServerRelativeUrl('") + len(
                "GetFileByServerRelativeUrl('"
            )
            end = url.index("')/$value", start)
            raw_file = url[start:end]
            local_file = self._resolve_server_rel(raw_file)

            if not local_file.is_file():
                raise TransportError(f"File not found: {raw_file}")

            self.downloads += 1
            return local_file.read_bytes()

        raise TransportError(f"FakeTransport: unknown binary endpoint: {url}")
