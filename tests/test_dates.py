"""Tests for page date parsing, exam dates, and exam window."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pytest

from onegrab.dates import exam_window, load_exams, save_exams
from onegrab.library import parse_page_dates_from_html


def test_parse_page_dates_from_html() -> None:
    created_ts = 1793825453
    updated_ts = 1794000000
    html_str = (
        "<!DOCTYPE html><html><head>"
        '<meta charset="UTF-8">'
        f'<meta name="X-Created-Time" content="{created_ts}"/>'
        f'<meta content="{updated_ts}" name="X-Updated-Time">'
        "</head><body><p>Hello</p></body></html>"
    )
    created, updated = parse_page_dates_from_html(html_str)
    assert created == datetime.fromtimestamp(created_ts).date().isoformat()
    assert updated == datetime.fromtimestamp(updated_ts).date().isoformat()

    assert parse_page_dates_from_html("<html><head></head></html>") == (None, None)
    bad_html = '<head><meta name="X-Created-Time" content="not-a-ts"/></head>'
    assert parse_page_dates_from_html(bad_html) == (None, None)


def test_save_and_load_exams(tmp_path: Path) -> None:
    nb_dir = tmp_path / "nb"
    assert load_exams(nb_dir) == []

    long_label = "  " + ("A" * 70) + "  "
    saved = save_exams(
        nb_dir,
        [
            {"date": "2026-11-20", "label": "Exam 2"},
            {"date": "2026-10-15", "label": long_label},
        ],
    )
    assert saved == [
        {"date": "2026-10-15", "label": "A" * 60},
        {"date": "2026-11-20", "label": "Exam 2"},
    ]
    assert load_exams(nb_dir) == saved

    with pytest.raises(ValueError):
        save_exams(nb_dir, [{"date": "2026-99-01", "label": "Bad"}])

    with pytest.raises(ValueError):
        save_exams(nb_dir, [{"date": "20261015", "label": "No dashes"}])

    with pytest.raises(ValueError):
        save_exams(
            nb_dir,
            [
                {"date": "2026-10-15", "label": "First"},
                {"date": "2026-10-15", "label": "Dup"},
            ],
        )


def test_exam_window_edge_cases() -> None:
    today = date(2026, 10, 15)

    assert exam_window([], today) == (None, None)

    all_past = [{"date": "2026-09-01", "label": "E1"}, {"date": "2026-10-01", "label": "E2"}]
    assert exam_window(all_past, today) == (date(2026, 10, 1), None)

    all_future = [{"date": "2026-11-01", "label": "E3"}, {"date": "2026-12-01", "label": "E4"}]
    assert exam_window(all_future, today) == (None, date(2026, 11, 1))

    with_today = [
        {"date": "2026-09-01", "label": "E1"},
        {"date": "2026-10-15", "label": "Today"},
        {"date": "2026-11-20", "label": "Next"},
    ]
    assert exam_window(with_today, today) == (date(2026, 10, 15), date(2026, 11, 20))
