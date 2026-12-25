"""Slip photos: checked and shrunk in memory. Nothing is ever written to disk.

Large phone photos are the biggest memory user of the whole server, so the pixel count
is checked before decoding and only one photo is decoded at a time (see `routes.py`).
"""

from __future__ import annotations

from io import BytesIO

import pi_heif
from PIL import Image, ImageOps
from PIL.JpegImagePlugin import JpegImageFile

MAX_BYTES = 8 * 1024 * 1024
MAX_EDGE = 2000
"""Small print stays readable; larger images only cost more."""
MAX_PIXELS = 25_000_000
"""At most this many are held in memory while decoding (25 MP = 100 MB, Pillow
uses 4 bytes per pixel)."""
MAX_JPEG_PIXELS = 220_000_000
"""For JPEGs with a single scan, as cameras write them. The longer edge decides how much
smaller they are decoded (up to 8 times), so even 200 MP phones stay below `MAX_PIXELS`."""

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
            if (
                isinstance(image, JpegImageFile)
                and image.width * image.height <= MAX_JPEG_PIXELS
                and _has_single_scan(data)
            ):
                scale = MAX_EDGE / max(image.size)
                wanted = (max(1, int(image.width * scale)), max(1, int(image.height * scale)))
                image.draft("RGB", wanted)  # from here on, `image.size` is the decoded size
            if image.width * image.height > MAX_PIXELS:
                raise ImageError("Das Bild hat zu viele Pixel. Bitte nimm ein kleineres.")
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


def _has_single_scan(data: bytes) -> bool:
    """True if a JPEG needs little memory to decode, whatever its size.

    Progressive ones, and those with a scan per colour, are decoded in several passes, for
    which the decoder keeps the whole image at full size.
    """
    with JpegImageFile(BytesIO(data)) as jpeg:
        assert jpeg.fp is not None  # read up to the end of the first scan header
        length = 6 + 2 * jpeg.layers
        header = b"\xff\xda" + length.to_bytes(2) + bytes([jpeg.layers])
        interleaved = data.startswith(header, max(0, jpeg.fp.tell() - length - 2))
        return interleaved and "progressive" not in jpeg.info
