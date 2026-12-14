"""A small PDF writer for text documents (invoices, credit notes): A4 pages, Helvetica, no dependencies.
Images (a brand's logo) are given already decoded as 8-bit RGB, zlib-compressed (see app.core.images).

Text is encoded as Windows-1252 (the standard fonts' WinAnsi encoding), so £, € and accented Latin letters
print; anything else becomes "?". Lines that do not fit are cut with an ellipsis rather than wrapped.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field

A4 = (595, 842)
MARGIN = 50
# Average Helvetica glyph width as a share of the font size, used to cut text that would overflow.
_AVG = {"F1": 0.52, "F2": 0.56}


@dataclass
class Page:
    ops: list[str] = field(default_factory=list)
    images: list[int] = field(default_factory=list)   # indexes into Document.images


@dataclass(frozen=True)
class Image:
    width: int            # pixels
    height: int
    rgb_zlib: bytes       # width * height * 3 bytes of RGB, zlib-compressed


def _esc(text: str) -> bytes:
    raw = text.replace("\u2192", "-")   # arrows in routes; dashes and dots exist in WinAnsi
    data = raw.encode("cp1252", errors="replace")
    return data.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


class Document:
    """Lay text out top to bottom; `text` at an explicit x, `row` for table rows, new pages as needed."""

    def __init__(self, title: str) -> None:
        self.title = title
        self.images: list[Image] = []
        self.pages: list[Page] = []
        self.y = 0.0
        self.new_page()

    def new_page(self) -> None:
        self.pages.append(Page())
        self.y = A4[1] - MARGIN

    def ensure(self, height: float) -> None:
        if self.y - height < MARGIN + 20:
            self.new_page()

    def text(self, x: float, text: str, *, size: float = 10, bold: bool = False, width: float | None = None,
             align: str = "left") -> None:
        font = "F2" if bold else "F1"
        if width is not None:
            limit = int(width / (size * _AVG[font]))
            if len(text) > limit:
                text = text[: max(limit - 1, 1)] + "..."
        if align == "right" and width is not None:
            x = x + width - len(text) * size * _AVG[font]
        data = _esc(text).decode("latin-1")
        self.pages[-1].ops.append(f"BT /{font} {size} Tf {x:.1f} {self.y:.1f} Td ({data}) Tj ET")

    def paragraph(self, x: float, text: str, *, width: float, size: float = 9) -> None:
        """Word-wrapped text over as many lines (and pages) as it needs."""
        limit = max(int(width / (size * _AVG["F1"])), 10)
        for block in text.splitlines() or [""]:
            words, current = block.split(), ""
            lines = []
            for w in words:
                if current and len(current) + 1 + len(w) > limit:
                    lines.append(current)
                    current = w
                else:
                    current = f"{current} {w}".strip()
            lines.append(current)
            for ln in lines:
                self.ensure(size + 3)
                self.text(x, ln, size=size, width=width)
                self.line(size, 3)

    def line(self, size: float = 10, gap: float = 4) -> None:
        self.y -= size + gap

    def band(self, color: str, height: float = 6) -> None:
        """A full-width bar in a #rrggbb colour at the top of the content (brand colour on customer documents)."""
        try:
            r, g, b = (int(color.lstrip("#")[i: i + 2], 16) / 255 for i in (0, 2, 4))
        except ValueError:
            r = g = b = 0.2
        top = A4[1] - MARGIN + 18
        self.pages[-1].ops.append(f"{r:.3f} {g:.3f} {b:.3f} rg 0 {top:.1f} {A4[0]} {height:.1f} re f 0 g")

    def image(self, img: Image, x: float, top: float, max_w: float, max_h: float) -> float:
        """Draw `img` with its top-left corner at (x, top), scaled to fit max_w x max_h; returns the height used."""
        scale = min(max_w / img.width, max_h / img.height)
        w, h = img.width * scale, img.height * scale
        if img not in self.images:
            self.images.append(img)
        n = self.images.index(img)
        page = self.pages[-1]
        if n not in page.images:
            page.images.append(n)
        page.ops.append(f"q {w:.2f} 0 0 {h:.2f} {x:.2f} {top - h:.2f} cm /Im{n} Do Q")
        return h

    def rule(self) -> None:
        self.pages[-1].ops.append(f"0.6 w {MARGIN} {self.y + 4:.1f} m {A4[0] - MARGIN} {self.y + 4:.1f} l S")
        self.y -= 6

    def row(self, cells: Sequence[tuple[float, float, str, str]], *, size: float = 9, bold: bool = False) -> None:
        """cells: (x, width, text, align)."""
        self.ensure(size + 4)
        for x, width, text, align in cells:
            self.text(x, text, size=size, bold=bold, width=width, align=align)
        self.line(size)

    def render(self) -> bytes:
        objects: list[bytes] = []

        def add(body: bytes) -> int:
            objects.append(body)
            return len(objects)

        catalog = add(b"")   # filled in below
        pages_id = add(b"")
        f1 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        f2 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
        image_ids = [add(f"<< /Type /XObject /Subtype /Image /Width {img.width} /Height {img.height} "
                         f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode "
                         f"/Length {len(img.rgb_zlib)} >>\nstream\n".encode() + img.rgb_zlib + b"\nendstream")
                     for img in self.images]
        kids = []
        for n, page in enumerate(self.pages, start=1):
            footer = (f"BT /F1 8 Tf {MARGIN} 30 Td ({_esc(self.title).decode('latin-1')} - page {n} of "
                      f"{len(self.pages)}) Tj ET")
            stream = "\n".join([*page.ops, footer]).encode("latin-1")
            content = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
            xobjects = (" /XObject << " + " ".join(f"/Im{i} {image_ids[i]} 0 R" for i in page.images) + " >>"
                        if page.images else "")
            kids.append(add(
                f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {A4[0]} {A4[1]}] /Contents {content} 0 R "
                f"/Resources << /Font << /F1 {f1} 0 R /F2 {f2} 0 R >>{xobjects} >> >>".encode()))
        objects[catalog - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode()
        objects[pages_id - 1] = (f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] "
                                 f"/Count {len(kids)} >>").encode()
        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for i, body in enumerate(objects, start=1):
            offsets.append(len(out))
            out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
        xref = len(out)
        out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
        out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
        out += (f"trailer\n<< /Size {len(objects) + 1} /Root {catalog} 0 R >>\nstartxref\n{xref}\n%%EOF\n").encode()
        return bytes(out)


