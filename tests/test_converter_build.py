from __future__ import annotations

from pathlib import Path

import pytest

from onegrab import convert
from onegrab.converter_build import (
    STROKE_FILE,
    STROKE_PATCH,
    apply_stroke_patch,
    built_converter,
)


def _fake_parser(tmp_path: Path, text: str) -> Path:
    target = tmp_path / STROKE_FILE
    target.parent.mkdir(parents=True)
    target.write_text(text, encoding="utf-8")
    return tmp_path


def test_stroke_patch_relaxes_both_checks(tmp_path):
    src = (
        "fn x() {\n    let a = "
        + STROKE_PATCH[0][0]
        + "\n    let b = "
        + STROKE_PATCH[1][0]
        + "\n}\n"
    )
    parser = _fake_parser(tmp_path, src)
    apply_stroke_patch(parser)
    out = (parser / STROKE_FILE).read_text(encoding="utf-8")
    assert "ok_or_else" not in out
    assert out.count("unwrap_or(1.0)") == 2


def test_stroke_patch_refuses_unexpected_source(tmp_path):
    parser = _fake_parser(tmp_path, "fn totally_different() {}\n")
    with pytest.raises(RuntimeError, match="does not match"):
        apply_stroke_patch(parser)


def test_find_one2html_order(tmp_path, monkeypatch):
    fake_env = tmp_path / "env-one2html"
    fake_env.write_text("#!/bin/sh\n")
    fake_env.chmod(0o755)
    monkeypatch.setenv("ONEGRAB_ONE2HTML", str(fake_env))
    assert convert.find_one2html() == fake_env

    own_home = tmp_path / "data"
    monkeypatch.delenv("ONEGRAB_ONE2HTML")
    monkeypatch.setenv("XDG_DATA_HOME", str(own_home))
    own = built_converter()
    own.parent.mkdir(parents=True)
    own.write_text("#!/bin/sh\n")
    own.chmod(0o755)
    assert convert.find_one2html() == own


def test_patched_converter_parses_sample_that_stock_fails(tmp_path):
    sample = Path(__file__).parent / "samples" / "handwriting_recognition.one"
    if not sample.is_file():
        pytest.skip("run scripts/fetch_samples.sh")
    if convert.find_one2html() != built_converter():
        pytest.skip("run `onegrab install-converter` first")
    ok, err = convert.convert_section(sample, tmp_path / "html")
    assert ok, err
