from __future__ import annotations

import hashlib

from PIL import Image

from mobile_txd_studio.domain import StagedReplacement
from mobile_txd_studio.transaction import TextureTransaction
from mobile_txd_studio.validator import validate_database


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_dry_run_does_not_modify_source(sample_database, tmp_path):
    source_png = tmp_path / "replacement.png"
    Image.new("RGBA", (16, 16), (10, 220, 100, 255)).save(source_png)
    job = StagedReplacement(
        database=sample_database,
        texture_name="test_texture",
        source_path=source_png,
    )
    before = {
        path.name: digest(path)
        for path in (
            sample_database.txt_path,
            sample_database.dat_path,
            sample_database.toc_path,
        )
    }

    result = TextureTransaction().execute(
        sample_database,
        [job],
        project_root=sample_database.folder.parent,
        dry_run=True,
    )

    after = {
        path.name: digest(path)
        for path in (
            sample_database.txt_path,
            sample_database.dat_path,
            sample_database.toc_path,
        )
    }
    assert result.success
    assert result.dry_run
    assert [(change.action, change.texture_name) for change in result.changes] == [
        ("replace", "test_texture")
    ]
    assert before == after


def test_commit_creates_backup_and_valid_output(sample_database, tmp_path):
    source_png = tmp_path / "replacement.png"
    Image.new("RGBA", (16, 16), (10, 220, 100, 255)).save(source_png)
    job = StagedReplacement(
        database=sample_database,
        texture_name="test_texture",
        source_path=source_png,
    )
    old_dat = digest(sample_database.dat_path)

    result = TextureTransaction().execute(
        sample_database,
        [job],
        project_root=sample_database.folder.parent,
        dry_run=False,
    )

    assert result.success
    assert result.backup_path is not None
    assert result.changes[0].encoding_name is not None
    assert (result.backup_path / "manifest.json").is_file()
    assert digest(sample_database.dat_path) != old_dat
    assert validate_database(sample_database).is_valid


def test_commit_mixed_add_delete_and_preserves_unknown_tmb(
    sample_database,
    tmp_path,
):
    source_png = tmp_path / "new_texture.png"
    Image.new("RGBA", (16, 8), (40, 60, 230, 255)).save(source_png)
    old_tmb = digest(sample_database.tmb_path)
    jobs = [
        StagedReplacement(
            database=sample_database,
            texture_name="test_texture",
            action="delete",
        ),
        StagedReplacement(
            database=sample_database,
            texture_name="new_texture",
            source_path=source_png,
            action="add",
        ),
    ]

    result = TextureTransaction().execute(
        sample_database,
        jobs,
        project_root=sample_database.folder.parent,
        dry_run=False,
    )

    assert result.success
    assert validate_database(sample_database).is_valid
    assert digest(sample_database.tmb_path) == old_tmb
    assert sample_database.tmb_path not in result.changed_files
    assert any(issue.code == "TMB_PRESERVED" for issue in result.report.warnings)
    assert {change.action for change in result.changes} == {"add", "delete"}
    assert result.changes[0].removed_names == ["test_alias", "test_texture"]


def test_transaction_batch_rename(sample_database):
    jobs = [
        StagedReplacement(
            database=sample_database,
            texture_name="test_texture",
            new_name="Ex_01",
            action="rename",
        )
    ]

    result = TextureTransaction().execute(
        sample_database,
        jobs,
        project_root=sample_database.folder.parent,
        dry_run=False,
    )

    assert result.success
    text = sample_database.txt_path.read_text(encoding="utf-8")
    assert '"Ex_01"' in text
    assert "affiliate=Ex_01" in text
    assert result.changes[0].new_name == "Ex_01"