def bill_document(*, issuer: str, heading: str, number: str, bill_to: Sequence[str], facts: Sequence[str],
                  lines: Sequence[tuple[str, str]], total: str, footer: str) -> bytes:
    """A one-table bill: issuer and heading, bill-to beside the key facts, description/amount lines, a total
    and a closing status sentence."""
    doc = Document(f"{issuer} {heading.lower()} {number}")
    doc.text(MARGIN, issuer, size=16, bold=True)
    doc.text(360, heading, size=14, bold=True)
    doc.line(16, 10)
    left = ["Bill to", *bill_to]
    for i in range(max(len(left), len(facts))):
        if i < len(left):
            doc.text(MARGIN, left[i], width=290, bold=i == 0)
        if i < len(facts):
            doc.text(360, facts[i])
        doc.line()
    doc.line(4)
    doc.row([(MARGIN, 370, "Description", "left"), (435, 110, "Amount", "right")], bold=True)
    doc.rule()
    for description, amount in lines:
        doc.row([(MARGIN, 370, description, "left"), (435, 110, amount, "right")])
    doc.rule()
    doc.row([(300, 130, "Total", "left"), (435, 110, total, "right")], bold=True)
    doc.line(10)
    doc.text(MARGIN, footer, size=10, bold=True)
    return doc.render()
