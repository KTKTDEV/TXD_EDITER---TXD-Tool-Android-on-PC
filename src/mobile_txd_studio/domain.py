from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class Severity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


@dataclass(slots=True)
class ValidationIssue:
    severity: Severity
    code: str
    message: str
    texture_name: str | None = None


@dataclass(slots=True)
class ValidationReport:
    database: str
    variant: str
    issues: list[ValidationIssue] = field(default_factory=list)
    texture_count: int = 0
    affiliate_count: int = 0
    dat_size: int = 0

    @property
    def errors(self) -> list[ValidationIssue]:
        return [issue for issue in self.issues if issue.severity is Severity.ERROR]

    @property
    def warnings(self) -> list[ValidationIssue]:
        return [issue for issue in self.issues if issue.severity is Severity.WARNING]

    @property
    def is_valid(self) -> bool:
        return not self.errors


@dataclass(slots=True, frozen=True)
class DatabaseVariant:
    folder: Path
    name: str
    variant: str
    txt_path: Path
    dat_path: Path
    toc_path: Path
    tmb_path: Path | None = None


@dataclass(slots=True)
class TextureSummary:
    name: str
    width: int
    height: int
    encoding: int
    encoding_name: str
    offset: int
    stored_size: int
    has_mip_chain: bool
    rle_indicator: int
    properties: dict[str, str | int] = field(default_factory=dict)


@dataclass(slots=True)
class StagedReplacement:
    database: DatabaseVariant
    texture_name: str
    source_path: Path | None = None
    import_mode: str = "inherit"
    max_size: int | None = None
    action: str = "replace"
    new_name: str | None = None


@dataclass(slots=True)
class ChangeDetail:
    """A user-facing record of one successful working-copy operation."""

    action: str
    texture_name: str
    new_name: str | None = None
    source_path: Path | None = None
    width: int | None = None
    height: int | None = None
    encoding_name: str | None = None
    removed_names: list[str] = field(default_factory=list)


@dataclass(slots=True)
class CommitResult:
    success: bool
    dry_run: bool
    report: ValidationReport
    backup_path: Path | None = None
    changed_files: list[Path] = field(default_factory=list)
    changes: list[ChangeDetail] = field(default_factory=list)
    message: str = ""
