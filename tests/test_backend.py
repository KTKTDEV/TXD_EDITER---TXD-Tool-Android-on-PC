from __future__ import annotations

from PIL import Image

from mobile_textdb.models import TextureBlock

from mobile_txd_studio.backend import (
    FriendlyCityBackend,
    _build_import_block,
    decode_texture_image,
    parse_toc,
    read_block_exact,
    rle_decompress_exact,
    rle_segment_size,
)
from mobile_textdb.import_modes import TextureImportMode
from mobile_txd_studio.validator import validate_database


def test_list_preview_and_validate(sample_database):
    backend = FriendlyCityBackend()
    report = validate_database(sample_database)
    textures = backend.list_textures(sample_database)
    image = backend.export_image(sample_database, "test_texture")

    assert report.is_valid
    assert report.texture_count == 1
    assert report.affiliate_count == 1
    assert [texture.name for texture in textures] == ["test_texture"]
    assert image.size == (8, 8)


def test_replace_preserves_unknown_properties_and_rebuilds_toc(sample_database):
    backend = FriendlyCityBackend()
    replacement = Image.new("RGBA", (6, 10), (20, 180, 240, 255))

    result = backend.replace_texture(
        sample_database,
        "test_texture",
        replacement,
        import_mode="inherit",
    )

    report = validate_database(sample_database)
    line = sample_database.txt_path.read_text(encoding="utf-8").splitlines()[1]
    stated_size, offsets = parse_toc(sample_database.toc_path)
    block, record_end = read_block_exact(
        sample_database.dat_path.read_bytes(), offsets[0]
    )

    assert report.is_valid
    assert result.width == 8
    assert result.height == 16
    assert "camnorm=1" in line
    assert "forcez=1" in line
    assert "noalphatest=1" in line
    assert offsets == [0, -1]
    assert stated_size == sample_database.dat_path.stat().st_size
    assert record_end == stated_size
    assert block.no_mip is True


def test_add_texture_appends_manifest_dat_and_toc(sample_database):
    backend = FriendlyCityBackend()
    source = Image.new("RGBA", (12, 7), (30, 80, 220, 180))

    result = backend.add_texture(
        sample_database,
        "new_texture",
        source,
        import_mode="with_alpha",
    )

    report = validate_database(sample_database)
    _, offsets = parse_toc(sample_database.toc_path)
    names = [texture.name for texture in backend.list_textures(sample_database)]
    exported = backend.export_image(sample_database, "new_texture")

    assert report.is_valid
    assert report.texture_count == 2
    assert names == ["test_texture", "new_texture"]
    assert offsets[0] == 0
    assert offsets[1] == -1
    assert offsets[2] > 0
    assert result.width == 16
    assert result.height == 8
    assert exported.size == (16, 8)


def test_add_rejects_case_insensitive_duplicate(sample_database):
    backend = FriendlyCityBackend()

    try:
        backend.add_texture(
            sample_database,
            "TEST_TEXTURE",
            Image.new("RGBA", (8, 8)),
        )
    except ValueError as exc:
        assert "already exists" in str(exc)
    else:
        raise AssertionError("duplicate texture name was accepted")


def test_delete_compacts_database_and_removes_affiliates(sample_database):
    backend = FriendlyCityBackend()
    backend.add_texture(
        sample_database,
        "keep_texture",
        Image.new("RGBA", (8, 8), (20, 200, 90, 255)),
        import_mode="without_alpha",
    )

    removed = backend.delete_texture(sample_database, "TEST_TEXTURE")

    report = validate_database(sample_database)
    stated_size, offsets = parse_toc(sample_database.toc_path)
    names = [texture.name for texture in backend.list_textures(sample_database)]

    assert removed == ["test_alias", "test_texture"]
    assert report.is_valid
    assert report.texture_count == 1
    assert report.affiliate_count == 0
    assert names == ["keep_texture"]
    assert offsets == [0]
    assert stated_size == sample_database.dat_path.stat().st_size


def test_add_rebuilds_supported_sequential_tmb(sample_database):
    backend = FriendlyCityBackend()
    sample_database.tmb_path.write_bytes(sample_database.dat_path.read_bytes())

    backend.add_texture(
        sample_database,
        "new_texture",
        Image.new("RGBA", (8, 8), (120, 40, 210, 255)),
    )

    raw = sample_database.tmb_path.read_bytes()
    first, cursor = read_block_exact(raw, 0)
    second, end = read_block_exact(raw, cursor)

    assert first.width == 8
    assert second.width == 8
    assert second.height == 8
    assert end == len(raw)


