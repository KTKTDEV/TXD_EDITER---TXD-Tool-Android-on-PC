from __future__ import annotations

import struct

from mobile_textdb.codec import hash_name
from mobile_textdb.models import AffiliateEntry, TextureEntry
from mobile_textdb.txt import load_txt

from mobile_txd_studio.backend import logical_entries, parse_toc, read_block_exact
from mobile_txd_studio.domain import (
    DatabaseVariant,
    Severity,
    ValidationIssue,
    ValidationReport,
)


def validate_database(database: DatabaseVariant) -> ValidationReport:
    report = ValidationReport(database=database.name, variant=database.variant)
    try:
        entries = logical_entries(load_txt(database.txt_path))
        dat = database.dat_path.read_bytes()
        stated_size, offsets = parse_toc(database.toc_path)
    except (OSError, ValueError, struct.error) as exc:
        report.issues.append(
            ValidationIssue(Severity.ERROR, "open_failed", str(exc))
        )
        return report

    report.dat_size = len(dat)
    report.texture_count = sum(isinstance(entry, TextureEntry) for entry in entries)
    report.affiliate_count = sum(isinstance(entry, AffiliateEntry) for entry in entries)

    if stated_size != len(dat):
        report.issues.append(
            ValidationIssue(
                Severity.ERROR,
                "toc_dat_size",
                f"TOC ระบุ {stated_size:,} bytes แต่ DAT จริง {len(dat):,} bytes",
            )
        )
    if len(offsets) != len(entries):
        report.issues.append(
            ValidationIssue(
                Severity.ERROR,
                "toc_count",
                f"TOC มี {len(offsets):,} offsets แต่ manifest มี {len(entries):,} entries",
            )
        )
        return report

    previous_end = 0
    physical_records = 0
    for entry, offset in zip(entries, offsets, strict=True):
        if isinstance(entry, AffiliateEntry):
            if offset != -1:
                report.issues.append(
                    ValidationIssue(
                        Severity.ERROR,
                        "affiliate_offset",
                        f"Affiliate ต้องใช้ offset -1 แต่พบ {offset}",
                        entry.name,
                    )
                )
            continue
        if not isinstance(entry, TextureEntry):
            continue
        physical_records += 1
        if offset < 0:
            report.issues.append(
                ValidationIssue(
                    Severity.ERROR,
                    "negative_offset",
                    f"Texture จริงมี offset {offset}",
                    entry.name,
                )
            )
            continue
        if offset < previous_end:
            report.issues.append(
                ValidationIssue(
                    Severity.ERROR,
                    "overlap",
                    f"Record offset {offset} ทับ record ก่อนหน้าที่จบ {previous_end}",
                    entry.name,
                )
            )
        try:
            block, record_end = read_block_exact(dat, offset)
        except (ValueError, struct.error) as exc:
            report.issues.append(
                ValidationIssue(Severity.ERROR, "record_invalid", str(exc), entry.name)
            )
            continue
        previous_end = record_end
        expected_hash = hash_name(entry.name)
        if block.hash != expected_hash:
            png_name_hash = hash_name(f"{entry.name}.png")
            if block.hash == png_name_hash:
                report.issues.append(
                    ValidationIssue(
                        Severity.WARNING,
                        "hash_uses_png_name",
                        f"record ใช้ hash ของ {entry.name}.png แทนชื่อใน TXT",
                        entry.name,
                    )
                )
            else:
                report.issues.append(
                    ValidationIssue(
                        Severity.ERROR,
                        "hash_mismatch",
                        f"hash 0x{block.hash:04X} ไม่ตรงชื่อ "
                        f"(ควรเป็น 0x{expected_hash:04X})",
                        entry.name,
                    )
                )
        if (entry.width, entry.height) != (block.width, block.height):
            report.issues.append(
                ValidationIssue(
                    Severity.ERROR,
                    "dimension_mismatch",
                    f"TXT {entry.width}x{entry.height}, DAT {block.width}x{block.height}",
                    entry.name,
                )
            )
        supported_rle = (0x1401, 0x8033, 0x8034, 0x8363, 0x83F0, 0x83F3, 0x8D64)
        if block.rle_indicator and block.encoding not in supported_rle:
            report.issues.append(
                ValidationIssue(
                    Severity.WARNING,
                    "rle_unknown_encoding",
                    f"พบ RLE บน encoding 0x{block.encoding:04X}; ต้องทดสอบ decoder เพิ่ม",
                    entry.name,
                )
            )

    if physical_records and previous_end != len(dat):
        report.issues.append(
            ValidationIssue(
                Severity.ERROR,
                "dat_tail",
                f"Record สุดท้ายจบที่ {previous_end:,} แต่ DAT มี {len(dat):,} bytes",
            )
        )

    if database.tmb_path is None:
        report.issues.append(
            ValidationIssue(
                Severity.WARNING,
                "tmb_missing",
                "ไม่พบ TMB; รุ่นแรกจะไม่สร้าง thumbnail cache ใหม่",
            )
        )

    if report.is_valid:
        report.issues.append(
            ValidationIssue(
                Severity.INFO,
                "valid",
                f"ตรวจผ่าน {report.texture_count:,} textures และ "
                f"{report.affiliate_count:,} affiliates",
            )
        )
    return report
