"""Per-notebook exam dates and exam window calculation."""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import date
from pathlib import Path

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MAX_LABEL_LEN = 60


def _parse_iso_date(value: object) -> date:
    if not isinstance(value, str) or not _ISO_DATE_RE.match(value):
        raise ValueError(f"Invalid ISO date (expected YYYY-MM-DD): {value!r}")
    return date.fromisoformat(value)


def load_exams(nb_dir: Path) -> list[dict]:
    """Load and return sorted exam entries from nb_dir / dates.json."""
    dates_file = Path(nb_dir) / "dates.json"
    if not dates_file.is_file():
        return []
    try:
        data = json.loads(dates_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []

    raw_exams = data.get("exams") if isinstance(data, dict) else None
    if not isinstance(raw_exams, list):
        return []

    by_date: dict[str, str] = {}
    for item in raw_exams:
        if not isinstance(item, dict):
            continue
        try:
            parsed = _parse_iso_date(item.get("date"))
        except ValueError:
            continue
        label = str(item.get("label") or "").strip()[:_MAX_LABEL_LEN]
        by_date[parsed.isoformat()] = label

    return [{"date": d, "label": by_date[d]} for d in sorted(by_date)]


def save_exams(nb_dir: Path, exams: list[dict]) -> list[dict]:
    """Validate, sort, and atomically save exam entries to nb_dir / dates.json."""
    nb_path = Path(nb_dir)
    if not isinstance(exams, list):
        raise ValueError("exams must be a list")

    seen: set[str] = set()
    normalized: list[dict] = []
    for item in exams:
        if not isinstance(item, dict):
            raise ValueError("Each exam entry must be an object")
        parsed = _parse_iso_date(item.get("date"))
        iso = parsed.isoformat()
        if iso in seen:
            raise ValueError(f"Duplicate exam date: {iso}")
        seen.add(iso)
        label = str(item.get("label") or "").strip()[:_MAX_LABEL_LEN]
        normalized.append({"date": iso, "label": label})

    normalized.sort(key=lambda e: e["date"])

    nb_path.mkdir(parents=True, exist_ok=True)
    dates_file = nb_path / "dates.json"
    fd, tmp_name = tempfile.mkstemp(prefix="dates.json.tmp.", dir=str(nb_path))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"exams": normalized}, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp_path, dates_file)
    finally:
        if tmp_path.exists():
            tmp_path.unlink()

    return normalized


def exam_window(exams: list[dict], today: date) -> tuple[date | None, date | None]:
    """Return (latest exam <= today, earliest exam > today)."""
    parsed_dates: list[date] = []
    for item in exams:
        if not isinstance(item, dict):
            continue
        try:
            parsed_dates.append(_parse_iso_date(item.get("date")))
        except ValueError:
            continue

    past_or_today = [d for d in parsed_dates if d <= today]
    future = [d for d in parsed_dates if d > today]

    last_exam = max(past_or_today) if past_or_today else None
    next_exam = min(future) if future else None
    return last_exam, next_exam
