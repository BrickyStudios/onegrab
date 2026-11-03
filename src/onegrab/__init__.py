"""onegrab - scrape complete OneNote notebooks."""

from __future__ import annotations

from onegrab.models import (
    DiscoveredNotebook,
    Event,
    NotebookInfo,
    RemoteFile,
    SearchHit,
    SyncPlan,
    SyncResult,
)
from onegrab.service import OneGrab

__version__ = "0.1.0"
__all__ = [
    "DiscoveredNotebook",
    "Event",
    "NotebookInfo",
    "OneGrab",
    "RemoteFile",
    "SearchHit",
    "SyncPlan",
    "SyncResult",
    "__version__",
]
