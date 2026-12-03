"""The server's side of an image upload (the second barrier: the browser already shrinks the photo, but is never trusted).

A photo is accepted up to MAX_INPUT_BYTES, copied in chunks to a temporary file, checked by its first bytes, opened with Pillow under a
pixel limit, turned the way the camera meant (EXIF orientation), shrunk to the size of the place it goes to, and saved again as WebP
WITHOUT any metadata (a phone photo carries the place where it was taken). What is stored is always the new file, never the one sent.

Memory (the host has 512 MB): at most MAX_AT_ONCE photos are processed at the same time, a JPEG is decoded already reduced, and the
request body of an upload route is cut off at the limit before it is read further (UploadBodyLimit).
"""
import base64
import io
import os
import re
import tempfile
import threading

from fastapi import HTTPException
from PIL import Image, ImageCms, ImageOps, UnidentifiedImageError, features

MB = 1024 * 1024
MAX_INPUT_BYTES = 15 * MB
MAX_PIXELS = 60_000_000                    # a 48 / 50 MP phone photo passes; 20000 x 20000 does not
CEILING_BYTES = int(1.5 * MB)               # no stored image is heavier than this
MAX_GIF_BYTES = 2 * MB                      # an animated GIF is kept as it is, so only a small one
CHUNK = 256 * 1024
MAX_AT_ONCE = 2
BUSY_WAIT_SECONDS = 20
# where the image goes -> (longest side in pixels, target weight in bytes)
SLOTS = {"background": (2560, 900 * 1024), "card": (1200, 400 * 1024), "logo": (800, 200 * 1024), "avatar": (800, 200 * 1024)}
# smaller copies for phones and tablets (srcset), only for the big places, never bigger than the image itself
VARIANT_SLOTS = ("background", "card")
VARIANT_WIDTHS = (640, 1024, 1600, 2560)
MIN_SIDE = 640
LQIP_MAX = 480                              # characters of the data: preview (the landing content allows 500 per address)
QUALITIES = (84, 80, 74, 68, 62, 56)
FORMATS = {"JPEG", "PNG", "WEBP", "GIF"}

_slots_free = threading.BoundedSemaphore(MAX_AT_ONCE)
Image.MAX_IMAGE_PIXELS = MAX_PIXELS         # Pillow's own guard against "decompression bombs" (we also check before decoding)

MESSAGES = {
    "too_large": "La imagen supera 15 MB. / The image is over 15 MB.",
    "unsupported_format": "Formato no admitido (usa JPG, PNG o WebP). / Unsupported format (use JPG, PNG or WebP).",
    "broken_image": "No se pudo leer la imagen. / The image could not be read.",
    "too_many_pixels": "La imagen tiene demasiada resolución. / The resolution of the image is too high.",
    "animated_gif": "El GIF animado es demasiado grande (máx. 2 MB). / The animated GIF is too large (max 2 MB).",
    "busy": "El servidor está ocupado, inténtalo en unos segundos. / The server is busy, try again in a few seconds.",
}


def refuse(status, code, headers=None):
    return HTTPException(status_code=status, detail={"code": code, "message": MESSAGES[code]}, headers=headers)


class UploadBodyLimit:
    """ASGI middleware: the body of an upload route is refused with 413 as soon as it passes the limit, from the Content-Length header or,
    without it, while it arrives. FastAPI reads a form BEFORE it checks who is asking, so without this anybody could send gigabytes."""

    def __init__(self, app, paths, max_bytes=MAX_INPUT_BYTES + 64 * 1024):          # a little extra for the multipart envelope
        self.app, self.max_bytes = app, max_bytes
        self.paths = [re.compile(path) for path in paths]                                # whole-path patterns

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") != "POST" or not any(p.fullmatch(scope.get("path", "")) for p in self.paths):
            return await self.app(scope, receive, send)
        declared = dict(scope.get("headers") or []).get(b"content-length", b"0")
        received = 0

        async def limited():
            nonlocal received
            if declared.isdigit() and int(declared) > self.max_bytes:
                raise refuse(413, "too_large")                       # raised inside the app: the answer keeps the CORS headers
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise refuse(413, "too_large")
            return message

        return await self.app(scope, limited, send)


async def to_temporary_file(upload, max_bytes=MAX_INPUT_BYTES):
    """Copies an UploadFile to a temporary file in chunks (413 as soon as it passes the limit). The caller removes the file."""
    handle, path = tempfile.mkstemp(prefix="upload-", suffix=".img")
    total = 0
    try:
        with os.fdopen(handle, "wb") as output:
            while True:
                chunk = await upload.read(CHUNK)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise refuse(413, "too_large")
                output.write(chunk)
        if not total:
            raise refuse(400, "broken_image")
        return path
    except BaseException:
        remove(path)
        raise


def remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def sniff(head):
    """The format the first bytes say, or None. The name and the Content-Type sent are never trusted."""
    if head.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "WEBP"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "GIF"
    return None


def _to_srgb(image):
    """A photo with its own colour profile (iPhones use a wider one) is converted to sRGB before the profile is dropped."""
    profile = image.info.get("icc_profile")
    if not profile or image.mode not in ("RGB", "RGBA"):
        return image
    try:
        return ImageCms.profileToProfile(image, ImageCms.ImageCmsProfile(io.BytesIO(profile)), ImageCms.createProfile("sRGB"))
    except (ImageCms.PyCMSError, OSError, ValueError):
        return image


