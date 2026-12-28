import pymupdf
import pytest
from app.services.chunking import chunk_blocks
from app.services.parsing import ParseError, UnsupportedFileType, detect_type, parse_document
from docx import Document as Docx


def _pdf(path, pages):
    doc = pymupdf.open()
    for page_items in pages:
        page = doc.new_page()
        y = 100
        for text, size in page_items:
            page.insert_text((72, y), text, fontsize=size)
            y += size + 18
    doc.save(str(path))
    doc.close()


def test_pdf_headings_pages_and_sections(tmp_path):
    p = tmp_path / "policy.pdf"
    _pdf(
        p,
        [
            [("1. Access Control", 20), ("Users must authenticate with MFA before access.", 10),
             ("Passwords expire every ninety days for all staff accounts.", 10)],
            [("2. Incident Response", 20), ("Incidents must be reported within 24 hours of discovery.", 10)],
        ],
    )
    kind, _ = detect_type(p, "policy.pdf")
    assert kind == "pdf"
    parsed = parse_document(p, kind, ocr_enabled=False)
    assert parsed.page_count == 2
    chunks = chunk_blocks(parsed.blocks, 1000, 100)
    by_section = {c.section_path: c for c in chunks}
    assert set(by_section) == {"1. Access Control", "2. Incident Response"}
    assert by_section["1. Access Control"].page == 1
    assert by_section["2. Incident Response"].page == 2
    assert "MFA" in by_section["1. Access Control"].text


def test_docx_heading_hierarchy_and_table(tmp_path):
    p = tmp_path / "hr.docx"
    d = Docx()
    d.add_heading("Leave Policy", level=1)
    d.add_heading("Annual Leave", level=2)
    d.add_paragraph("Employees receive twenty five days of paid annual leave per year.")
    t = d.add_table(rows=1, cols=2)
    t.rows[0].cells[0].text = "Grade"
    t.rows[0].cells[1].text = "Days"
    d.save(str(p))
    kind, _ = detect_type(p, "hr.docx")
    parsed = parse_document(p, kind)
    chunks = chunk_blocks(parsed.blocks)
    assert chunks[0].section_path == "Leave Policy > Annual Leave"
    assert any("Grade | Days" in c.text for c in chunks)


def test_html_and_markdown(tmp_path):
    h = tmp_path / "p.html"
    h.write_text(
        "<html><body><nav>menu</nav><h1>Security</h1><p>All laptops must use full disk encryption.</p>"
        "<script>x()</script></body></html>"
    )
    kind, _ = detect_type(h, "p.html")
    blocks = parse_document(h, kind).blocks
    assert blocks[0].heading_path == ("Security",) and "menu" not in blocks[0].text

    m = tmp_path / "p.md"
    m.write_text("# Top\n\n## Sub\n\nBody text that is long enough to keep.\n")
    kind, _ = detect_type(m, "p.md")
    blocks = parse_document(m, kind).blocks
    assert blocks[0].heading_path == ("Top", "Sub")


def test_detect_type_rejects_binary_and_mismatch(tmp_path):
    b = tmp_path / "x.bin"
    b.write_bytes(b"\x00\x01\x02binary")
    with pytest.raises(UnsupportedFileType):
        detect_type(b, "x.txt")
    pdf = tmp_path / "fake.docx"
    _pdf(pdf, [[("Hi", 12)]])
    with pytest.raises(UnsupportedFileType):
        detect_type(pdf, "fake.docx")


def test_empty_pdf_without_ocr_raises(tmp_path):
    p = tmp_path / "blank.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.save(str(p))
    with pytest.raises(ParseError):
        parse_document(p, "pdf", ocr_enabled=False)


def test_scanned_pdf_uses_ocr(tmp_path):
    """A page that only contains an image of text must be recovered via tesseract."""
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (1200, 300), "white")
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=60)
    d.text((40, 100), "Visitors must wear badges", fill="black", font=font)
    png = tmp_path / "scan.png"
    img.save(png)
    pdf = tmp_path / "scan.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=200)
    page.insert_image(page.rect, filename=str(png))
    doc.save(str(pdf))
    parsed = parse_document(pdf, "pdf", ocr_enabled=True)
    assert parsed.ocr_pages == 1
    assert "badges" in " ".join(b.text for b in parsed.blocks).lower()
