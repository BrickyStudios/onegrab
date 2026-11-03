"""Tests for sync planning logic."""

from __future__ import annotations

from onegrab.models import RemoteFile
from onegrab.sync import plan


def test_plan_new_file() -> None:
    remote = [
        RemoteFile(path="/sites/X/a.one", rel="a.one", size=100, modified="2026-01-01T00:00:00Z")
    ]
    local: dict[str, dict] = {}
    p = plan(remote, local)
    assert len(p.new) == 1
    assert p.new[0].rel == "a.one"
    assert len(p.changed) == 0
    assert len(p.unchanged) == 0
    assert len(p.vanished) == 0
    assert len(p.to_download) == 1


def test_plan_changed_by_size() -> None:
    remote = [
        RemoteFile(path="/sites/X/a.one", rel="a.one", size=200, modified="2026-01-01T00:00:00Z")
    ]
    local = {"a.one": {"rel": "a.one", "size": 100, "modified": "2026-01-01T00:00:00Z"}}
    p = plan(remote, local)
    assert len(p.new) == 0
    assert len(p.changed) == 1
    assert p.changed[0].rel == "a.one"
    assert len(p.unchanged) == 0
    assert len(p.vanished) == 0
    assert len(p.to_download) == 1


def test_plan_changed_by_modified() -> None:
    remote = [
        RemoteFile(path="/sites/X/a.one", rel="a.one", size=100, modified="2026-02-01T00:00:00Z")
    ]
    local = {"a.one": {"rel": "a.one", "size": 100, "modified": "2026-01-01T00:00:00Z"}}
    p = plan(remote, local)
    assert len(p.new) == 0
    assert len(p.changed) == 1
    assert len(p.unchanged) == 0
    assert len(p.vanished) == 0


def test_plan_unchanged() -> None:
    remote = [
        RemoteFile(path="/sites/X/a.one", rel="a.one", size=100, modified="2026-01-01T00:00:00Z")
    ]
    local = {"a.one": {"rel": "a.one", "size": 100, "modified": "2026-01-01T00:00:00Z"}}
    p = plan(remote, local)
    assert len(p.new) == 0
    assert len(p.changed) == 0
    assert len(p.unchanged) == 1
    assert len(p.vanished) == 0
    assert len(p.to_download) == 0


def test_plan_unchanged_when_local_modified_empty() -> None:
    remote = [
        RemoteFile(path="/sites/X/a.one", rel="a.one", size=100, modified="2026-01-01T00:00:00Z")
    ]
    local = {"a.one": {"rel": "a.one", "size": 100, "modified": ""}}
    p = plan(remote, local)
    assert len(p.new) == 0
    assert len(p.changed) == 0
    assert len(p.unchanged) == 1
    assert len(p.vanished) == 0


def test_plan_vanished() -> None:
    remote = [
        RemoteFile(path="/sites/X/a.one", rel="a.one", size=100, modified="2026-01-01T00:00:00Z")
    ]
    local = {
        "a.one": {"rel": "a.one", "size": 100, "modified": "2026-01-01T00:00:00Z"},
        "old.one": {"rel": "old.one", "size": 50, "modified": "2025-01-01T00:00:00Z"},
    }
    p = plan(remote, local)
    assert len(p.new) == 0
    assert len(p.changed) == 0
    assert len(p.unchanged) == 1
    assert p.vanished == ["old.one"]
