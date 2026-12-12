"""Durable, atomic checkpoints for resumable CNIPA submissions."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class SubmissionState:
    submission_id: str
    current_step: str = "started"
    completed_steps: list[str] = field(default_factory=list)
    uploaded_documents: list[str] = field(default_factory=list)
    uploaded_drawings: list[str] = field(default_factory=list)
    preflight_result: str | None = None
    pending_hitl: str | None = None
    hitl_acknowledgements: list[str] = field(default_factory=list)
    screenshots: list[str] = field(default_factory=list)
    history: list[dict[str, Any]] = field(default_factory=list)
    updated_at: str = field(default_factory=_utc_now)

    @classmethod
    def load_or_create(cls, path: str | Path, submission_id: str) -> "SubmissionState":
        state_path = Path(path)
        if not state_path.exists():
            return cls(submission_id=submission_id)
        data = json.loads(state_path.read_text(encoding="utf-8"))
        data.pop("core_contract", None)
        state = cls(**data)
        if state.submission_id != submission_id:
            raise ValueError(
                f"State file belongs to submission {state.submission_id!r}, "
                f"not {submission_id!r}. Use a separate --state file."
            )
        return state

    def save(self, path: str | Path) -> None:
        state_path = Path(path)
        state_path.parent.mkdir(parents=True, exist_ok=True)
        self.updated_at = _utc_now()
        payload_data = asdict(self)
        payload_data["core_contract"] = self.to_core_contract().model_dump(mode="json")
        payload = json.dumps(payload_data, ensure_ascii=False, indent=2)
        fd, temporary_name = tempfile.mkstemp(
            prefix=f".{state_path.name}.", suffix=".tmp", dir=state_path.parent
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(payload)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_name, state_path)
        finally:
            if os.path.exists(temporary_name):
                os.unlink(temporary_name)

    def to_core_contract(self):
        return to_core_contract(self)

    def has_step(self, step: str) -> bool:
        return step in self.completed_steps

    def mark_step(self, step: str, state_path: str | Path, **details: Any) -> None:
        if step not in self.completed_steps:
            self.completed_steps.append(step)
        self.current_step = step
        self.history.append({"event": "step_completed", "step": step, "at": _utc_now(), **details})
        self.save(state_path)

    def mark_uploaded(
        self, collection: str, key: str, state_path: str | Path
    ) -> None:
        if collection not in {"uploaded_documents", "uploaded_drawings"}:
            raise ValueError(f"Unsupported upload collection: {collection}")
        values = getattr(self, collection)
        if key not in values:
            values.append(key)
        self.current_step = collection
        self.history.append({"event": "file_uploaded", "collection": collection, "key": key, "at": _utc_now()})
        self.save(state_path)

    def add_screenshot(self, screenshot: str, state_path: str | Path) -> None:
        self.screenshots.append(screenshot)
        self.save(state_path)

    def begin_hitl(self, checkpoint: str, state_path: str | Path) -> None:
        self.pending_hitl = checkpoint
        self.history.append({"event": "hitl_wait_started", "checkpoint": checkpoint, "at": _utc_now()})
        self.save(state_path)

    def finish_hitl(self, checkpoint: str, state_path: str | Path) -> None:
        if checkpoint not in self.hitl_acknowledgements:
            self.hitl_acknowledgements.append(checkpoint)
        self.pending_hitl = None
        self.history.append({"event": "hitl_acknowledged", "checkpoint": checkpoint, "at": _utc_now()})
        self.save(state_path)


def to_core_contract(state: SubmissionState):
    """Map browser checkpoints to the canonical filing-state contract."""
    from core.schema import (
        SubmissionState as CoreSubmissionState,
        SubmissionStep,
        UploadedFile,
        to_core_contract as validate_core,
    )

    raw_step = str(state.current_step or "started").lower()
    waiting = bool(state.pending_hitl) or raw_step in {
        "awaiting_human_finalization", "waiting_human"
    }
    if waiting:
        step = SubmissionStep.WAITING_HUMAN
    elif raw_step in {"failed", "error"}:
        step = SubmissionStep.FAILED
    elif raw_step == "rejected":
        step = SubmissionStep.REJECTED
    elif raw_step == "submitted":
        step = SubmissionStep.SUBMITTED
    elif raw_step == "accepted":
        step = SubmissionStep.ACCEPTED
    elif raw_step in {
        "five_documents_uploaded", "drawings_uploaded",
        "uploaded_documents", "uploaded_drawings"
    }:
        step = SubmissionStep.UPLOADING
    elif raw_step in {"preflight_completed", "draft_saved"}:
        step = SubmissionStep.READY_TO_UPLOAD
    elif raw_step in {"started", "not_started"}:
        step = SubmissionStep.NOT_STARTED
    else:
        step = SubmissionStep.PREPARING

    uploaded = [
        UploadedFile(filename=name, document_type="application_document")
        for name in state.uploaded_documents
    ]
    uploaded.extend(
        UploadedFile(filename=name, document_type="drawing")
        for name in state.uploaded_drawings
    )
    reason = None
    if waiting:
        reason = state.pending_hitl or (
            "Final submission, payment, and signature require explicit applicant action."
        )
    return validate_core({
        "application_id": state.submission_id,
        "current_step": step,
        "uploaded_files": uploaded,
        "waiting_for_human": waiting,
        "human_handoff_reason": reason,
        "updated_at": state.updated_at,
    }, CoreSubmissionState)

