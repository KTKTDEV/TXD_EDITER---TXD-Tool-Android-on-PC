from __future__ import annotations

from mobile_txd_studio.scanner import scan_project


def test_scan_texdb_root(sample_database):
    variants = scan_project(sample_database.folder.parent)

    assert len(variants) == 1
    assert variants[0].name == "game"
    assert variants[0].variant == "dxt"

