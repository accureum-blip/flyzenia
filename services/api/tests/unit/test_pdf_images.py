"""Logos on PDFs: decoding, flattening onto white, shrinking, and embedding as an image XObject."""

import io
import zlib

import PIL.Image

from app.core.images import pdf_image
from app.core.pdf import Document


def png(size: tuple[int, int], mode: str = "RGBA", color: tuple[int, ...] = (200, 0, 0, 0)) -> bytes:
    buf = io.BytesIO()
    PIL.Image.new(mode, size, color).save(buf, "PNG")
    return buf.getvalue()


def test_logo_is_flattened_on_white_and_shrunk():
    img = pdf_image(png((1200, 300)))
    assert img is not None and (img.width, img.height) == (600, 150)
    raw = zlib.decompress(img.rgb_zlib)
    assert len(raw) == 600 * 150 * 3 and raw[:3] == b"\xff\xff\xff"   # transparent -> white
    solid = pdf_image(png((40, 20), "RGB", (10, 20, 30)))
    assert solid is not None and zlib.decompress(solid.rgb_zlib)[:3] == bytes([10, 20, 30])
    jpeg = io.BytesIO()
    PIL.Image.new("RGB", (50, 50), (0, 128, 0)).save(jpeg, "JPEG")
    assert pdf_image(jpeg.getvalue()) is not None


def test_unreadable_or_huge_images_mean_no_logo():
    assert pdf_image(b"<svg/>") is None
    assert pdf_image(b"\x89PNG\r\n\x1a\n" + b"\0" * 40) is None
    assert pdf_image(png((5000, 4000), "L", (0,))) is None


def test_image_is_embedded_once_and_drawn_on_each_page():
    img = pdf_image(png((300, 100), "RGB", (0, 0, 255)))
    assert img is not None
    doc = Document("Logo test")
    used = doc.image(img, 50, 800, max_w=160, max_h=44)
    assert round(used, 2) == round(min(160 / 300, 44 / 100) * 100, 2)
    doc.new_page()
    doc.image(img, 50, 800, max_w=160, max_h=44)
    pdf = doc.render()
    assert pdf.count(b"/Subtype /Image") == 1 and pdf.count(b"/XObject << /Im0") == 2
    assert pdf.count(b"/Im0 Do") == 2
    # Without an image the resources stay as before.
    assert b"/XObject" not in Document("Plain").render()
