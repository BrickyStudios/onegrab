"""HTML and DOCX text extraction, markdown generation, and asset analysis."""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"})
DOCX_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


@dataclass(frozen=True)
class PageText:
    """Parsed page text and metadata."""

    title: str
    text: str
    image_urls: list[str]
    has_ink: bool
    ink_strokes: int
    ink_marks: int = 0


class _OneNoteHTMLParser(HTMLParser):
    def __init__(self, tables_as_markdown: bool = False) -> None:
        super().__init__()
        self.tables_as_markdown = tables_as_markdown
        self.title_parts: list[str] = []
        self.in_title = False
        self.ignore_depth = 0

        self.image_urls: list[str] = []
        self.current_line: list[str] = []
        self.lines: list[str] = []

        # Table parsing state
        self.in_table = False
        self.table_rows: list[list[str]] = []
        self.current_row: list[str] = []
        self.current_cell: list[str] = []

    def _flush_line(self) -> None:
        line_str = "".join(self.current_line).replace("\u00a0", " ").strip()
        if line_str:
            self.lines.append(line_str)
        self.current_line = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_lower = tag.lower()
        attr_dict = {k.lower(): v for k, v in attrs if v is not None}

        if tag_lower in ("script", "style", "noscript"):
            self.ignore_depth += 1
            return

        if self.ignore_depth > 0:
            return

        if tag_lower == "title":
            self.in_title = True
            return

        if tag_lower == "img":
            url = attr_dict.get("data-fullres-src") or attr_dict.get("src")
            if url and url.strip():
                self.image_urls.append(url.strip())
            alt = attr_dict.get("alt")
            if alt and alt.strip():
                self._flush_line()
                for line in alt.splitlines():
                    cleaned = line.replace("\u00a0", " ").strip()
                    if cleaned:
                        self.lines.append(cleaned)
                self._flush_line()
            return

        if self.tables_as_markdown:
            if tag_lower == "table":
                self._flush_line()
                self.in_table = True
                self.table_rows = []
                self.current_row = []
                self.current_cell = []
                return

            if self.in_table:
                if tag_lower == "tr":
                    self.current_row = []
                    self.current_cell = []
                    return
                if tag_lower in ("td", "th"):
                    self.current_cell = []
                    return
                if tag_lower == "br":
                    self.current_cell.append(" ")
                    return

        if tag_lower in ("p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "td", "th", "br"):
            self._flush_line()

        if tag_lower == "li":
            self._flush_line()
            self.current_line.append("- ")

    def handle_endtag(self, tag: str) -> None:
        tag_lower = tag.lower()
        if tag_lower in ("script", "style", "noscript"):
            if self.ignore_depth > 0:
                self.ignore_depth -= 1
            return

        if self.ignore_depth > 0:
            return

        if tag_lower == "title":
            self.in_title = False
            return

        if self.tables_as_markdown and self.in_table:
            if tag_lower in ("td", "th"):
                cell_str = " ".join(
                    "".join(self.current_cell).replace("\u00a0", " ").split()
                ).replace("|", "\\|")
                self.current_row.append(cell_str)
                self.current_cell = []
                return
            if tag_lower == "tr":
                if self.current_row:
                    self.table_rows.append(self.current_row)
                    self.current_row = []
                return
            if tag_lower == "table":
                self.in_table = False
                if self.table_rows and any(any(c for c in r) for r in self.table_rows):
                    max_cols = max(len(r) for r in self.table_rows)
                    if max_cols > 0:
                        self._flush_line()
                        header = self.table_rows[0] + [""] * (max_cols - len(self.table_rows[0]))
                        self.lines.append("| " + " | ".join(header) + " |")
                        self.lines.append("| " + " | ".join(["---"] * max_cols) + " |")
                        for row in self.table_rows[1:]:
                            padded = row + [""] * (max_cols - len(row))
                            self.lines.append("| " + " | ".join(padded) + " |")
                        self.lines.append("")
                self.table_rows = []
                return

        if tag_lower in ("p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "td", "th"):
            self._flush_line()

    def handle_data(self, data: str) -> None:
        if self.ignore_depth > 0:
            return

        if self.in_title:
            self.title_parts.append(data)
            return

        cleaned = data.replace("\r", "")
        if self.tables_as_markdown and self.in_table:
            self.current_cell.append(cleaned)
        else:
            self.current_line.append(cleaned)


def convert(html_content: str, tables_as_markdown: bool = False) -> PageText:
    """Convert OneNote HTML to PageText with plain text, image URLs, and ink metrics."""
    if not html_content or not html_content.strip():
        return PageText(
            title="", text="", image_urls=[], has_ink=False, ink_strokes=0, ink_marks=0
        )

    # Stroke count via regex
    trace_matches = re.findall(r"<(?:[a-zA-Z0-9_\-]+:)?trace\b", html_content, re.IGNORECASE)
    ink_strokes = len(trace_matches)

    # Count ink-text elements outside style/script
    no_style = re.sub(
        r"<(?:style|script)\b[^>]*>.*?</(?:style|script)>",
        "",
        html_content,
        flags=re.DOTALL | re.IGNORECASE,
    )
    ink_marks = len(
        re.findall(
            r'class=["\'][^"\']*\bink-text\b[^"\']*["\']|<ink-text\b',
            no_style,
            re.IGNORECASE,
        )
    )
    has_ink = (ink_strokes > 0) or (ink_marks > 0)

    parser = _OneNoteHTMLParser(tables_as_markdown=tables_as_markdown)
    parser.feed(html_content)
    parser.close()
    parser._flush_line()

    title = "".join(parser.title_parts).replace("\u00a0", " ").strip()

    text_lines: list[str] = []
    prev_empty = False
    for line in parser.lines:
        s = line.strip()
        if not s:
            if not prev_empty:
                text_lines.append("")
                prev_empty = True
        else:
            text_lines.append(s)
            prev_empty = False

    text = "\n".join(text_lines).strip()

    return PageText(
        title=title,
        text=text,
        image_urls=parser.image_urls,
        has_ink=has_ink,
        ink_strokes=ink_strokes,
        ink_marks=ink_marks,
    )


def docx_text(docx_path: Path) -> str:
    """Extract paragraphs and markdown tables from an OOXML docx file."""
    if not docx_path.is_file():
        return ""
    try:
        with zipfile.ZipFile(docx_path) as z:
            if "word/document.xml" not in z.namelist():
                return ""
            with z.open("word/document.xml") as f:
                root = ET.fromstring(f.read())
    except (zipfile.BadZipFile, OSError, ET.ParseError):
        return ""

    body = root.find(f"{{{DOCX_NS}}}body")
    if body is None:
        return ""

    out_parts: list[str] = []
    for child in body:
        tag = child.tag.split("}")[-1]
        if tag == "p":
            p_text = "".join(t.text for t in child.iter(f"{{{DOCX_NS}}}t") if t.text)
            p_clean = " ".join(p_text.replace("\u00a0", " ").split())
            if p_clean:
                out_parts.append(p_clean)
        elif tag == "tbl":
            rows: list[list[str]] = []
            for tr in child.findall(f"{{{DOCX_NS}}}tr"):
                row: list[str] = []
                for tc in tr.findall(f"{{{DOCX_NS}}}tc"):
                    cell_text = " ".join(
                        "".join(t.text for t in p.iter(f"{{{DOCX_NS}}}t") if t.text)
                        .replace("\u00a0", " ")
                        .strip()
                        for p in tc.findall(f"{{{DOCX_NS}}}p")
                    )
                    row.append(" ".join(cell_text.split()).replace("|", "\\|"))
                if any(row):
                    rows.append(row)
            if rows:
                max_cols = max(len(r) for r in rows)
                header = rows[0] + [""] * (max_cols - len(rows[0]))
                tbl_lines = [
                    "| " + " | ".join(header) + " |",
                    "| " + " | ".join(["---"] * max_cols) + " |",
                ]
                for r in rows[1:]:
                    padded = r + [""] * (max_cols - len(r))
                    tbl_lines.append("| " + " | ".join(padded) + " |")
                out_parts.append("\n".join(tbl_lines))

    return "\n\n".join(out_parts)


def _extract_page_assets(html_content: str, asset_dir: Path) -> tuple[list[str], list[str]]:
    """Find images and attachments referenced in page HTML that exist in asset_dir."""
    raw_refs = re.findall(r'(?:src|href)=["\']([^"\']+)["\']', html_content, re.IGNORECASE)
    images: list[str] = []
    attachments: list[str] = []
    seen: set[str] = set()

    for ref in raw_refs:
        clean = unquote(ref.split("?")[0].split("#")[0]).strip()
        fn = Path(clean).name
        if not fn or fn in seen:
            continue
        if fn.endswith(".html"):
            continue
        if (asset_dir / fn).is_file():
            seen.add(fn)
            ext = Path(fn).suffix.lower()
            if ext in IMAGE_EXTENSIONS:
                images.append(fn)
            else:
                attachments.append(fn)

    return images, attachments


class _NavAnchorParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.anchors: list[tuple[str, str, int]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "a":
            d = {k.lower(): v for k, v in attrs if v is not None}
            if "href" in d and "title" in d:
                level = 1
                for cls in d.get("class", "").split():
                    m = re.fullmatch(r"l([1-9]\d*)", cls)
                    if m:
                        level = int(m.group(1))
                        break
                self.anchors.append((d["title"], d["href"], level))


def section_pages_with_levels(html_dir: Path, stem: str) -> list[tuple[str, Path, int]]:
    """Return (title, page_file_path, level) in OneNote order for section."""
    index_file = html_dir / f"{stem}.html"
    page_dir = html_dir / stem
    page_files: list[tuple[str, Path, int]] = []

    if index_file.is_file():
        idx_html = index_file.read_text(encoding="utf-8", errors="replace")
        parser = _NavAnchorParser()
        parser.feed(idx_html)
        parser.close()

        for raw_title, href, level in parser.anchors:
            clean_href = unquote(href.split("?")[0].split("#")[0]).strip()
            target_fn = Path(clean_href).name
            target_path = page_dir / target_fn
            if target_path.is_file():
                page_title = html.unescape(raw_title).strip() or target_fn
                page_files.append((page_title, target_path, level))

    if not page_files and page_dir.is_dir():
        for h in sorted(page_dir.glob("*.html")):
            if h.resolve() == index_file.resolve():
                continue
            # Extract title from HTML title tag if available
            content = h.read_text(encoding="utf-8", errors="replace")
            doc = convert(content)
            title = doc.title or h.stem
            page_files.append((title, h, 1))

    return page_files


def section_pages(html_dir: Path, stem: str) -> list[tuple[str, Path]]:
    """Return (title, page_file_path) in OneNote order for section."""
    return [(title, path) for title, path, _ in section_pages_with_levels(html_dir, stem)]


def page_to_markdown(html_path: Path, title: str, assets_dir: Path) -> tuple[str, dict]:
    """Convert a page HTML file to Markdown and extract assets and ink metrics."""
    content = html_path.read_text(encoding="utf-8", errors="replace")
    doc = convert(content, tables_as_markdown=True)
    images, attachments = _extract_page_assets(content, assets_dir)

    md_parts: list[str] = [f"# {title}"]
    if doc.text:
        md_parts.append(doc.text)

    for att in attachments:
        if att.lower().endswith(".docx"):
            docx_content = docx_text(assets_dir / att)
            if docx_content:
                md_parts.append(f"## Attachment: {att}\n\n{docx_content}")

    markdown_text = "\n\n".join(md_parts).strip() + "\n"
    meta = {
        "images": images,
        "attachments": attachments,
        "ink": doc.ink_strokes + doc.ink_marks,
    }
    return markdown_text, meta
