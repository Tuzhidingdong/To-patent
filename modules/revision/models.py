"""Revision request, audit, and revision-log models."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class RevisionEdit:
    before: str
    after: str
    reason: str
    paragraph_index: int | None = None
    occurrence: int | None = None


@dataclass(frozen=True)
class AppliedEdit:
    paragraph_index: int
    before: str
    after: str
    reason: str


@dataclass
class RevisionLog:
    source_path: str
    output_path: str
    status: str
    edits: list[AppliedEdit] = field(default_factory=list)
    duplicate_hits: list[dict[str, Any]] = field(default_factory=list)
    claim_support: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    package_integrity: dict[str, Any] = field(default_factory=dict)
    created_at_utc: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_path": self.source_path,
            "output_path": self.output_path,
            "status": self.status,
            "created_at_utc": self.created_at_utc,
            "edits": [asdict(item) for item in self.edits],
            "duplicate_hits": self.duplicate_hits,
            "claim_support": self.claim_support,
            "warnings": self.warnings,
            "package_integrity": self.package_integrity,
        }


@dataclass(frozen=True)
class RevisionResult:
    output_path: Path
    log_path: Path
    revision_log: RevisionLog
