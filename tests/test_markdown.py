"""Tests for markdown conversion, ink metrics, and docx extraction."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from onegrab.library import build
from onegrab.markdown import convert, docx_text, section_pages, section_pages_with_levels


def test_convert_tables_to_markdown() -> None:
    html_content = """
    <html>
      <head><title>Table Test</title></head>
      <body>
        <h1>Heading</h1>
        <table>
          <tr><th>Item</th><th>Price</th></tr>
          <tr><td>Apple</td><td>$1.00</td></tr>
          <tr><td>Banana</td><td>$0.50</td></tr>
        </table>
      </body>
    </html>
    """
    doc = convert(html_content, tables_as_markdown=True)
    assert doc.title == "Table Test"
    assert "| Item | Price |" in doc.text
    assert "| --- | --- |" in doc.text
    assert "| Apple | $1.00 |" in doc.text
    assert "| Banana | $0.50 |" in doc.text


def test_convert_ink_counting() -> None:
    html_content = """
    <html>
      <head><title>Ink Test</title></head>
      <body>
        <p>Some text</p>
        <trace id="1" points="0,0 1,1"/>
        <trace id="2" points="2,2 3,3"/>
        <span class="ink-text">Handwritten note</span>
      </body>
    </html>
    """
    doc = convert(html_content)
    assert doc.has_ink is True
    assert doc.ink_strokes == 2
    assert doc.ink_marks == 1


def test_docx_text_extraction(tmp_path: Path) -> None:
    docx_file = tmp_path / "sample.docx"
    doc_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
    <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
      <w:body>
        <w:p><w:r><w:t>Introduction text</w:t></w:r></w:p>
        <w:tbl>
          <w:tr>
            <w:tc><w:p><w:r><w:t>Key</w:t></w:r></w:p></w:tc>
            <w:tc><w:p><w:r><w:t>Value</w:t></w:r></w:p></w:tc>
          </w:tr>
          <w:tr>
            <w:tc><w:p><w:r><w:t>Alpha</w:t></w:r></w:p></w:tc>
            <w:tc><w:p><w:r><w:t>100</w:t></w:r></w:p></w:tc>
          </w:tr>
        </w:tbl>
      </w:body>
    </w:document>
    """
    with zipfile.ZipFile(docx_file, "w") as z:
        z.writestr("word/document.xml", doc_xml)

    extracted = docx_text(docx_file)
    assert "Introduction text" in extracted
    assert "| Key | Value |" in extracted
    assert "| Alpha | 100 |" in extracted


def test_section_pages_with_levels_and_manifest_build(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    slug = "nb"
    nb_dir = out_dir / slug
    raw_dir = nb_dir / "raw"
    html_dir = nb_dir / "html" / "Group"
    page_dir = html_dir / "Sec"
    raw_dir.mkdir(parents=True)
    page_dir.mkdir(parents=True)

    (raw_dir / "index.json").write_text(
        json.dumps([{"rel": "Group/Sec.one", "size": 10, "modified": "2025-10-07T00:00:00Z"}]),
        encoding="utf-8",
    )
    (nb_dir / "convert.json").write_text(
        json.dumps({"Group/Sec.one": {"ok": True, "error": ""}}),
        encoding="utf-8",
    )

    for fn, title in [
        ("Top.html", "Top"),
        ("Sub.html", "Sub"),
        ("Tipps.html", "Tipps"),
        ("Default.html", "Default"),
    ]:
        (page_dir / fn).write_text(
            f"<html><head><title>{title}</title></head><body><p>{title}</p></body></html>",
            encoding="utf-8",
        )

    (html_dir / "Sec.html").write_text(
        """<!DOCTYPE html>
<html><body><nav><ul>
  <li><a href="Sec/Top%2Ehtml" target="content" class="l1" title="Top">Top</a></li>
  <li><a href="Sec/Sub%2Ehtml" target="content" class="active l2" title="Sub">Sub</a></li>
  <li><a href="Sec/Tipps%2Ehtml" target="content" class="l3" title="Tipps">Tipps</a></li>
  <li><a href="Sec/Default%2Ehtml" target="content" title="Default">Default</a></li>
</ul></nav></body></html>
""",
        encoding="utf-8",
    )

    with_levels = section_pages_with_levels(html_dir, "Sec")
    assert [(t, p.name, lvl) for t, p, lvl in with_levels] == [
        ("Top", "Top.html", 1),
        ("Sub", "Sub.html", 2),
        ("Tipps", "Tipps.html", 3),
        ("Default", "Default.html", 1),
    ]

    plain = section_pages(html_dir, "Sec")
    assert [(t, p.name) for t, p in plain] == [
        ("Top", "Top.html"),
        ("Sub", "Sub.html"),
        ("Tipps", "Tipps.html"),
        ("Default", "Default.html"),
    ]

    manifest = build(out_dir, slug)
    pages = manifest["sections"][0]["pages"]
    assert [(p["title"], p["level"]) for p in pages] == [
        ("Top", 1),
        ("Sub", 2),
        ("Tipps", 3),
        ("Default", 1),
    ]

    # Fallback without index file defaults level to 1
    (html_dir / "Sec.html").unlink()
    fallback = section_pages_with_levels(html_dir, "Sec")
    assert len(fallback) == 4
    assert all(lvl == 1 for _, _, lvl in fallback)
