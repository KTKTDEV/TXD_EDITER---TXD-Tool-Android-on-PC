from __future__ import annotations

import re
import struct
from pathlib import Path
from typing import Iterable

from PIL import Image
import texture2ddecoder as t2d
from mobile_textdb.codec import (
    ENCODING_DXT1,
    ENCODING_DXT5,
    build_texture_block,
    crc_hex,
    decode_block_pixels,
    export_texture_png,
    hash_name,
    resize_to_po2,
)
from mobile_textdb.import_modes import (
    TextureImportMode,
    default_alphamode_for_mode,
    resolve_import_mode,
    txt_format_for_mode,
)
from mobile_textdb.models import AffiliateEntry, CatEntry, TextureBlock, TextureEntry
from mobile_textdb.txt import format_texture_line, load_txt

from mobile_txd_studio.domain import DatabaseVariant, TextureSummary
from mobile_txd_studio.image_import import normalize_source_image


ENCODING_NAMES = {
    0x83F0: "DXT1 / BC1",
    0x83F3: "DXT5 / BC3",
    0x8D64: "ETC1",
    0x8C01: "PVRTC",
    0x8C02: "PVRTC Alpha",
    0x8363: "RGB565",
    0x8033: "Mobile Raw Alpha",
    0x8034: "Mobile Raw",
    0x8050: "RGBA8888",
    0x1401: "RGBA8888 / Raw U8",
    0x190A: "Special Alpha",
}


def encoding_name(encoding: int) -> str:
    return ENCODING_NAMES.get(encoding, f"Unknown 0x{encoding:04X}")


def rle_segment_size(encoding: int) -> int:
    if encoding == ENCODING_DXT1:
        return 8
    if encoding == ENCODING_DXT5:
        return 16
    if encoding == 0x8D64:  # ETC1: one 4x4 block
        return 8
    if encoding in (0x1401, 0x8033, 0x8034, 0x8363):
        # TXDFucker's RLE implementation always groups at least four bytes.
        return 4
    return 4


def rle_decompress_exact(data: bytes, segment_size: int, indicator: int) -> bytes:
    if not indicator:
        return data
    out = bytearray()
    cursor = 0
    marker = indicator & 0xFF
    while cursor < len(data):
        first = data[cursor]
        cursor += 1
        if first == marker:
            if cursor + 1 + segment_size > len(data):
                raise ValueError("truncated RLE repeat segment")
            repeat = data[cursor]
            cursor += 1
            segment = data[cursor : cursor + segment_size]
            cursor += segment_size
            out.extend(segment * repeat)
        else:
            remaining = segment_size - 1
            if cursor + remaining > len(data):
                raise ValueError("truncated RLE literal segment")
            out.append(first)
            out.extend(data[cursor : cursor + remaining])
            cursor += remaining
    return bytes(out)


def _decode_packed_16(
    raw: bytes,
    width: int,
    height: int,
    encoding: int,
) -> Image.Image:
    need = width * height * 2
    if len(raw) < need:
        raise ValueError(
            f"ข้อมูล 0x{encoding:04X} ไม่ครบ: ต้องการ {need:,} แต่มี {len(raw):,} bytes"
        )

    pixels = bytearray(width * height * 4)
    output = 0
    for source in range(0, need, 2):
        value = raw[source] | (raw[source + 1] << 8)
        if encoding == 0x8033:  # GL_UNSIGNED_SHORT_4_4_4_4
            red = ((value >> 12) & 0xF) * 17
            green = ((value >> 8) & 0xF) * 17
            blue = ((value >> 4) & 0xF) * 17
            alpha = (value & 0xF) * 17
        elif encoding == 0x8034:  # GL_UNSIGNED_SHORT_5_5_5_1
            red = ((value >> 11) & 0x1F) * 255 // 31
            green = ((value >> 6) & 0x1F) * 255 // 31
            blue = ((value >> 1) & 0x1F) * 255 // 31
            alpha = 255 if value & 1 else 0
        else:  # GL_UNSIGNED_SHORT_5_6_5 (0x8363)
            red = ((value >> 11) & 0x1F) * 255 // 31
            green = ((value >> 5) & 0x3F) * 255 // 63
            blue = (value & 0x1F) * 255 // 31
            alpha = 255
        pixels[output : output + 4] = bytes((red, green, blue, alpha))
        output += 4
    return Image.frombytes("RGBA", (width, height), bytes(pixels))


