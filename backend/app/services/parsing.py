"""Document parsing: PDF (text + OCR fallback), DOCX, HTML, TXT/MD -> structured blocks.

Each block carries its page (when the format has pages) and its heading path, so the chunker
can be section-aware and citations can point to page + section.
"""
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

HeadingPath = Tuple[str, ...]


class UnsupportedFileType(Exception):
    pass


class ParseError(Exception):
    pass


@dataclass
class Block:
    text: str
    page: Optional[int]
    heading_path: HeadingPath = ()


@dataclass
class ParsedDocument:
    blocks: List[Block]
    page_count: int = 0
    ocr_pages: int = 0


ALLOWED_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "html": "text/html",
    "txt": "text/plain",
    "md": "text/markdown",
}
_EXT_ALIASES = {"htm": "html", "markdown": "md"}


def detect_type(path: Path, filename: str) -> Tuple[str, str]:
    """Return (kind, mime) based on content sniffing, with the extension used to disambiguate text types."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    ext = _EXT_ALIASES.get(ext, ext)
    with open(path, "rb") as f:
        head = f.read(4096)
    if head.startswith(b"%PDF-"):
        kind = "pdf"
    elif head.startswith(b"PK"):
        import zipfile

        try:
            with zipfile.ZipFile(path) as z:
                kind = "docx" if "word/document.xml" in z.namelist() else ""
        except zipfile.BadZipFile:
            kind = ""
    elif b"\x00" in head:
        kind = ""
    elif ext in ("html", "md", "txt"):
        kind = ext
    else:
        kind = ""
    if kind not in ALLOWED_TYPES:
        raise UnsupportedFileType(
            f"Unsupported or unrecognized file type for '{filename}'. Allowed: {', '.join(ALLOWED_TYPES)}"
        )
    if ext and ext in ALLOWED_TYPES and ext != kind and kind in ("pdf", "docx"):
        raise UnsupportedFileType(f"File extension .{ext} does not match content type {kind}")
    return kind, ALLOWED_TYPES[kind]


class _Headings:
    def __init__(self):
        self._stack: List[Tuple[int, str]] = []

    def push(self, level: int, text: str) -> None:
        while self._stack and self._stack[-1][0] >= level:
            self._stack.pop()
        self._stack.append((level, text))

    @property
    def path(self) -> HeadingPath:
        return tuple(t for _, t in self._stack)


# ----------------------------------------------------------------------------- PDF

_DIGITS = re.compile(r"\d+")


def _is_heading(text: str, size: float, bold_ratio: float, body: float) -> bool:
    if len(text) > 150 or len(text) < 3 or not any(c.isalpha() for c in text):
        return False
    if size >= body * 1.15:
        return True
    return bold_ratio > 0.8 and size >= body and len(text) < 100 and not text.endswith((".", ",", ";"))


def parse_pdf(path: Path, ocr_enabled: bool = True, ocr_min_chars: int = 40, ocr_dpi: int = 300) -> ParsedDocument:
    import pymupdf

    try:
        doc = pymupdf.open(str(path))
    except Exception as exc:  # corrupted / encrypted
        raise ParseError(f"Cannot open PDF: {exc}") from exc
    if doc.needs_pass:
        raise ParseError("PDF is password protected")

    size_chars: Counter = Counter()
    pages: List[List[dict]] = []
    ocr_pages = 0

    for page in doc:
        height = page.rect.height or 1
        items: List[dict] = []
        for b in page.get_text("dict")["blocks"]:
            if b.get("type") != 0:
                continue
            lines, max_size, bold, chars = [], 0.0, 0, 0
            for line in b["lines"]:
                lt = "".join(s["text"] for s in line["spans"]).strip()
                if not lt:
                    continue
                lines.append(lt)
                for s in line["spans"]:
                    n = len(s["text"].strip())
                    chars += n
                    max_size = max(max_size, s["size"])
                    if s["flags"] & 16 or "bold" in s["font"].lower():
                        bold += n
                    size_chars[round(s["size"] * 2) / 2] += n
            if lines:
                y0, y1 = b["bbox"][1], b["bbox"][3]
                items.append(
                    {
                        "text": " ".join(lines),
                        "size": max_size,
                        "bold_ratio": bold / chars if chars else 0.0,
                        "margin": y1 < height * 0.08 or y0 > height * 0.92,
                        "ocr": False,
                    }
                )
        if ocr_enabled and sum(len(i["text"]) for i in items) < ocr_min_chars:
            text = _ocr_page(page, ocr_dpi)
            if text.strip():
                ocr_pages += 1
                items = [
                    {"text": " ".join(p.split()), "size": 0.0, "bold_ratio": 0.0, "margin": False, "ocr": True}
                    for p in re.split(r"\n\s*\n", text)
                    if p.strip()
                ]
        pages.append(items)

    # Drop running headers/footers (text repeated in the page margins, ignoring page numbers).
    if len(pages) >= 4:
        margin_count: Counter = Counter()
        for items in pages:
            for key in {_DIGITS.sub("#", i["text"]) for i in items if i["margin"]}:
                margin_count[key] += 1
        threshold = max(3, len(pages) // 2)
        for items in pages:
            items[:] = [
                i for i in items if not (i["margin"] and margin_count[_DIGITS.sub("#", i["text"])] >= threshold)
            ]

    body = size_chars.most_common(1)[0][0] if size_chars else 10.0
    heading_sizes = sorted(
        {
            round(i["size"] * 2) / 2
            for items in pages
            for i in items
            if not i["ocr"] and _is_heading(i["text"], i["size"], i["bold_ratio"], body)
        },
        reverse=True,
    )

    headings = _Headings()
    blocks: List[Block] = []
    for pno, items in enumerate(pages, start=1):
        for i in items:
            if not i["ocr"] and _is_heading(i["text"], i["size"], i["bold_ratio"], body):
                level = heading_sizes.index(round(i["size"] * 2) / 2) + 1
                headings.push(level, i["text"])
            else:
                blocks.append(Block(text=i["text"], page=pno, heading_path=headings.path))
    return ParsedDocument(blocks=blocks, page_count=len(pages), ocr_pages=ocr_pages)


def _ocr_page(page, dpi: int) -> str:
    try:
        import pytesseract
        from PIL import Image

        pix = page.get_pixmap(dpi=dpi)
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        return pytesseract.image_to_string(img)
    except Exception as exc:
        raise ParseError(f"OCR failed (is tesseract installed?): {exc}") from exc


# ----------------------------------------------------------------------------- DOCX


def parse_docx(path: Path) -> ParsedDocument:
    from docx import Document as Docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    try:
        d = Docx(str(path))
    except Exception as exc:
        raise ParseError(f"Cannot open DOCX: {exc}") from exc

    headings = _Headings()
    blocks: List[Block] = []
    for child in d.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            p = Paragraph(child, d)
            text = p.text.strip()
            if not text:
                continue
            style = p.style.name if p.style is not None else ""
            m = re.match(r"Heading (\d)", style)
            if m:
                headings.push(int(m.group(1)), text)
            elif style == "Title":
                headings.push(1, text)
            else:
                blocks.append(Block(text=text, page=None, heading_path=headings.path))
        elif tag == "tbl":
            t = Table(child, d)
            rows = []
            for row in t.rows:
                cells = []
                for c in row.cells:
                    ct = c.text.strip()
                    if ct and (not cells or cells[-1] != ct):  # merged cells repeat
                        cells.append(ct)
                if cells:
                    rows.append(" | ".join(cells))
            if rows:
                blocks.append(Block(text="\n".join(rows), page=None, heading_path=headings.path))
    return ParsedDocument(blocks=blocks, page_count=0)


# ----------------------------------------------------------------------------- HTML


def parse_html(path: Path) -> ParsedDocument:
    from bs4 import BeautifulSoup

    raw = path.read_bytes().decode("utf-8", errors="replace")
    soup = BeautifulSoup(raw, "html.parser")
    for t in soup(["script", "style", "nav", "footer", "header", "aside", "form", "noscript"]):
        t.decompose()
    root = soup.body or soup
    headings = _Headings()
    blocks: List[Block] = []
    for el in root.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "pre", "blockquote", "tr"]):
        if el.name != "tr" and el.find_parent(["tr", "pre", "blockquote"]):
            continue
        if el.name == "li" and el.find_parent("li"):
            continue
        if el.name == "tr":
            cells = [c.get_text(" ", strip=True) for c in el.find_all(["td", "th"])]
            text = " | ".join(c for c in cells if c)
        else:
            text = el.get_text(" ", strip=True)
        text = text.strip()
        if not text:
            continue
        if el.name[0] == "h" and len(el.name) == 2 and el.name[1].isdigit():
            headings.push(int(el.name[1]), text)
        else:
            blocks.append(Block(text=text, page=None, heading_path=headings.path))
    return ParsedDocument(blocks=blocks)


# ----------------------------------------------------------------------------- TXT / MD


def parse_text(path: Path, markdown: bool) -> ParsedDocument:
    raw = path.read_bytes().decode("utf-8", errors="replace")
    headings = _Headings()
    blocks: List[Block] = []
    for para in re.split(r"\n\s*\n", raw):
        para = para.strip()
        if not para:
            continue
        m = re.match(r"^(#{1,6})\s+(.+)$", para) if markdown else None
        if m and "\n" not in para:
            headings.push(len(m.group(1)), m.group(2).strip())
        else:
            blocks.append(Block(text=para, page=None, heading_path=headings.path))
    return ParsedDocument(blocks=blocks)


def parse_document(
    path: Path,
    kind: str,
    *,
    ocr_enabled: bool = True,
    ocr_min_chars: int = 40,
    ocr_dpi: int = 300,
) -> ParsedDocument:
    if kind == "pdf":
        parsed = parse_pdf(path, ocr_enabled, ocr_min_chars, ocr_dpi)
    elif kind == "docx":
        parsed = parse_docx(path)
    elif kind == "html":
        parsed = parse_html(path)
    elif kind in ("txt", "md"):
        parsed = parse_text(path, markdown=(kind == "md"))
    else:
        raise UnsupportedFileType(kind)
    if not parsed.blocks:
        raise ParseError("No extractable text found in document")
    return parsed
