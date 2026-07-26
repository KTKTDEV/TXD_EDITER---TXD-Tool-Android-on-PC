from __future__ import annotations

import struct
from pathlib import Path

import pytest
from PIL import Image
from mobile_textdb.codec import build_texture_block, crc_hex

from mobile_txd_studio.backend import pack_block_friendly_city
from mobile_txd_studio.domain import DatabaseVariant


@pytest.fixture
def sample_database(tmp_path: Path) -> DatabaseVariant:
    folder = tmp_path / "texdb" / "game"
    folder.mkdir(parents=True)
    image = Image.new("RGBA", (8, 8), (220, 30, 40, 255))
    block = build_texture_block(
        image,
        "test_texture",
        use_rle=False,
        import_mode="without_alpha",
    )
    block.no_mip = True
    dat = pack_block_friendly_city(block)

    txt_path = folder / "game.txt"
    txt_path.write_text(
        "cat=0 name=Default defaultformat=2 defaultstream=0\n"
        f'"test_texture" width=8 height=8 img={crc_hex(block.payload)} '
        "camnorm=1 forcez=1 noalphatest=1 format=2 streammode=0\n"
        '"test_alias" "affiliate=test_texture"\n',
        encoding="utf-8",
    )
    dat_path = folder / "game.dxt.dat"
    dat_path.write_bytes(dat)
    toc_path = folder / "game.dxt.toc"
    toc_path.write_bytes(struct.pack("<Iii", len(dat), 0, -1))
    tmb_path = folder / "game.dxt.tmb"
    tmb_path.write_bytes(b"thumbnail-placeholder")
    return DatabaseVariant(
        folder=folder,
        name="game",
        variant="dxt",
        txt_path=txt_path,
        dat_path=dat_path,
        toc_path=toc_path,
        tmb_path=tmb_path,
    )