def _encode(image, quality):
    output = io.BytesIO()
    if features.check("webp"):
        image.save(output, "WEBP", quality=quality, method=4)           # no exif=, icc_profile= or xmp=: nothing of the original goes along
        return output.getvalue(), ".webp"
    flat = Image.new("RGB", image.size, (0, 0, 0))
    flat.paste(image, mask=image.getchannel("A") if image.mode == "RGBA" else None)
    flat.save(output, "JPEG", quality=quality, optimize=True, progressive=True)
    return output.getvalue(), ".jpg"


def _shrink(path, side, target, slot):
    with Image.open(path) as original:
        if original.format == "JPEG":
            original.draft("RGB", (side, side))                # decoded already reduced: far less memory for a big photo
        image = ImageOps.exif_transpose(original)
        transparent = image.mode in ("RGBA", "LA", "PA") or (image.mode == "P" and "transparency" in image.info)
        if image.mode not in ("RGB", "RGBA") or transparent and image.mode != "RGBA":
            profile = image.info.get("icc_profile") if image.mode == "RGB" else None
            image = image.convert("RGBA" if transparent else "RGB")
            if profile:
                image.info["icc_profile"] = profile
        image.thumbnail((side, side), Image.Resampling.LANCZOS)          # never makes an image bigger
        image = _to_srgb(image)
        while True:
            for index, quality in enumerate(QUALITIES):
                data, extension = _encode(image, quality)
                if len(data) <= target:
                    return _result(image, data, extension, quality, slot)
                # far too heavy even at the best quality: a smaller picture straight away instead of trying every quality (much faster)
                if index == 0 and len(data) > target * 2.5 and max(image.size) > MIN_SIDE:
                    break
            else:
                if len(data) <= CEILING_BYTES or max(image.size) <= MIN_SIDE:
                    return _result(image, data, extension, quality, slot)
            factor = max(0.5, min(0.85, (target * 1.1 / len(data)) ** 0.5))
            image = image.resize((max(1, int(image.width * factor)), max(1, int(image.height * factor))), Image.Resampling.LANCZOS)


def _color(image):
    """The average colour of the picture, "#rrggbb": painted while the image loads (and used to estimate the contrast of the text)."""
    pixel = image.convert("RGB").resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
    return "#{:02x}{:02x}{:02x}".format(*pixel)


def _lqip(image):
    """A tiny blurred preview as a data: address (under LQIP_MAX characters), shown until the real image arrives. None if it does not fit."""
    if not features.check("webp"):
        return None
    small = image.copy()
    for side, quality in ((24, 40), (16, 30), (12, 20)):
        small.thumbnail((side, side), Image.Resampling.LANCZOS)
        output = io.BytesIO()
        small.save(output, "WEBP", quality=quality)
        text = "data:image/webp;base64," + base64.b64encode(output.getvalue()).decode("ascii")
        if len(text) <= LQIP_MAX:
            return text
    return None


def _result(image, data, extension, quality, slot):
    """What is stored: the image, its smaller copies for phones (only for the big places, never bigger than the image), its colour and
    preview."""
    variants = []
    if slot in VARIANT_SLOTS and extension == ".webp":
        for width in VARIANT_WIDTHS:
            if width >= image.width:
                break
            copy = image.resize((width, max(1, round(image.height * width / image.width))), Image.Resampling.LANCZOS)
            variants.append((width, _encode(copy, quality)[0]))
    opaque = image.mode != "RGBA"                    # a transparent image gets no colour or preview behind it (they would show through)
    return {"data": data, "extension": extension, "size": image.size, "variants": variants,
            "color": _color(image) if opaque else None, "lqip": _lqip(image) if opaque else None}


def process(path, slot):
    """{data, extension, size, variants [(width, data)], color, lqip} of the image to store. Raises 400 / 415 for what is not usable."""
    side, target = SLOTS.get(slot, SLOTS["card"])
    with open(path, "rb") as handle:
        kind = sniff(handle.read(12))
    if kind not in FORMATS:
        raise refuse(415, "unsupported_format")
    try:
        with Image.open(path) as probe:                      # reads only the header: the size is known before any decoding
            if probe.format != kind:
                raise refuse(415, "unsupported_format")
            if probe.width * probe.height > MAX_PIXELS:
                raise refuse(400, "too_many_pixels")
            animated = getattr(probe, "is_animated", False)
            size = probe.size
            probe.verify()                                   # integrity of the file
        if kind == "GIF" and animated:
            if os.path.getsize(path) > MAX_GIF_BYTES:
                raise refuse(400, "animated_gif")
            with open(path, "rb") as handle:
                return {"data": handle.read(), "extension": ".gif", "size": size, "variants": [], "color": None, "lqip": None}
        return _shrink(path, side, target, slot)
    except HTTPException:
        raise
    except Image.DecompressionBombError:
        raise refuse(400, "too_many_pixels") from None
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
        raise refuse(400, "broken_image") from None


def process_in_turn(path, slot):
    """process(), at most MAX_AT_ONCE at a time (call it in a thread). If no turn comes in BUSY_WAIT_SECONDS: 503 with Retry-After."""
    if not _slots_free.acquire(timeout=BUSY_WAIT_SECONDS):
        raise refuse(503, "busy", {"Retry-After": "5"})
    try:
        return process(path, slot)
    finally:
        _slots_free.release()
