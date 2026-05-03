from __future__ import annotations

import re
import textwrap
from html.parser import HTMLParser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
HTML_PATH = ROOT / "docs" / "Resilytics_User_Manual.html"
PDF_PATH = ROOT / "docs" / "Resilytics_User_Manual.pdf"


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


class ManualHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.blocks: list[tuple[str, str]] = []
        self.skip_depth = 0
        self.capture_tag: str | None = None
        self.capture_parts: list[str] = []
        self.in_cell = False
        self.cell_parts: list[str] = []
        self.row_cells: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = dict(attrs)
        if tag in {"style", "script", "head"}:
            self.skip_depth += 1
            return
        if self.skip_depth:
            return
        if tag == "section" and "page-break" in (attrs_dict.get("class") or ""):
            if self.blocks and self.blocks[-1][0] != "pagebreak":
                self.blocks.append(("pagebreak", ""))
            return
        if tag in {"h1", "h2", "h3", "p", "li"}:
            self.capture_tag = tag
            self.capture_parts = []
            return
        if tag == "tr":
            self.row_cells = []
            return
        if tag in {"td", "th"}:
            self.in_cell = True
            self.cell_parts = []

    def handle_endtag(self, tag: str) -> None:
        if tag in {"style", "script", "head"} and self.skip_depth:
            self.skip_depth -= 1
            return
        if self.skip_depth:
            return
        if tag in {"h1", "h2", "h3", "p", "li"} and self.capture_tag == tag:
            text = normalize_text(" ".join(self.capture_parts))
            if text:
                self.blocks.append((tag, text))
            self.capture_tag = None
            self.capture_parts = []
            return
        if tag in {"td", "th"} and self.in_cell:
            cell = normalize_text(" ".join(self.cell_parts))
            if cell:
                self.row_cells.append(cell)
            self.in_cell = False
            self.cell_parts = []
            return
        if tag == "tr" and self.row_cells:
            self.blocks.append(("tr", " | ".join(self.row_cells)))
            self.row_cells = []

    def handle_data(self, data: str) -> None:
        if self.skip_depth:
            return
        if self.in_cell:
            self.cell_parts.append(data)
            return
        if self.capture_tag:
            self.capture_parts.append(data)


def extract_blocks(html: str) -> list[tuple[str, str]]:
    parser = ManualHTMLParser()
    parser.feed(html)
    return parser.blocks


def wrap_text(text: str, font_size: float, width: float, prefix: str = "", indent: str = "") -> list[str]:
    average_char_width = max(font_size * 0.52, 4.5)
    max_chars = max(24, int(width / average_char_width))
    return textwrap.wrap(
        text,
        width=max_chars,
        initial_indent=prefix,
        subsequent_indent=indent,
        break_long_words=False,
        break_on_hyphens=False,
    )


def escape_pdf_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def render_pages(blocks: list[tuple[str, str]]) -> list[str]:
    page_width = 595
    page_height = 842
    left = 48
    right = 48
    top = 54
    bottom = 48
    usable_width = page_width - left - right

    styles = {
        "h1": {"font": "F2", "size": 24, "leading": 30, "before": 0, "after": 10},
        "h2": {"font": "F2", "size": 16, "leading": 22, "before": 16, "after": 6},
        "h3": {"font": "F2", "size": 12, "leading": 16, "before": 10, "after": 3},
        "p": {"font": "F1", "size": 10.5, "leading": 14, "before": 0, "after": 6},
        "li": {"font": "F1", "size": 10.5, "leading": 14, "before": 0, "after": 2},
        "tr": {"font": "F1", "size": 9.5, "leading": 12, "before": 0, "after": 4},
    }

    page_commands: list[str] = []
    current_commands: list[str] = []
    y = page_height - top

    def flush_page() -> None:
        nonlocal current_commands, y
        if not current_commands:
            return
        page_number = len(page_commands) + 1
        footer = f"BT /F1 9 Tf {page_width - 80} 28 Td ({page_number}) Tj ET"
        current_commands.append(footer)
        page_commands.append("\n".join(current_commands))
        current_commands = []
        y = page_height - top

    def ensure_space(required_height: float) -> None:
        nonlocal y
        if y - required_height < bottom:
            flush_page()

    def add_line(font: str, size: float, text: str, x: float) -> None:
        nonlocal y
        safe = escape_pdf_text(text)
        current_commands.append(f"BT /{font} {size} Tf {x:.2f} {y:.2f} Td ({safe}) Tj ET")

    for block_type, text in blocks:
        if block_type == "pagebreak":
            flush_page()
            continue
        if block_type not in styles:
            continue

        style = styles[block_type]
        prefix = ""
        indent = ""
        x = left
        if block_type == "li":
            prefix = "- "
            indent = "  "
            x = left + 6
        elif block_type == "tr":
            x = left + 4

        lines = wrap_text(text, style["size"], usable_width - (x - left), prefix=prefix, indent=indent)
        block_height = style["before"] + len(lines) * style["leading"] + style["after"]
        ensure_space(block_height)
        y -= style["before"]
        for line in lines:
            add_line(style["font"], style["size"], line, x)
            y -= style["leading"]
        y -= style["after"]

    flush_page()
    return page_commands


def write_pdf(page_streams: list[str], output_path: Path) -> None:
    page_width = 595
    page_height = 842
    font_regular_id = 1
    font_bold_id = 2
    content_start = 3
    page_start = content_start + len(page_streams)
    pages_id = page_start + len(page_streams)
    catalog_id = pages_id + 1
    object_count = catalog_id

    objects: dict[int, bytes] = {
        font_regular_id: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        font_bold_id: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
    }

    for index, stream_text in enumerate(page_streams):
        content_id = content_start + index
        stream = stream_text.encode("latin-1", "replace")
        objects[content_id] = (
            f"<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"\nendstream"
        )

    for index in range(len(page_streams)):
        page_id = page_start + index
        content_id = content_start + index
        objects[page_id] = (
            f"<< /Type /Page /Parent {pages_id} 0 R "
            f"/MediaBox [0 0 {page_width} {page_height}] "
            f"/Resources << /Font << /F1 {font_regular_id} 0 R /F2 {font_bold_id} 0 R >> >> "
            f"/Contents {content_id} 0 R >>".encode("ascii")
        )

    kids = " ".join(f"{page_start + index} 0 R" for index in range(len(page_streams)))
    objects[pages_id] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_streams)} >>".encode("ascii")
    objects[catalog_id] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii")

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0] * (object_count + 1)
    for object_id in range(1, object_count + 1):
        offsets[object_id] = len(pdf)
        pdf.extend(f"{object_id} 0 obj\n".encode("ascii"))
        pdf.extend(objects[object_id])
        pdf.extend(b"\nendobj\n")

    xref_offset = len(pdf)
    pdf.extend(f"xref\n0 {object_count + 1}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for object_id in range(1, object_count + 1):
        pdf.extend(f"{offsets[object_id]:010} 00000 n \n".encode("ascii"))
    pdf.extend(
        (
            f"trailer\n<< /Size {object_count + 1} /Root {catalog_id} 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )

    output_path.write_bytes(pdf)


def main() -> None:
    html = HTML_PATH.read_text(encoding="utf-8")
    blocks = extract_blocks(html)
    page_streams = render_pages(blocks)
    PDF_PATH.write_bytes(b"")
    write_pdf(page_streams, PDF_PATH)
    print(PDF_PATH)


if __name__ == "__main__":
    main()
