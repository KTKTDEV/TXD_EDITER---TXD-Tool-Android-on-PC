from __future__ import annotations

import struct
import zlib

import pytest
from PIL import Image

from mobile_txd_studio.image_import import normalize_source_image
from mobile_txd_studio.txd_import import load_txd_compatible


def _empty_txd() -> bytes:
    version = 0x1803FFFF
    body = struct.pack("<IIIHH", 0x0001, 4, version, 0, 1)
    return struct.pack("<III", 0x0016, len(body), version) + body


def test_magic_txd_z2hm_wrapper(tmp_path):
    plain = _empty_txd()
    wrapped = b"Z2HM" + struct.pack("<I", len(plain)) + zlib.compress(plain)
    path = tmp_path / "wrapped.txd"
    path.write_bytes(wrapped)

    assert load_txd_compatible(path) == []


def test_xrz_protection_has_actionable_error(tmp_path):
    path = tmp_path / "protected.txd"
    path.write_bytes(b"XR!Z" + struct.pack("<II", 128, 42) + b"\xAA" * 128)

    with pytest.raises(ValueError, match=r"XR!Z.*เข้ารหัส"):
        load_txd_compatible(path)


def test_jpeg_is_normalized_to_rgba(tmp_path):
    path = tmp_path / "source.jpg"
    Image.new("RGB", (5, 3), (220, 30, 10)).save(path, quality=100)

    with Image.open(path) as source:
        normalized = normalize_source_image(source)

    assert normalized.mode == "RGBA"
    assert normalized.size == (5, 3)
    red, green, blue, alpha = normalized.getpixel((2, 1))
    assert red > blue
    assert alpha == 255
