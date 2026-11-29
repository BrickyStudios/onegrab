"""Tests for TOC section ordering, color extraction, and caching."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from onegrab.library import build
from onegrab.models import Event
from onegrab.toc import CONTENT_LIBRARY_NAMES, order_sections


def _sec(rel: str) -> dict:
    p = Path(rel)
    group = "" if str(p.parent) == "." else str(p.parent)
    return {"rel": rel, "name": p.stem, "group": group}


def test_order_sections_inserts_in_toc_order_and_appends_unknown() -> None:
    sections = [
        _sec("G/1 Lagebeziehungen.one"),
        _sec("G/2 Abstand Punkt Ebene.one"),
        _sec("G/3 Abstand Punkt Gerade.one"),
        _sec("G/Klausurvorbereitung.one"),
        _sec("G/Extra Unlisted B.one"),
        _sec("G/Extra Unlisted A.one"),
    ]
    toc_order = [
        "G/1 Lagebeziehungen.one",
        "G/2 Abstand Punkt Ebene.one",
        "G/Klausurvorbereitung.one",
        "G/3 Abstand Punkt Gerade.one",
    ]
    ordered = order_sections(sections, toc_order)
    assert [s["rel"] for s in ordered] == [
        "G/1 Lagebeziehungen.one",
        "G/2 Abstand Punkt Ebene.one",
        "G/Klausurvorbereitung.one",
        "G/3 Abstand Punkt Gerade.one",
        "G/Extra Unlisted A.one",
        "G/Extra Unlisted B.one",
    ]


def test_order_sections_root_group_rule_with_class_notebook() -> None:
    sections = [
        _sec("Alex Student/Mathe.one"),
        _sec("Alex Student/Physik.one"),
        _sec("_Platz zur Zusammenarbeit/Team.one"),
        _sec("_Inhaltsbibliothek/VII/1 Intro.one"),
        _sec("Allgemein.one"),
    ]
    toc_order = [
        "Alex Student/Physik.one",
        "Alex Student/Mathe.one",
        "_Platz zur Zusammenarbeit/Team.one",
        "_Inhaltsbibliothek/VII/1 Intro.one",
        "Allgemein.one",
    ]
    ordered = order_sections(sections, toc_order)
    assert [s["rel"] for s in ordered] == [
        "_Inhaltsbibliothek/VII/1 Intro.one",
        "_Platz zur Zusammenarbeit/Team.one",
        "Allgemein.one",
        "Alex Student/Physik.one",
        "Alex Student/Mathe.one",
    ]


def test_order_sections_without_toc_still_applies_root_rule() -> None:
    sections = [
        _sec("Alex Student/Note.one"),
        _sec("Zebra.one"),
        _sec("_Space/Collab.one"),
        _sec("_Inhaltsbibliothek/Lesson.one"),
        _sec("Alpha.one"),
    ]
    ordered = order_sections(sections, None)
    assert [s["rel"] for s in ordered] == [
        "_Inhaltsbibliothek/Lesson.one",
        "_Space/Collab.one",
        "Alpha.one",
        "Zebra.one",
        "Alex Student/Note.one",
    ]


def test_order_sections_all_content_library_locales_rank_first() -> None:
    for name in CONTENT_LIBRARY_NAMES:
        title_case = name.title()
        sections = [
            _sec("Student/A.one"),
            _sec("_OtherUnderscore/B.one"),
            _sec(f"{title_case}/C.one"),
        ]
        ordered = order_sections(sections, None)
        assert [s["rel"] for s in ordered] == [
            f"{title_case}/C.one",
            "_OtherUnderscore/B.one",
            "Student/A.one",
        ]


def _setup_raw_notebook(tmp_path: Path, slug: str = "nb") -> Path:
    nb_dir = tmp_path / slug
    raw_dir = nb_dir / "raw"
    (raw_dir / "Alex Student").mkdir(parents=True)
    (raw_dir / "_Inhaltsbibliothek").mkdir(parents=True)
    (nb_dir / "notebook.json").write_text(
        json.dumps({"name": "Course", "slug": slug}), encoding="utf-8"
    )
    (raw_dir / "Open Notebook.onetoc2").write_bytes(b"toc1")
    (raw_dir / "_Inhaltsbibliothek" / "Notizbuch.onetoc2").write_bytes(b"toc2")
    (raw_dir / "Alex Student" / "B.one").write_bytes(b"one")
    (raw_dir / "_Inhaltsbibliothek" / "Z.one").write_bytes(b"one")
    (raw_dir / "_Inhaltsbibliothek" / "A.one").write_bytes(b"one")
    index_entries = [
        {"rel": "Open Notebook.onetoc2", "size": 4, "modified": "2026-01-01T00:00:00Z"},
        {
            "rel": "_Inhaltsbibliothek/A.one",
            "size": 3,
            "modified": "2026-01-01T00:00:00Z",
        },
        {
            "rel": "_Inhaltsbibliothek/Notizbuch.onetoc2",
            "size": 4,
            "modified": "2026-01-01T00:00:00Z",
        },
        {
            "rel": "_Inhaltsbibliothek/Z.one",
            "size": 3,
            "modified": "2026-01-01T00:00:00Z",
        },
        {"rel": "Alex Student/B.one", "size": 3, "modified": "2026-01-01T00:00:00Z"},
    ]
    (raw_dir / "index.json").write_text(json.dumps(index_entries), encoding="utf-8")
    return nb_dir


def test_library_build_uses_toc_tool_and_caches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    nb_dir = _setup_raw_notebook(tmp_path)
    calls_log = tmp_path / "calls.txt"
    payload_file = tmp_path / "toc_payload.json"
    payload_file.write_text(
        json.dumps(
            {
                "order": [
                    "Alex Student/B.one",
                    "_Inhaltsbibliothek/Z.one",
                    "_Inhaltsbibliothek/A.one",
                ],
                "colors": {
                    "_Inhaltsbibliothek/Z.one": "#8aa8e4",
                    "_Inhaltsbibliothek/A.one": None,
                    "Alex Student/B.one": "#ba7575",
                },
                "warnings": [],
            }
        ),
        encoding="utf-8",
    )

    fake_bin = tmp_path / "fake-toc"
    fake_bin.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "from pathlib import Path\n"
        f"with open({str(calls_log)!r}, 'a') as f:\n"
        "    f.write(sys.argv[1] + '\\n')\n"
        f"print(Path({str(payload_file)!r}).read_text())\n",
        encoding="utf-8",
    )
    fake_bin.chmod(0o755)
    monkeypatch.setenv("ONEGRAB_TOC_TOOL", str(fake_bin))

    manifest1 = build(tmp_path, "nb")
    assert [s["rel"] for s in manifest1["sections"]] == [
        "_Inhaltsbibliothek/Z.one",
        "_Inhaltsbibliothek/A.one",
        "Alex Student/B.one",
    ]
    assert [s["color"] for s in manifest1["sections"]] == ["#8aa8e4", None, "#ba7575"]
    assert (nb_dir / "toc_order.json").is_file()
    assert len(calls_log.read_text(encoding="utf-8").splitlines()) == 1

    # Second build with unchanged .onetoc2 fingerprint reuses cache
    manifest2 = build(tmp_path, "nb")
    assert [s["rel"] for s in manifest2["sections"]] == [s["rel"] for s in manifest1["sections"]]
    assert len(calls_log.read_text(encoding="utf-8").splitlines()) == 1

    # Changing a nested .onetoc2 entry in index.json invalidates cache
    raw_dir = nb_dir / "raw"
    idx = json.loads((raw_dir / "index.json").read_text(encoding="utf-8"))
    for entry in idx:
        if entry["rel"] == "_Inhaltsbibliothek/Notizbuch.onetoc2":
            entry["modified"] = "2026-02-01T00:00:00Z"
    (raw_dir / "index.json").write_text(json.dumps(idx), encoding="utf-8")

    payload_file.write_text(
        json.dumps(
            {
                "order": [
                    "_Inhaltsbibliothek/A.one",
                    "_Inhaltsbibliothek/Z.one",
                    "Alex Student/B.one",
                ],
                "colors": {
                    "_Inhaltsbibliothek/A.one": "#aabbcc",
                    "_Inhaltsbibliothek/Z.one": "#8aa8e4",
                    "Alex Student/B.one": "#ba7575",
                },
                "warnings": [],
            }
        ),
        encoding="utf-8",
    )

    manifest3 = build(tmp_path, "nb")
    assert len(calls_log.read_text(encoding="utf-8").splitlines()) == 2
    assert [s["rel"] for s in manifest3["sections"]] == [
        "_Inhaltsbibliothek/A.one",
        "_Inhaltsbibliothek/Z.one",
        "Alex Student/B.one",
    ]
    assert manifest3["sections"][0]["color"] == "#aabbcc"


def test_library_build_falls_back_on_toc_tool_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setup_raw_notebook(tmp_path)
    fake_bin = tmp_path / "bad-toc"
    fake_bin.write_text("#!/bin/sh\necho 'corrupt toc' >&2\nexit 2\n", encoding="utf-8")
    fake_bin.chmod(0o755)
    monkeypatch.setenv("ONEGRAB_TOC_TOOL", str(fake_bin))

    events: list[Event] = []
    manifest = build(tmp_path, "nb", progress=events.append)

    assert any(e.kind == "warning" and "onegrab-toc" in e.message for e in events)
    assert [s["rel"] for s in manifest["sections"]] == [
        "_Inhaltsbibliothek/A.one",
        "_Inhaltsbibliothek/Z.one",
        "Alex Student/B.one",
    ]
    assert all(s["color"] is None for s in manifest["sections"])


def test_sections_listed_before_groups_like_onenote() -> None:
    """OneNote shows a level's sections first, then its section groups (TOC order kept)."""
    from onegrab.toc import order_sections

    secs = [
        {"rel": "_Inhaltsbibliothek/Allgemeines.one", "group": "_Inhaltsbibliothek"},
        {"rel": "_Inhaltsbibliothek/I/1.one", "group": "_Inhaltsbibliothek/I"},
        {"rel": "_Inhaltsbibliothek/GeoGebra.one", "group": "_Inhaltsbibliothek"},
        {"rel": "_Inhaltsbibliothek/II/1.one", "group": "_Inhaltsbibliothek/II"},
        {"rel": "_Inhaltsbibliothek/I/Klausurvorbereitung.one", "group": "_Inhaltsbibliothek/I"},
        {"rel": "_Inhaltsbibliothek/I/2.one", "group": "_Inhaltsbibliothek/I"},
    ]
    toc = [s["rel"] for s in secs]
    got = [s["rel"] for s in order_sections(secs, toc)]
    assert got == [
        "_Inhaltsbibliothek/Allgemeines.one",
        "_Inhaltsbibliothek/GeoGebra.one",
        "_Inhaltsbibliothek/I/1.one",
        "_Inhaltsbibliothek/I/Klausurvorbereitung.one",
        "_Inhaltsbibliothek/I/2.one",
        "_Inhaltsbibliothek/II/1.one",
    ]
