"""Shared, versionable data contracts for the To-patent workflow."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ContractModel(BaseModel):
    """Base class for strict, JSON-serializable cross-module contracts."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, validate_assignment=True)




ContractT = TypeVar("ContractT", bound="ContractModel")


def to_core_contract(value: Any, contract_type: type[ContractT]) -> ContractT:
    """Normalize a module object and validate it against a canonical core schema."""
    if isinstance(value, contract_type):
        return value
    if isinstance(value, Mapping):
        payload = dict(value)
    elif isinstance(value, BaseModel):
        payload = value.model_dump(mode="python")
    elif is_dataclass(value) and not isinstance(value, type):
        payload = asdict(value)
    elif callable(getattr(value, "to_dict", None)):
        payload = value.to_dict()
    else:
        raise TypeError(
            f"Cannot convert {type(value).__name__} to {contract_type.__name__}: "
            "expected a mapping, dataclass, Pydantic model, or to_dict() object."
        )
    if not isinstance(payload, Mapping):
        raise TypeError("Core contract payload must be a mapping.")
    nested = payload.get("core_contract")
    if isinstance(nested, Mapping):
        payload = dict(nested)
    return contract_type.model_validate(dict(payload))


class EvidenceRelation(str, Enum):
    DIRECT = "direct"
    DERIVED = "derived"
    PARTIAL = "partial"
    CONTEXTUAL = "contextual"


class EvidenceMapping(ContractModel):
    """A source anchor mapped to one patent technical feature."""

    source_id: str = Field(min_length=1, description="Stable identifier of the source document")
    source_name: str = Field(min_length=1, description="Paper or supporting-material filename/title")
    page_number: int = Field(ge=1, description="1-based page number in the source")
    formula_refs: list[str] = Field(default_factory=list, description="Equation labels, e.g. Eq. (3)")
    figure_refs: list[str] = Field(default_factory=list, description="Figure labels, e.g. Fig. 2")
    patent_feature_id: str = Field(min_length=1, description="Stable feature identifier in the draft")
    patent_feature: str = Field(min_length=1, description="Mapped technical feature wording")
    relation: EvidenceRelation = EvidenceRelation.DIRECT
    evidence_excerpt: Optional[str] = Field(default=None, description="Short source excerpt supporting the mapping")
    notes: Optional[str] = None


class EvidenceSource(ContractModel):
    """Source document metadata without implying an unverified page anchor."""

    source_id: str = Field(min_length=1)
    source_name: str = Field(min_length=1)
    document_type: str = Field(default="unknown", min_length=1)
    sha256: Optional[str] = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")


class EvidenceLedger(ContractModel):
    """Bidirectional traceability between source documents and patent features."""

    case_id: Optional[str] = None
    source_documents: list[EvidenceSource] = Field(default_factory=list)
    mappings: list[EvidenceMapping] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_utc_now)
    updated_at: datetime = Field(default_factory=_utc_now)


class PriorArtRecord(ContractModel):
    """One global prior-art hit used for feature-level comparison."""

    publication_number: str = Field(min_length=1, description="Publication number, e.g. WO2024...")
    jurisdiction: Optional[str] = Field(default=None, min_length=2, max_length=3, description="ISO country/region code when known")
    title: str = Field(min_length=1)
    abstract: str = ""
    claims: list[str] = Field(default_factory=list, description="Relevant claims or claim excerpts")
    similarity: Optional[float] = Field(default=None, ge=0.0, le=1.0, description="Normalized similarity in [0, 1], null when unknown")
    conflict_features: list[str] = Field(default_factory=list)
    publication_date: Optional[datetime] = None
    source_url: Optional[HttpUrl] = None
    search_source: Optional[str] = None


class PatentabilityDecision(str, Enum):
    SUPPORTED = "supported"
    NOT_SUPPORTED = "not_supported"
    UNCERTAIN = "uncertain"
    NOT_ASSESSED = "not_assessed"


class AuditReport(ContractModel):
    """Independent, draft-level review result; not a legal opinion."""

    novelty: PatentabilityDecision = PatentabilityDecision.NOT_ASSESSED
    inventiveness: PatentabilityDecision = PatentabilityDecision.NOT_ASSESSED
    utility: PatentabilityDecision = PatentabilityDecision.NOT_ASSESSED
    duplicate_rate: Optional[float] = Field(default=None, ge=0.0, le=100.0, description="Percentage")
    grant_probability_score: Optional[float] = Field(default=None, ge=0.0, le=1.0, description="Heuristic score in [0, 1]")
    blocking_items: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    reviewed_at: datetime = Field(default_factory=_utc_now)
    reviewer: Optional[str] = None


class SubmissionStep(str, Enum):
    NOT_STARTED = "not_started"
    PREPARING = "preparing"
    VALIDATING = "validating"
    READY_TO_UPLOAD = "ready_to_upload"
    UPLOADING = "uploading"
    WAITING_HUMAN = "waiting_human"
    SUBMITTED = "submitted"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    FAILED = "failed"


class UploadedFile(ContractModel):
    filename: str = Field(min_length=1)
    local_path: Optional[str] = None
    document_type: Optional[str] = None
    sha256: Optional[str] = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")
    remote_file_id: Optional[str] = None
    uploaded_at: Optional[datetime] = None


class SubmissionState(ContractModel):
    """CNIPA filing progress with explicit human-handoff tracking."""

    application_id: Optional[str] = None
    current_step: SubmissionStep = SubmissionStep.NOT_STARTED
    uploaded_files: list[UploadedFile] = Field(default_factory=list)
    waiting_for_human: bool = False
    human_handoff_reason: Optional[str] = None
    last_error: Optional[str] = None
    updated_at: datetime = Field(default_factory=_utc_now)

    @model_validator(mode="after")
    def require_handoff_reason(self) -> "SubmissionState":
        if self.waiting_for_human and not (self.human_handoff_reason or "").strip():
            raise ValueError("human_handoff_reason is required when waiting_for_human is true")
        if self.waiting_for_human and self.current_step != SubmissionStep.WAITING_HUMAN:
            raise ValueError("current_step must be waiting_human when waiting_for_human is true")
        return self
