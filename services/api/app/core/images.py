"""Brand logos for PDFs: decode a PNG, JPEG or WebP once, flatten transparency onto white, shrink it, and keep it
in Redis by its storage path (logo paths are unique per upload, so a cached logo never goes stale)."""

import base64
import io
import json
import zlib

import httpx
import PIL.Image
from PIL import ImageOps
from redis.asyncio import Redis

from app.core.logging import get_logger
from app.core.pdf import Image

log = get_logger(__name__)
MAX_PIXELS = 4000 * 4000      # logos are at most 1 MB; refuse anything that decompresses to more than this
MAX_SIDE = (600, 200)         # enough for ~150 x 50 pt printed sharply
CACHE_SECONDS = 7 * 86400


def pdf_image(data: bytes) -> Image | None:
    """Decoded, white-backed, shrunk RGB; None if the bytes are not an image Pillow can read safely."""
    try:
        with PIL.Image.open(io.BytesIO(data)) as raw:
            if raw.width * raw.height > MAX_PIXELS:
                return None
            img = ImageOps.exif_transpose(raw).convert("RGBA")
    except Exception:
        return None
    img.thumbnail(MAX_SIDE)
    flat = PIL.Image.new("RGB", img.size, (255, 255, 255))
    flat.paste(img, mask=img.getchannel("A"))
    return Image(width=flat.width, height=flat.height, rgb_zlib=zlib.compress(flat.tobytes(), 9))


async def logo_for_pdf(redis: Redis | None, path: str | None, url: str | None) -> Image | None:
    """The brand's logo from public storage, ready for app.core.pdf; None when there is none or it can't be read."""
    if not path or not url:
        return None
    key = f"pdflogo:{path}"
    if redis is not None:
        cached = await redis.get(key)
        if cached:
            d = json.loads(cached)
            if not d:
                return None
            return Image(width=d["w"], height=d["h"], rgb_zlib=base64.b64decode(d["z"]))
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            res = await client.get(url)
        data = res.content if res.status_code == 200 and len(res.content) <= 2_000_000 else b""
    except httpx.HTTPError:
        log.warning("logo_fetch_failed", path=path)
        return None   # try again next time
    img = pdf_image(data) if data else None
    if redis is not None:
        value = {"w": img.width, "h": img.height, "z": base64.b64encode(img.rgb_zlib).decode()} if img else {}
        await redis.set(key, json.dumps(value), ex=CACHE_SECONDS if img else 3600)
    return img
