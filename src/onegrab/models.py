"""Data models for onegrab."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class RemoteFile:
    """A remote file on SharePoint/OneDrive."""

    path: str
    rel: str
    size: int
    modified: str
    kind: str = "section"

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "rel": self.rel,
            "size": self.size,
            "modified": self.modified,
            "kind": self.kind,
        }


@dataclass
class DiscoveredNotebook:
    """A notebook discovered at a SharePoint/OneDrive site."""

    name: str
    site_url: str
    folder: str
    sections: int
    size: int
    files: list[RemoteFile] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "site_url": self.site_url,
            "folder": self.folder,
            "sections": self.sections,
            "size": self.size,
        }


@dataclass
class SyncPlan:
    """Plan comparing remote files to local files."""

    new: list[RemoteFile] = field(default_factory=list)
    changed: list[RemoteFile] = field(default_factory=list)
    unchanged: list[RemoteFile] = field(default_factory=list)
    vanished: list[str] = field(default_factory=list)

    @property
    def to_download(self) -> list[RemoteFile]:
        return self.new + self.changed

    def to_dict(self) -> dict:
        return {
            "new": [f.to_dict() for f in self.new],
            "changed": [f.to_dict() for f in self.changed],
            "unchanged": [f.to_dict() for f in self.unchanged],
            "vanished": list(self.vanished),
        }


@dataclass
class Event:
    """Progress event emitted during pipeline steps."""

    kind: str
    notebook: str = ""
    section: str = ""
    done: int = 0
    total: int = 0
    message: str = ""

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "notebook": self.notebook,
            "section": self.section,
            "done": self.done,
            "total": self.total,
            "message": self.message,
        }


@dataclass
class SyncResult:
    """Result of a sync operation on a notebook."""

    notebook: str
    slug: str
    downloaded: int = 0
    unchanged: int = 0
    vanished: int = 0
    converted: int = 0
    to_download: int = 0
    new: int = 0
    changed: int = 0
    failed_sections: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    login_expired: bool = False
    cancelled: bool = False

    def to_dict(self) -> dict:
        return {
            "notebook": self.notebook,
            "slug": self.slug,
            "downloaded": self.downloaded,
            "unchanged": self.unchanged,
            "vanished": self.vanished,
            "converted": self.converted,
            "failed_sections": list(self.failed_sections),
            "errors": list(self.errors),
            "login_expired": self.login_expired,
            "cancelled": self.cancelled,
        }


@dataclass
class NotebookInfo:
    """Summary of a local synced notebook."""

    name: str
    slug: str
    site_url: str
    folder: str
    last_sync: str | None
    sections: int
    pages: int
    size: int
    url: str = ""

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "slug": self.slug,
            "site_url": self.site_url,
            "folder": self.folder,
            "last_sync": self.last_sync,
            "sections": self.sections,
            "pages": self.pages,
            "size": self.size,
            "url": self.url,
        }


@dataclass
class SearchHit:
    """A search result match."""

    notebook: str
    slug: str
    section: str
    title: str
    snippet: str
    md_path: str
    html_path: str

    def to_dict(self) -> dict:
        return {
            "notebook": self.notebook,
            "slug": self.slug,
            "section": self.section,
            "title": self.title,
            "snippet": self.snippet,
            "md_path": self.md_path,
            "html_path": self.html_path,
        }
