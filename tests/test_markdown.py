"""Tests for markdown conversion, ink metrics, and docx extraction."""

from __future__ import annotations

import zipfile
from pathlib import Path

from onegrab.markdown import convert, docx_text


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
