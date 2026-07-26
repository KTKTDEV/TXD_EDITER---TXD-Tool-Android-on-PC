from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from PIL import Image

from mobile_txd_studio.backend import FriendlyCityBackend
from mobile_txd_studio.image_import import normalize_source_image
from mobile_txd_studio.domain import (
    ChangeDetail,
    CommitResult,
    DatabaseVariant,
    Severity,
    StagedReplacement,
    ValidationIssue,
)
from mobile_txd_studio.validator import validate_database


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _variant_for_folder(source: DatabaseVariant, folder: Path) -> DatabaseVariant:
    tmb = folder / source.tmb_path.name if source.tmb_path else None
    return DatabaseVariant(
        folder=folder,
        name=source.name,
        variant=source.variant,
        txt_path=folder / source.txt_path.name,
        dat_path=folder / source.dat_path.name,
        toc_path=folder / source.toc_path.name,
        tmb_path=tmb if tmb and tmb.is_file() else None,
    )


class TextureTransaction:
    def __init__(self, backend: FriendlyCityBackend | None = None) -> None:
        self.backend = backend or FriendlyCityBackend()

    def _copy_working_set(self, database: DatabaseVariant, destination: Path) -> DatabaseVariant:
        destination.mkdir(parents=True, exist_ok=True)
        paths = [database.txt_path, database.dat_path, database.toc_path]
        if database.tmb_path:
            paths.append(database.tmb_path)
        for path in paths:
            shutil.copy2(path, destination / path.name)
        return _variant_for_folder(database, destination)

    def _create_backup(self, database: DatabaseVariant, backup_root: Path) -> Path:
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S_%f")
        destination = backup_root / stamp / database.name / database.variant
        destination.mkdir(parents=True, exist_ok=False)
        paths = [database.txt_path, database.dat_path, database.toc_path]
        if database.tmb_path:
            paths.append(database.tmb_path)
        manifest: dict[str, dict[str, str | int]] = {}
        for path in paths:
            copied = destination / path.name
            shutil.copy2(path, copied)
            manifest[path.name] = {
                "size": path.stat().st_size,
                "sha256": _sha256(path),
            }
        (destination / "manifest.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return destination

    def _restore(self, database: DatabaseVariant, backup: Path) -> None:
        targets = [database.txt_path, database.dat_path, database.toc_path]
        if database.tmb_path:
            targets.append(database.tmb_path)
        for target in targets:
            source = backup / target.name
            if source.is_file():
                shutil.copy2(source, target)

    def execute(
        self,
        database: DatabaseVariant,
        jobs: list[StagedReplacement],
        *,
        project_root: Path,
        dry_run: bool,
    ) -> CommitResult:
        if not jobs:
            report = validate_database(database)
            return CommitResult(
                success=False,
                dry_run=dry_run,
                report=report,
                message="ไม่มีรายการที่ Stage ไว้",
            )
        if any(job.database != database for job in jobs):
            raise ValueError("หนึ่ง transaction แก้ได้เพียง database/variant เดียว")

        source_report = validate_database(database)
        if not source_report.is_valid:
            return CommitResult(
                success=False,
                dry_run=dry_run,
                report=source_report,
                message="ฐานต้นฉบับไม่ผ่าน validation จึงไม่เริ่มเขียน",
            )

        with tempfile.TemporaryDirectory(prefix="mobile-txd-studio-") as temp_name:
            working_folder = Path(temp_name) / database.name
            working = self._copy_working_set(database, working_folder)
            changes: list[ChangeDetail] = []
            rename_jobs = [job for job in jobs if job.action == "rename"]
            if rename_jobs:
                if any(job.new_name is None for job in rename_jobs):
                    raise ValueError("งาน Rename ไม่มีชื่อใหม่")
                renamed = self.backend.rename_textures(
                    working,
                    {
                        job.texture_name: job.new_name
                        for job in rename_jobs
                        if job.new_name is not None
                    },
                )
                for old_name, new_name in renamed.items():
                    changes.append(
                        ChangeDetail(
                            action="rename",
                            texture_name=old_name,
                            new_name=new_name,
                        )
                    )
            for job in jobs:
                if job.action == "rename":
                    continue
                if job.action == "delete":
                    removed = self.backend.delete_texture(working, job.texture_name)
                    changes.append(
                        ChangeDetail(
                            action="delete",
                            texture_name=job.texture_name,
                            removed_names=removed,
                        )
                    )
                    continue
                if job.action not in {"add", "replace"}:
                    raise ValueError(f"ไม่รู้จัก action: {job.action}")
                if job.source_path is None:
                    raise ValueError(
                        f"{job.action} {job.texture_name!r} ไม่มีไฟล์ต้นทาง"
                    )
                with Image.open(job.source_path) as image:
                    method = (
                        self.backend.add_texture
                        if job.action == "add"
                        else self.backend.replace_texture
                    )
                    summary = method(
                        working,
                        job.texture_name,
                        normalize_source_image(image),
                        import_mode=job.import_mode,
                        max_size=job.max_size,
                    )
                    changes.append(
                        ChangeDetail(
                            action=job.action,
                            texture_name=summary.name,
                            source_path=job.source_path,
                            width=summary.width,
                            height=summary.height,
                            encoding_name=summary.encoding_name,
                        )
                    )

            report = validate_database(working)
            tmb_preserved = bool(
                working.tmb_path
                and database.tmb_path
                and any(job.action in {"add", "delete", "rename"} for job in jobs)
                and _sha256(working.tmb_path) == _sha256(database.tmb_path)
            )
            if tmb_preserved:
                report.issues.append(
                    ValidationIssue(
                        severity=Severity.WARNING,
                        code="TMB_PRESERVED",
                        message=(
                            "TMB เป็นรูปแบบที่ยังไม่รู้จัก จึงเก็บไฟล์เดิมไว้ "
                            "โดยไม่แก้ไข"
                        ),
                    )
                )
            if not report.is_valid:
                return CommitResult(
                    success=False,
                    dry_run=dry_run,
                    report=report,
                    changes=changes,
                    message="Working copy ไม่ผ่าน validation; ไม่มีไฟล์ต้นฉบับถูกแก้",
                )
            if dry_run:
                return CommitResult(
                    success=True,
                    dry_run=True,
                    report=report,
                    changes=changes,
                    message="Dry-run ผ่าน และยังไม่ได้เขียนไฟล์ต้นฉบับ",
                )

            backup_root = project_root / ".mobile-txd-studio" / "backups"
            backup = self._create_backup(database, backup_root)
            candidates = [database.txt_path, database.dat_path, database.toc_path]
            if database.tmb_path and working.tmb_path:
                candidates.append(database.tmb_path)
            changed = [
                target
                for target in candidates
                if _sha256(target) != _sha256(working.folder / target.name)
            ]
            try:
                staged_targets: list[tuple[Path, Path]] = []
                for target in changed:
                    source = working.folder / target.name
                    staged = target.with_name(f".{target.name}.mobile-txd-studio-new")
                    shutil.copy2(source, staged)
                    staged_targets.append((staged, target))
                for staged, target in staged_targets:
                    os.replace(staged, target)

                final_report = validate_database(database)
                if tmb_preserved:
                    final_report.issues.append(
                        ValidationIssue(
                            severity=Severity.WARNING,
                            code="TMB_PRESERVED",
                            message=(
                                "TMB เป็นรูปแบบที่ยังไม่รู้จัก จึงเก็บไฟล์เดิมไว้ "
                                "โดยไม่แก้ไข"
                            ),
                        )
                    )
                if not final_report.is_valid:
                    self._restore(database, backup)
                    return CommitResult(
                        success=False,
                        dry_run=False,
                        report=final_report,
                        backup_path=backup,
                        changes=changes,
                        message="Post-write validation ไม่ผ่านและ rollback แล้ว",
                    )
            except Exception:
                self._restore(database, backup)
                raise

            return CommitResult(
                success=True,
                dry_run=False,
                report=final_report,
                backup_path=backup,
                changed_files=changed,
                changes=changes,
                message="Commit สำเร็จและตรวจฐานที่เขียนใหม่ผ่าน",
            )
