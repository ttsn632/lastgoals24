"""Slip photos: small upright JPEG in memory, no metadata, nothing on disk."""

from __future__ import annotations

import struct
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image
from PIL.JpegImagePlugin import JpegImageFile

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


def with_a_scan_per_colour(size: tuple[int, int]) -> bytes:
    """A baseline JPEG that stores its three colours one after the other."""
    grey = encode(Image.new("L", size, 200), "JPEG")
    frame, scan = grey.index(b"\xff\xc0"), grey.index(b"\xff\xda")
    after_frame = frame + 2 + int.from_bytes(grey[frame + 2 : frame + 4])
    colours = b"".join(bytes([number, 0x11, 0]) for number in (1, 2, 3))
    new_frame = b"\xff\xc0" + struct.pack(">HBHHB", 17, 8, size[1], size[0], 3) + colours
    pixels = grey[scan + 10 : -2]
    scans = b"".join(
        b"\xff\xda" + struct.pack(">HBBBBBB", 8, 1, number, 0, 0, 63, 0) + pixels
        for number in (1, 2, 3)
    )
    return grey[:frame] + new_frame + grey[after_frame:scan] + scans + b"\xff\xd9"


def test_only_jpegs_with_a_single_scan_may_have_many_pixels() -> None:
    """All others are held in memory at full size while decoding."""
    large = Image.new("L", (6000, 5000))
    assert result(encode(large, "JPEG")).size == (MAX_EDGE, 1667)
    colour = Image.new("RGB", (6000, 5000))
    assert result(encode(colour, "JPEG")).size == (MAX_EDGE, 1667)
    second = Image.new("RGB", (60, 50))
    assert result(encode(colour, "MPO", save_all=True, append_images=[second])).width == MAX_EDGE
    for data in (encode(large, "JPEG", progressive=True), with_a_scan_per_colour((6000, 5000))):
        with pytest.raises(ImageError, match="zu viele Pixel"):
            prepare_photo(data)
    assert result(encode(Image.new("L", (600, 500)), "JPEG", progressive=True)).size == (600, 500)
    assert result(with_a_scan_per_colour((600, 500))).size == (600, 500)


@pytest.mark.parametrize("size", [(9000, 3100), (3100, 9000), (30000, 900)])
def test_long_photos_are_decoded_at_a_reduced_size_too(
    size: tuple[int, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    data = encode(Image.new("L", size), "JPEG")
    decoded = []
    load = JpegImageFile.load

    def spy(image: JpegImageFile) -> object:
        decoded.append(image.size)
        return load(image)

    monkeypatch.setattr(JpegImageFile, "load", spy)
    assert max(result(data).size) == MAX_EDGE
    assert decoded
    assert max(max(edges) for edges in decoded) <= max(size) / 4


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
