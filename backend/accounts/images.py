"""Slip photos: checked and shrunk in memory. Nothing is ever written to disk.

Large phone photos are the biggest memory user of the whole server, so the pixel count
is checked before decoding and only one photo is decoded at a time (see `routes.py`).
"""

from __future__ import annotations

from io import BytesIO

import pi_heif
from PIL import Image, ImageOps

MAX_BYTES = 8 * 1024 * 1024
MAX_EDGE = 2000
"""Small print stays readable; larger images only cost more."""
MAX_PIXELS = 25_000_000
"""For PNG and HEIC, which are decoded at full size (25 MP = 75 MB)."""
MAX_JPEG_PIXELS = 220_000_000
"""JPEG is decoded at a reduced size right away, so even 200 MP phones are fine."""

Image.MAX_IMAGE_PIXELS = MAX_JPEG_PIXELS  # Pillow's own guard would refuse those
pi_heif.register_heif_opener()


class ImageError(ValueError):
    """The upload cannot be used. The message is shown to the user."""


def prepare_photo(data: bytes) -> bytes:
    """Turn an uploaded JPEG, PNG or HEIC into a small upright JPEG without metadata.

    Raises:
        ImageError: if it is no such image, or too large.
    """
    try:
        with Image.open(BytesIO(data), formats=("JPEG", "PNG", "HEIF")) as image:
            is_jpeg = image.format in ("JPEG", "MPO")
            if image.width * image.height > (MAX_JPEG_PIXELS if is_jpeg else MAX_PIXELS):
                raise ImageError("Das Bild hat zu viele Pixel. Bitte nimm ein kleineres.")
            if is_jpeg:
                image.draft("RGB", (MAX_EDGE, MAX_EDGE))
            photo: Image.Image = image
            photo.thumbnail((MAX_EDGE, MAX_EDGE))
            photo = ImageOps.exif_transpose(photo)
            if photo.mode in ("RGBA", "LA", "P"):
                photo = photo.convert("RGBA")
                paper = Image.new("RGBA", photo.size, "white")
                photo = Image.alpha_composite(paper, photo)
            result = BytesIO()
            photo.convert("RGB").save(result, "JPEG", quality=85)
    except ImageError:
        raise
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
        raise ImageError(
            "Das Bild konnte nicht gelesen werden. Erlaubt sind JPEG, PNG und HEIC."
        ) from error
    return result.getvalue()
