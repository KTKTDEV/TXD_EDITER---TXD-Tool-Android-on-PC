from __future__ import annotations

import struct
import zlib
from pathlib import Path

from mobile_textdb import load_txd, load_txd_bytes


RW_TEXTURE_DICTIONARY = 0x0016
MAGIC_TXD_Z2HM = b"Z2HM"
MAGIC_TXD_LZO = 0x67A3A1CE
FRIENDLY_XRZ = b"XR!Z"


def _rw_chunk_id(data: bytes) -> int | None:
    return struct.unpack_from("<I", data, 0)[0] if len(data) >= 4 else None


def load_txd_compatible(path: Path, *, max_size: int | None = None):
    """Load plain RenderWare TXD and wrappers identified by Magic.TXD."""
    data = Path(path).read_bytes()
    if _rw_chunk_id(data) == RW_TEXTURE_DICTIONARY:
        return load_txd(path, max_size=max_size)

    if data.startswith(MAGIC_TXD_Z2HM):
        if len(data) < 8:
            raise ValueError("TXD แบบ Z2HM มี header ไม่ครบ")
        expected_size = struct.unpack_from("<I", data, 4)[0]
        try:
            unpacked = zlib.decompress(data[8:])
        except zlib.error as exc:
            raise ValueError(f"คลาย TXD แบบ Z2HM ไม่สำเร็จ: {exc}") from exc
        if len(unpacked) != expected_size:
            raise ValueError(
                "ขนาด TXD หลังคลาย Z2HM ไม่ตรงกับ header: "
                f"คาด {expected_size:,}, ได้ {len(unpacked):,} bytes"
            )
        if _rw_chunk_id(unpacked) != RW_TEXTURE_DICTIONARY:
            raise ValueError("ข้อมูลภายใน Z2HM ไม่ใช่ RenderWare TXD")
        return load_txd_bytes(unpacked, max_size=max_size)

    if _rw_chunk_id(data) == MAGIC_TXD_LZO:
        raise ValueError(
            "ตรวจพบ TXD ที่ห่อด้วย LZO แบบ Magic.TXD แต่รุ่นนี้ยังไม่มีตัวถอด LZO "
            "กรุณา export เป็น TXD ปกติจาก Magic.TXD ก่อน"
        )

    if data.startswith(FRIENDLY_XRZ):
        payload_size = struct.unpack_from("<I", data, 4)[0] if len(data) >= 8 else 0
        raise ValueError(
            "ตรวจพบไฟล์ XR!Z ซึ่งเป็น TXD/DFF ที่ถูกป้องกันหรือเข้ารหัสแบบเฉพาะ "
            f"(payload {payload_size:,} bytes) ไม่ใช่ RenderWare TXD ปกติ และ "
            "Magic.TXD ไม่มีตัวถอด XR!Z กรุณาใช้ไฟล์ TXD ที่ถอดการป้องกันแล้ว"
        )

    chunk = _rw_chunk_id(data)
    shown = f"0x{chunk:08X}" if chunk is not None else "ไม่มี header"
    raise ValueError(
        f"ไม่ใช่ RenderWare TXD: ต้องขึ้นต้นด้วย chunk 0x0016 แต่พบ {shown}"
    )
