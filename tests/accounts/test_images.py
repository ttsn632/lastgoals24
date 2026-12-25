"""Slip photos: small upright JPEG in memory, no metadata, nothing on disk."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from backend.accounts.images import MAX_EDGE, ImageError, prepare_photo


def encode(image: Image.Image, kind: str, **options: object) -> bytes:
    out = BytesIO()
    image.save(out, kind, **options)
    return out.getvalue()


def result(data: bytes) -> Image.Image:
    image = Image.open(BytesIO(prepare_photo(data)))
    assert image.format == "JPEG" and image.mode == "RGB"
    return image


def test_large_photos_are_turned_upright_shrunk_and_stripped() -> None:
    photo = Image.new("RGB", (4000, 3000), "white")
    exif = Image.Exif()
    exif[0x0112] = 6  # taken in portrait
    exif[0x010F] = "SecretPhone"
    exif.get_ifd(0x8825)[1] = "N"  # GPS
    data = encode(photo, "JPEG", exif=exif)
    assert b"SecretPhone" in data
    image = result(data)
    assert image.size == (1500, MAX_EDGE)
    assert not image.getexif()
    assert b"SecretPhone" not in prepare_photo(data)


def test_iphone_photos_become_jpeg() -> None:
    heic = Path(__file__).parents[1] / "fixtures" / "photo.heic"
    assert result(heic.read_bytes()).size == (120, 80)


def test_small_images_are_not_blown_up() -> None:
    assert result(encode(Image.new("L", (300, 200)), "PNG")).size == (300, 200)


def test_transparent_screenshots_get_a_white_background() -> None:
    image = result(encode(Image.new("RGBA", (50, 50), (0, 0, 0, 0)), "PNG"))
    assert min(image.getpixel((25, 25))) > 250  # type: ignore[type-var, arg-type]


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"%PDF-1.7 no image",
        encode(Image.new("RGB", (9, 9)), "GIF"),
        encode(Image.effect_noise((200, 200), 50).convert("RGB"), "JPEG")[:2000],
        encode(Image.new("1", (6000, 5000)), "PNG"),  # tiny file, 30 megapixels
    ],
    ids=["empty", "pdf", "gif", "cut off", "too many pixels"],
)
def test_everything_else_is_refused(data: bytes) -> None:
    with pytest.raises(ImageError):
        prepare_photo(data)
