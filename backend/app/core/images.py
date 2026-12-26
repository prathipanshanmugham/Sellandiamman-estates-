"""Photos: turned upright, cleaned of hidden data (phones store the exact place a photo was taken) and kept in a few
sizes, so a phone downloads a small file and not the 10 MB original."""
import asyncio
import io

from fastapi import HTTPException
from PIL import Image, ImageOps

from app.core.config import UPLOAD_DIR, logger

WIDTHS = (480, 960, 1600)  # website sizes (WebP)
SHARE = "share"  # 1200 px JPEG for link previews and PDFs, which cannot all read WebP
LONGEST = 3000  # the stored photo
Image.MAX_IMAGE_PIXELS = 120_000_000
_busy = asyncio.Semaphore(2)


def _open(data):
    im = Image.open(io.BytesIO(data))
    if im.format == "JPEG":
        im.draft("RGB", (LONGEST, LONGEST))  # reads a very large photo at a reduced size: far less memory
    return ImageOps.exif_transpose(im)


def _clean(data, ctype):
    im = _open(data)
    im.thumbnail((LONGEST, LONGEST), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    if ctype == "image/jpeg":
        im.convert("RGB").save(out, "JPEG", quality=88, optimize=False, progressive=True, icc_profile=im.info.get("icc_profile"))
    elif ctype == "image/png":
        im.save(out, "PNG")
    else:
        im.save(out, "WEBP", quality=86)
    return out.getvalue()


async def clean_photo(data, ctype):
    """The photo without its hidden data. A file that only looks like a photo is refused."""
    async with _busy:
        try:
            return await asyncio.to_thread(_clean, data, ctype)
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            raise HTTPException(422, "That photo could not be read. Please try another one.")


def _make(source, target, size):
    im = _open(source.read_bytes())
    if size == SHARE:
        im.thumbnail((1200, 1200), Image.Resampling.LANCZOS)
        im.convert("RGB").save(target, "JPEG", quality=84, progressive=True)
    else:
        if im.width > size:
            im = im.resize((size, max(1, round(im.height * size / im.width))), Image.Resampling.LANCZOS)
        im.convert("RGBA" if im.mode in ("P", "LA", "RGBA") else "RGB").save(target, "WEBP", quality=80, method=4)


async def sized(stored_name, size):
    """(path, content type) of a photo in one of the sizes; made the first time it is asked for."""
    source = UPLOAD_DIR / stored_name
    target = UPLOAD_DIR / f"{stored_name}.{size}"
    if not target.exists():
        async with _busy:
            if not target.exists():
                part = target.with_suffix(".part")
                try:
                    await asyncio.to_thread(_make, source, part, size)
                    part.replace(target)
                except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                    logger.warning("Photo %s could not be resized", stored_name)
                    return source, None
    return target, "image/jpeg" if size == SHARE else "image/webp"


def pick_width(wanted):
    """The smallest size that is wide enough."""
    return next((w for w in WIDTHS if w >= wanted), WIDTHS[-1])