def decode_texture_image(block: TextureBlock) -> Image.Image:
    """Decode the first mip level, including GTA mobile raw/ETC encodings."""
    raw = block.payload
    if block.rle_indicator:
        raw = rle_decompress_exact(
            raw,
            rle_segment_size(block.encoding),
            block.rle_indicator,
        )

    if block.encoding in (0x8033, 0x8034, 0x8363):
        return _decode_packed_16(raw, block.width, block.height, block.encoding)
    if block.encoding == 0x1401:  # GL_UNSIGNED_BYTE + RGBA
        need = block.width * block.height * 4
        if len(raw) < need:
            missing = need - len(raw)
            row_size = block.width * 4
            if missing % 4 or missing > row_size:
                raise ValueError(
                    f"ข้อมูล RGBA8888 ไม่ครบ: ต้องการ {need:,} แต่มี {len(raw):,} bytes"
                )
            # Stock 360x360 HUD records may omit part of the final transparent
            # row. The game treats the absent RGBA pixels as transparent black.
            raw += b"\x00" * missing
        return Image.frombytes("RGBA", (block.width, block.height), raw[:need])
    if block.encoding in (ENCODING_DXT1, ENCODING_DXT5):
        block_bytes = 16 if block.encoding == ENCODING_DXT5 else 8
        blocks_w = max(1, (block.width + 3) // 4)
        blocks_h = max(1, (block.height + 3) // 4)
        need = blocks_w * blocks_h * block_bytes
        if len(raw) < need:
            raise ValueError(
                f"ข้อมูล DXT ไม่ครบ: ต้องการ {need:,} แต่มี {len(raw):,} bytes"
            )
        pixels = (
            t2d.decode_bc3(raw[:need], block.width, block.height)
            if block.encoding == ENCODING_DXT5
            else t2d.decode_bc1(raw[:need], block.width, block.height)
        )
        return Image.frombytes(
            "RGBA", (block.width, block.height), pixels, "raw", "BGRA"
        )
    if block.encoding == 0x8D64:
        blocks_w = max(1, (block.width + 3) // 4)
        blocks_h = max(1, (block.height + 3) // 4)
        need = blocks_w * blocks_h * 8
        if len(raw) < need:
            raise ValueError(
                f"ข้อมูล ETC1 ไม่ครบ: ต้องการ {need:,} แต่มี {len(raw):,} bytes"
            )
        pixels = t2d.decode_etc1(raw[:need], block.width, block.height)
        return Image.frombytes(
            "RGBA", (block.width, block.height), pixels, "raw", "BGRA"
        )

    decoded_block = TextureBlock(
        hash=block.hash,
        encoding=block.encoding,
        width=block.width,
        height=block.height,
        no_mip=block.no_mip,
        payload=raw,
        rle_indicator=0,
    )
    return export_texture_png(decoded_block)


def _pack_rgba4444(image: Image.Image) -> bytes:
    out = bytearray()
    for red, green, blue, alpha in image.convert("RGBA").getdata():
        value = (
            ((red >> 4) << 12)
            | ((green >> 4) << 8)
            | ((blue >> 4) << 4)
            | (alpha >> 4)
        )
        out.extend(struct.pack("<H", value))
    return bytes(out)


def _pack_rgba5551(image: Image.Image) -> bytes:
    out = bytearray()
    for red, green, blue, alpha in image.convert("RGBA").getdata():
        value = (
            ((red >> 3) << 11)
            | ((green >> 3) << 6)
            | ((blue >> 3) << 1)
            | (1 if alpha >= 128 else 0)
        )
        out.extend(struct.pack("<H", value))
    return bytes(out)


def _raw_texture_block(
    image: Image.Image,
    name: str,
    encoding: int,
) -> TextureBlock:
    if encoding == 0x8033:
        payload = _pack_rgba4444(image)
    elif encoding == 0x8034:
        payload = _pack_rgba5551(image)
    elif encoding == 0x1401:
        payload = image.convert("RGBA").tobytes()
    else:
        raise ValueError(f"ไม่รองรับ raw encoding 0x{encoding:04X}")
    return TextureBlock(
        hash=hash_name(name),
        encoding=encoding,
        width=image.width,
        height=image.height,
        no_mip=True,
        payload=payload,
        rle_indicator=0,
    )


def _build_import_block(
    image: Image.Image,
    name: str,
    mode: TextureImportMode,
    *,
    inherited_encoding: int | None = None,
) -> TextureBlock:
    if inherited_encoding in (0x8034, 0x1401):
        return _raw_texture_block(image, name, inherited_encoding)
    if mode is TextureImportMode.UNCOMPRESSED_WITH_ALPHA:
        return _raw_texture_block(image, name, 0x8033)
    return build_texture_block(
        image,
        name,
        use_rle=False,
        import_mode=mode.value,
    )


def parse_toc(path: Path) -> tuple[int, list[int]]:
    raw = path.read_bytes()
    if len(raw) < 4 or (len(raw) - 4) % 4:
        raise ValueError(f"invalid TOC size: {len(raw)}")
    stated_size = struct.unpack_from("<I", raw, 0)[0]
    count = (len(raw) - 4) // 4
    offsets = list(struct.unpack_from(f"<{count}i", raw, 4)) if count else []
    return stated_size, offsets


def logical_entries(entries: Iterable[CatEntry | TextureEntry | AffiliateEntry]):
    return [entry for entry in entries if not isinstance(entry, CatEntry)]


def read_block_exact(dat: bytes, offset: int) -> tuple[TextureBlock, int]:
    if offset < 0 or offset + 16 > len(dat):
        raise ValueError(f"record offset out of range: {offset}")
    name_hash, encoding, width, height_mask, stored_count, rle_indicator = struct.unpack_from(
        "<HHHHII", dat, offset
    )
    if stored_count < 4:
        raise ValueError(f"stored byte count below 4 at offset {offset}")
    record_end = offset + 12 + stored_count
    if record_end > len(dat):
        raise ValueError(f"record at {offset} exceeds DAT size")
    payload = dat[offset + 16 : record_end]
    return (
        TextureBlock(
            hash=name_hash,
            encoding=encoding,
            width=width,
            height=height_mask & 0x7FFF,
            no_mip=not bool(height_mask & 0x8000),
            payload=payload,
            rle_indicator=rle_indicator,
        ),
        record_end,
    )


def pack_block_friendly_city(block: TextureBlock) -> bytes:
    height_mask = block.height & 0x7FFF
    if not block.no_mip:
        height_mask |= 0x8000
    stored_count = len(block.payload) + 4
    return struct.pack(
        "<HHHHII",
        block.hash & 0xFFFF,
        block.encoding,
        block.width,
        height_mask,
        stored_count,
        block.rle_indicator,
    ) + block.payload


def _replace_property(line: str, key: str, value: str) -> str:
    pattern = rf"(?<!\w){re.escape(key)}=[^\s\"]+"
    replacement = f"{key}={value}"
    if re.search(pattern, line):
        return re.sub(pattern, replacement, line, count=1)
    return f"{line.rstrip()} {replacement}"


def update_texture_line(lines: list[str], name: str, block: TextureBlock) -> list[str]:
    target_prefix = f'"{name}"'
    encoded_pixels = block.payload
    if block.rle_indicator:
        encoded_pixels = rle_decompress_exact(
            block.payload,
            rle_segment_size(block.encoding),
            block.rle_indicator,
        )
    image_hash = crc_hex(encoded_pixels)

    updated = list(lines)
    for index, line in enumerate(updated):
        if not line.startswith(target_prefix):
            continue
        if "affiliate=" in line:
            raise ValueError(f"{name!r} is an affiliate and cannot be replaced")
        line = _replace_property(line, "width", str(block.width))
        line = _replace_property(line, "height", str(block.height))
        line = _replace_property(line, "img", image_hash)
        updated[index] = line
        return updated
    raise KeyError(name)


def _texture_line(name: str, block: TextureBlock, properties: dict[str, str | int]) -> str:
    entry = TextureEntry(
        name=name,
        width=block.width,
        height=block.height,
        props=properties,
        raw_line="",
    )
    return format_texture_line(entry, None, crc_hex(decode_block_pixels(block)))


def _write_database(
    database: DatabaseVariant,
    entries: list[CatEntry | TextureEntry | AffiliateEntry],
    blocks: dict[str, TextureBlock],
) -> list[int]:
    output = bytearray()
    offsets: list[int] = []
    lines: list[str] = []
    for entry in entries:
        if isinstance(entry, CatEntry):
            lines.append(entry.line)
            continue
        if isinstance(entry, AffiliateEntry):
            offsets.append(-1)
            lines.append(entry.raw_line)
            continue
        offsets.append(len(output))
        output.extend(pack_block_friendly_city(blocks[entry.name]))
        lines.append(entry.raw_line)

    database.txt_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    database.dat_path.write_bytes(output)
    database.toc_path.write_bytes(
        struct.pack("<I", len(output))
        + (struct.pack(f"<{len(offsets)}i", *offsets) if offsets else b"")
    )
    return offsets


def _read_physical_blocks(
    entries: list[CatEntry | TextureEntry | AffiliateEntry],
    dat: bytes,
    offsets: list[int],
) -> dict[str, TextureBlock]:
    logical = logical_entries(entries)
    if len(logical) != len(offsets):
        raise ValueError("TOC entry count does not match manifest")
    blocks: dict[str, TextureBlock] = {}
    for entry, offset in zip(logical, offsets, strict=True):
        if isinstance(entry, TextureEntry):
            blocks[entry.name] = read_block_exact(dat, offset)[0]
    return blocks


def _parse_tmb_blocks(
    path: Path,
    texture_names: list[str],
) -> dict[str, TextureBlock] | None:
    raw = path.read_bytes()
    cursor = 0
    blocks: dict[str, TextureBlock] = {}
    try:
        for name in texture_names:
            block, cursor = read_block_exact(raw, cursor)
            blocks[name] = block
    except (ValueError, struct.error):
        return None
    return blocks if cursor == len(raw) else None


def _thumbnail_block(name: str, image: Image.Image, size: int = 8) -> TextureBlock:
    thumb = image.convert("RGBA")
    thumb.thumbnail((size, size), Image.Resampling.LANCZOS)
    if thumb.size != (size, size):
        canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        canvas.alpha_composite(
            thumb,
            ((size - thumb.width) // 2, (size - thumb.height) // 2),
        )
        thumb = canvas
    return TextureBlock(
        hash=hash_name(name),
        encoding=0x1401,
        width=size,
        height=size,
        no_mip=True,
        payload=thumb.tobytes("raw", "RGBA"),
        rle_indicator=0,
    )


def _update_tmb(
    database: DatabaseVariant,
    old_texture_names: list[str],
    new_texture_names: list[str],
    *,
    replacement: tuple[str, Image.Image] | None = None,
) -> bool:
    if database.tmb_path is None:
        return False
    blocks = _parse_tmb_blocks(database.tmb_path, old_texture_names)
    if blocks is None:
        return False
    if replacement:
        name, image = replacement
        blocks[name] = _thumbnail_block(name, image)
    database.tmb_path.write_bytes(
        b"".join(pack_block_friendly_city(blocks[name]) for name in new_texture_names)
    )
    return True


def _rename_tmb(
    database: DatabaseVariant,
    old_texture_names: list[str],
    new_texture_names: list[str],
    mapping: dict[str, str],
) -> bool:
    if database.tmb_path is None:
        return False
    blocks = _parse_tmb_blocks(database.tmb_path, old_texture_names)
    if blocks is None:
        return False
    renamed: dict[str, TextureBlock] = {}
    for old_name in old_texture_names:
        new_name = mapping.get(old_name, old_name)
        block = blocks[old_name]
        if new_name != old_name:
            block.hash = hash_name(new_name)
        renamed[new_name] = block
    database.tmb_path.write_bytes(
        b"".join(pack_block_friendly_city(renamed[name]) for name in new_texture_names)
    )
    return True


class FriendlyCityBackend:
    """Target-aware reader/writer for Friendly City mobile texture databases."""

    @staticmethod
    def _validate_texture_name(name: str) -> None:
        if not name or any(character in name for character in '"\r\n'):
            raise ValueError("ชื่อ texture ต้องไม่ว่างและห้ามมี quote หรือขึ้นบรรทัดใหม่")

    def _load(self, database: DatabaseVariant):
        entries = load_txt(database.txt_path)
        logical = logical_entries(entries)
        dat = database.dat_path.read_bytes()
        stated_size, offsets = parse_toc(database.toc_path)
        return entries, logical, dat, stated_size, offsets

    def list_textures(self, database: DatabaseVariant) -> list[TextureSummary]:
        _, entries, dat, _, offsets = self._load(database)
        if len(entries) != len(offsets):
            raise ValueError(
                f"TOC entries mismatch: expected {len(entries)}, got {len(offsets)}"
            )
        textures: list[TextureSummary] = []
        for entry, offset in zip(entries, offsets, strict=True):
            if not isinstance(entry, TextureEntry):
                continue
            block, record_end = read_block_exact(dat, offset)
            textures.append(
                TextureSummary(
                    name=entry.name,
                    width=block.width,
                    height=block.height,
                    encoding=block.encoding,
                    encoding_name=encoding_name(block.encoding),
                    offset=offset,
                    stored_size=record_end - offset,
                    has_mip_chain=not block.no_mip,
                    rle_indicator=block.rle_indicator,
                    properties=dict(entry.props),
                )
            )
        return textures

    def read_texture(self, database: DatabaseVariant, name: str) -> tuple[TextureEntry, TextureBlock]:
        _, entries, dat, _, offsets = self._load(database)
        if len(entries) != len(offsets):
            raise ValueError("TOC entry count does not match manifest")
        for entry, offset in zip(entries, offsets, strict=True):
            if isinstance(entry, TextureEntry) and entry.name == name:
                block, _ = read_block_exact(dat, offset)
                return entry, block
        raise KeyError(name)

    def export_image(self, database: DatabaseVariant, name: str) -> Image.Image:
        _, block = self.read_texture(database, name)
        return decode_texture_image(block)

    def replace_texture(
        self,
        database: DatabaseVariant,
        name: str,
        image: Image.Image,
        *,
        import_mode: str = "inherit",
        max_size: int | None = None,
    ) -> TextureSummary:
        entries, logical, dat, _, offsets = self._load(database)

        target_entry: TextureEntry | None = None
        target_old_block: TextureBlock | None = None
        old_blocks = _read_physical_blocks(entries, dat, offsets)
        for entry, offset in zip(logical, offsets, strict=True):
            if not isinstance(entry, TextureEntry):
                continue
            block = old_blocks[entry.name]
            if entry.name == name:
                target_entry = entry
                target_old_block = block

        if target_entry is None or target_old_block is None:
            raise KeyError(name)

        normalized = resize_to_po2(normalize_source_image(image), max_size)
        resolved_mode = resolve_import_mode(
            import_mode,
            normalized,
            existing_encoding=target_old_block.encoding,
        )
        inherited_encoding = (
            target_old_block.encoding if import_mode == "inherit" else None
        )
        new_block = _build_import_block(
            normalized,
            name,
            resolved_mode,
            inherited_encoding=inherited_encoding,
        )
        # Friendly City native header names bit 15 as hasMipChain. The encoder
        # currently emits only the base level, therefore the bit must be clear.
        new_block.no_mip = True

        original_lines = database.txt_path.read_text(
            encoding="utf-8", errors="replace"
        ).splitlines()
        updated_lines = update_texture_line(original_lines, name, new_block)
        line_by_name = {
            entry.name: index
            for index, entry in enumerate(entries)
            if isinstance(entry, TextureEntry)
        }
        entries[line_by_name[name]].raw_line = next(
            line for line in updated_lines if line.startswith(f'"{name}"')
        )
        old_names = [
            entry.name for entry in entries if isinstance(entry, TextureEntry)
        ]
        old_blocks[name] = new_block
        new_offsets = _write_database(database, entries, old_blocks)
        _update_tmb(
            database,
            old_names,
            old_names,
            replacement=(name, normalized),
        )

        target_offset = new_offsets[
            next(
                index
                for index, entry in enumerate(logical)
                if isinstance(entry, TextureEntry) and entry.name == name
            )
        ]
        return TextureSummary(
            name=name,
            width=new_block.width,
            height=new_block.height,
            encoding=new_block.encoding,
            encoding_name=encoding_name(new_block.encoding),
            offset=target_offset,
            stored_size=len(pack_block_friendly_city(new_block)),
            has_mip_chain=False,
            rle_indicator=0,
            properties=dict(target_entry.props),
        )

    def add_texture(
        self,
        database: DatabaseVariant,
        name: str,
        image: Image.Image,
        *,
        import_mode: str = "inherit",
        max_size: int | None = None,
    ) -> TextureSummary:
        self._validate_texture_name(name)
        entries, logical, dat, _, offsets = self._load(database)
        if any(
            isinstance(entry, (TextureEntry, AffiliateEntry))
            and entry.name.casefold() == name.casefold()
            for entry in logical
        ):
            raise ValueError(f"Texture {name!r} already exists")

        blocks = _read_physical_blocks(entries, dat, offsets)
        normalized = resize_to_po2(normalize_source_image(image), max_size)
        resolved_mode = resolve_import_mode(import_mode, normalized)
        block = _build_import_block(
            normalized,
            name,
            resolved_mode,
        )
        block.no_mip = True
        properties: dict[str, str | int] = {}
        txt_format = txt_format_for_mode(resolved_mode)
        if txt_format is not None:
            properties["format"] = txt_format
        alphamode = default_alphamode_for_mode(resolved_mode)
        if alphamode is not None:
            properties["alphamode"] = alphamode
        properties["streammode"] = 0

        old_names = [
            entry.name for entry in entries if isinstance(entry, TextureEntry)
        ]
        new_entry = TextureEntry(
            name=name,
            width=block.width,
            height=block.height,
            props=properties,
            raw_line=_texture_line(name, block, properties),
        )
        entries.append(new_entry)
        blocks[name] = block
        new_offsets = _write_database(database, entries, blocks)
        _update_tmb(
            database,
            old_names,
            [*old_names, name],
            replacement=(name, normalized),
        )
        return TextureSummary(
            name=name,
            width=block.width,
            height=block.height,
            encoding=block.encoding,
            encoding_name=encoding_name(block.encoding),
            offset=new_offsets[-1],
            stored_size=len(pack_block_friendly_city(block)),
            has_mip_chain=False,
            rle_indicator=0,
            properties=properties,
        )

    def delete_texture(self, database: DatabaseVariant, name: str) -> list[str]:
        entries, logical, dat, _, offsets = self._load(database)
        blocks = _read_physical_blocks(entries, dat, offsets)
        target_name = next(
            (existing for existing in blocks if existing.casefold() == name.casefold()),
            None,
        )
        if target_name is None:
            raise KeyError(name)

        old_names = [
            entry.name for entry in entries if isinstance(entry, TextureEntry)
        ]
        removed_names = {target_name}
        for entry in entries:
            if (
                isinstance(entry, AffiliateEntry)
                and entry.affiliate.casefold() == target_name.casefold()
            ):
                removed_names.add(entry.name)
        remaining = [
            entry
            for entry in entries
            if not (
                isinstance(entry, (TextureEntry, AffiliateEntry))
                and entry.name in removed_names
            )
        ]
        blocks.pop(target_name)
        new_names = [
            entry.name for entry in remaining if isinstance(entry, TextureEntry)
        ]
        _write_database(database, remaining, blocks)
        _update_tmb(database, old_names, new_names)
        return sorted(removed_names)

    def rename_textures(
        self,
        database: DatabaseVariant,
        requested_mapping: dict[str, str],
    ) -> dict[str, str]:
        if not requested_mapping:
            return {}
        entries, _, dat, _, offsets = self._load(database)
        blocks = _read_physical_blocks(entries, dat, offsets)
        physical_by_fold = {name.casefold(): name for name in blocks}

        mapping: dict[str, str] = {}
        for requested_old, new_name in requested_mapping.items():
            old_name = physical_by_fold.get(requested_old.casefold())
            if old_name is None:
                raise KeyError(requested_old)
            self._validate_texture_name(new_name)
            mapping[old_name] = new_name

        # Existing GTA mobile databases commonly contain an AffiliateEntry whose
        # name differs from its texture only by case (for example ``DSHER2`` /
        # ``dsher2``). Those legacy aliases are valid and must not make an
        # unrelated rename impossible. Physical texture names, however, must
        # remain unique after every rename.
        final_names: list[str] = []
        for entry in entries:
            if isinstance(entry, TextureEntry):
                final_names.append(mapping.get(entry.name, entry.name))
        folded = [name.casefold() for name in final_names]
        if len(folded) != len(set(folded)):
            duplicates = sorted(
                {name for name in final_names if folded.count(name.casefold()) > 1},
                key=str.casefold,
            )
            raise ValueError(
                "ชื่อใหม่ซ้ำกับ texture อื่น: " + ", ".join(duplicates[:5])
            )

        old_texture_names = [
            entry.name for entry in entries if isinstance(entry, TextureEntry)
        ]
        target_by_fold = {
            old_name.casefold(): new_name for old_name, new_name in mapping.items()
        }
        renamed_by_new_fold = {
            new_name.casefold(): old_name for old_name, new_name in mapping.items()
        }
        for entry in entries:
            if not isinstance(entry, AffiliateEntry):
                continue
            old_name = renamed_by_new_fold.get(entry.name.casefold())
            if old_name is None:
                continue
            # An alias that already mirrors its own texture is a normal legacy
            # record and is safe. Any other alias would shadow the new name.
            if not (
                entry.name.casefold() == old_name.casefold()
                and entry.affiliate.casefold() == old_name.casefold()
            ):
                raise ValueError(
                    f"ชื่อใหม่ {mapping[old_name]!r} ซ้ำกับ affiliate "
                    f"{entry.name!r} ที่อ้างถึง {entry.affiliate!r}"
                )
        renamed_blocks: dict[str, TextureBlock] = {}
        for old_name, block in blocks.items():
            new_name = mapping.get(old_name, old_name)
            if new_name != old_name:
                block.hash = hash_name(new_name)
            renamed_blocks[new_name] = block

        for entry in entries:
            if isinstance(entry, TextureEntry) and entry.name in mapping:
                new_name = mapping[entry.name]
                entry.name = new_name
                entry.raw_line = re.sub(
                    r'^"[^"]+"',
                    f'"{new_name}"',
                    entry.raw_line,
                    count=1,
                )
            elif isinstance(entry, AffiliateEntry):
                renamed_target = target_by_fold.get(entry.affiliate.casefold())
                if renamed_target is not None:
                    entry.affiliate = renamed_target
                    entry.raw_line = re.sub(
                        r"affiliate=([^\s\"]+)",
                        f"affiliate={renamed_target}",
                        entry.raw_line,
                        count=1,
                    )

        new_texture_names = [
            entry.name for entry in entries if isinstance(entry, TextureEntry)
        ]
        _write_database(database, entries, renamed_blocks)
        _rename_tmb(
            database,
            old_texture_names,
            new_texture_names,
            mapping,
        )
        return mapping
