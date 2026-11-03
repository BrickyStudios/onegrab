"""Transport protocols and Playwright implementation."""

from __future__ import annotations

from typing import Any, Protocol
from urllib.parse import urlsplit


class TransportError(Exception):
    """Network or transport failure."""


class AuthExpired(TransportError):
    """Authentication expired (HTTP 401 or 403)."""


class Transport(Protocol):
    """Protocol for fetching remote SharePoint resources."""

    def get_json(self, url: str) -> dict:
        """GET JSON with Accept: application/json;odata=nometadata."""
        ...

    def get_bytes(self, url: str) -> bytes:
        """GET bytes with Accept: application/octet-stream, timeout 300 s."""
        ...

    def refresh_login(self, site_url: str) -> bool:
        """Try to renew cookies silently; True if API answers 200 afterwards."""
        ...


class PlaywrightTransport:
    """Transport implementation wrapping a Playwright BrowserContext."""

    def __init__(self, context: Any) -> None:
        self.context = context

    def get_json(self, url: str) -> dict:
        headers = {"Accept": "application/json;odata=nometadata"}
        try:
            resp = self.context.request.get(url, headers=headers, timeout=60000)
        except Exception as exc:
            raise TransportError(f"Request failed for {url}: {exc}") from exc

        if resp.status in (401, 403):
            raise AuthExpired(f"HTTP {resp.status} on {url}")
        if resp.status != 200:
            raise TransportError(f"HTTP {resp.status} on {url}")
        try:
            return resp.json()
        except Exception as exc:
            raise TransportError(f"JSON decode failed for {url}: {exc}") from exc

    def get_bytes(self, url: str) -> bytes:
        headers = {"Accept": "application/octet-stream"}
        try:
            resp = self.context.request.get(url, headers=headers, timeout=300000)
        except Exception as exc:
            raise TransportError(f"Request failed for {url}: {exc}") from exc

        if resp.status in (401, 403):
            raise AuthExpired(f"HTTP {resp.status} on {url}")
        if resp.status != 200:
            raise TransportError(f"HTTP {resp.status} on {url}")
        try:
            return resp.body()
        except Exception as exc:
            raise TransportError(f"Failed to read body from {url}: {exc}") from exc

    def refresh_login(self, site_url: str) -> bool:
        parts = urlsplit(site_url)
        tenant = f"{parts.scheme}://{parts.netloc}"
        probe = f"{tenant}/_api/web/currentuser"
        headers = {"Accept": "application/json;odata=nometadata"}

        def ok() -> bool:
            try:
                resp = self.context.request.get(probe, headers=headers, timeout=60000)
                return resp.status == 200
            except Exception:
                return False

        if ok():
            return True

        page = None
        try:
            page = self.context.new_page()
            page.goto(site_url, timeout=90000)
            page.wait_for_load_state("networkidle", timeout=60000)
        except Exception:
            pass
        finally:
            if page is not None:
                try:
                    page.close()
                except Exception:
                    pass

        return ok()