def test_batch_rename_updates_hash_manifest_and_affiliate(sample_database):
    backend = FriendlyCityBackend()
    backend.add_texture(
        sample_database,
        "second_texture",
        Image.new("RGBA", (8, 8), (70, 110, 230, 255)),
    )

    renamed = backend.rename_textures(
        sample_database,
        {
            "test_texture": "Ex_01",
            "second_texture": "Ex_02",
        },
    )

    report = validate_database(sample_database)
    names = [texture.name for texture in backend.list_textures(sample_database)]
    text = sample_database.txt_path.read_text(encoding="utf-8")
    first_entry, first_block = backend.read_texture(sample_database, "Ex_01")

    assert renamed == {
        "test_texture": "Ex_01",
        "second_texture": "Ex_02",
    }
    assert report.is_valid
    assert names == ["Ex_01", "Ex_02"]
    assert '"test_alias" "affiliate=Ex_01"' in text
    assert first_entry.name == "Ex_01"
    assert first_block.hash != 0


def test_batch_rename_rejects_collision(sample_database):
    backend = FriendlyCityBackend()

    try:
        backend.rename_textures(sample_database, {"test_texture": "test_alias"})
    except ValueError as exc:
        assert "ซ้ำ" in str(exc)
    else:
        raise AssertionError("rename collision was accepted")


def test_rename_ignores_unrelated_legacy_case_alias(sample_database):
    text = sample_database.txt_path.read_text(encoding="utf-8")
    sample_database.txt_path.write_text(
        text.replace(
            '"test_alias" "affiliate=test_texture"',
            '"TEST_TEXTURE" "affiliate=test_texture"',
        ),
        encoding="utf-8",
    )

    renamed = FriendlyCityBackend().rename_textures(
        sample_database,
        {"test_texture": "Ex_01"},
    )

    assert renamed == {"test_texture": "Ex_01"}
    assert "affiliate=Ex_01" in sample_database.txt_path.read_text(encoding="utf-8")


def test_mobile_rgba4444_rle_preview():
    # Two packed pixels: red/opaque and blue/half-alpha, repeated twice.
    packed = bytes((0x0F, 0xF0, 0xF8, 0x00))
    marker = 0x7E
    payload = bytes((marker, 2)) + packed
    block = TextureBlock(
        hash=0,
        encoding=0x8033,
        width=2,
        height=2,
        no_mip=True,
        payload=payload,
        rle_indicator=marker,
    )

    image = decode_texture_image(block)

    assert rle_segment_size(0x8033) == 4
    assert rle_decompress_exact(payload, 4, marker) == packed * 2
    assert image.getpixel((0, 0)) == (255, 0, 0, 255)
    assert image.getpixel((1, 0)) == (0, 0, 255, 136)
    assert image.getpixel((0, 1)) == (255, 0, 0, 255)


def test_mobile_rgb565_and_rgba8888_preview():
    rgb565 = TextureBlock(
        hash=0,
        encoding=0x8363,
        width=1,
        height=1,
        no_mip=True,
        payload=bytes((0xE0, 0x07)),
        rle_indicator=0,
    )
    rgba8888 = TextureBlock(
        hash=0,
        encoding=0x1401,
        width=1,
        height=1,
        no_mip=True,
        payload=bytes((12, 34, 56, 78)),
        rle_indicator=0,
    )

    assert decode_texture_image(rgb565).getpixel((0, 0)) == (0, 255, 0, 255)
    assert decode_texture_image(rgba8888).getpixel((0, 0)) == (12, 34, 56, 78)


def test_rgba8888_allows_truncated_transparent_tail():
    block = TextureBlock(
        hash=0,
        encoding=0x1401,
        width=2,
        height=2,
        no_mip=True,
        payload=bytes((255, 0, 0, 255)) * 3,
        rle_indicator=0,
    )

    image = decode_texture_image(block)

    assert image.getpixel((0, 0)) == (255, 0, 0, 255)
    assert image.getpixel((1, 1)) == (0, 0, 0, 0)


def test_rgba8888_rejects_large_truncation():
    block = TextureBlock(
        hash=0,
        encoding=0x1401,
        width=2,
        height=3,
        no_mip=True,
        payload=bytes((255, 0, 0, 255)) * 2,
        rle_indicator=0,
    )

    try:
        decode_texture_image(block)
    except ValueError as exc:
        assert "ไม่ครบ" in str(exc)
    else:
        raise AssertionError("large RGBA8888 truncation was accepted")


def test_dxt_preview_does_not_swap_red_and_blue():
    source = Image.new("RGBA", (8, 8), (240, 20, 10, 255))
    block = _build_import_block(
        source,
        "color_test",
        TextureImportMode.WITHOUT_ALPHA,
    )

    red, green, blue, alpha = decode_texture_image(block).getpixel((0, 0))

    assert red > blue
    assert red > 180
    assert green < 60
    assert alpha == 255


def test_uncompressed_with_alpha_is_real_rgba4444():
    source = Image.new("RGBA", (1, 1), (240, 32, 16, 128))
    block = _build_import_block(
        source,
        "rgba4444_test",
        TextureImportMode.UNCOMPRESSED_WITH_ALPHA,
    )

    assert block.encoding == 0x8033
    assert len(block.payload) == 2
    assert decode_texture_image(block).getpixel((0, 0)) == (255, 34, 17, 136)
