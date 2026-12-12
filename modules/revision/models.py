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

    def to_core_contract(self):
        return to_core_contract(self)

    def to_dict(self) -> dict[str, Any]:
        payload = {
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
        payload["core_contract"] = self.to_core_contract().model_dump(mode="json")
        return payload


@dataclass(frozen=True)
class RevisionResult:
    output_path: Path
    log_path: Path
    revision_log: RevisionLog

    def to_core_contract(self):
        return to_core_contract(self)


def to_core_contract(value: RevisionLog | RevisionResult):
    """Represent revision validation in the shared audit-result contract."""
    from core.schema import AuditReport, to_core_contract as validate_core

    log = value.revision_log if isinstance(value, RevisionResult) else value
    status = str(log.status or "unknown").strip().lower()
    blockers = list(log.warnings) if status in {
        "blocked", "failed", "rejected", "integrity_failed"
    } else []
    for name, result in (log.package_integrity or {}).items():
        if result is False:
            blockers.append(f"Package integrity check failed: {name}")

    notes = [
        f"Revision status: {log.status}",
        f"Applied edits: {len(log.edits)}",
        f"Source: {log.source_path}",
        f"Output: {log.output_path}",
    ]
    if log.package_integrity:
        notes.append(f"Package integrity: {log.package_integrity}")
    if log.warnings and not blockers:
        notes.extend(str(item) for item in log.warnings)

    return validate_core({
        "blocking_items": list(dict.fromkeys(blockers)),
        "notes": notes,
        "reviewer": "revision_engine",
    }, AuditReport)
