"""Typed data models for paper-to-patent planning and drafting."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class SourceDocument:
    path: str
    name: str
    kind: str
    text: str
    sha256: str


@dataclass(frozen=True)
class TechnicalFeature:
    category: str
    text: str
    source: str
    confidence: float = 0.5
    page_number: int | None = None


@dataclass(frozen=True)
class PatentSearchItem:
    query: str
    feature: str
    results: tuple[dict[str, Any], ...] = ()


@dataclass
class InventionPlan:
    title: str
    source_documents: list[SourceDocument]
    scientific_mechanisms: list[str]
    technical_features: list[TechnicalFeature]
    protection_candidates: list[TechnicalFeature]
    patent_searches: list[PatentSearchItem] = field(default_factory=list)
    audit_status: str = "NOT_RUN"
    limitations: list[str] = field(default_factory=list)
    formulae: list[str] = field(default_factory=list)

    def to_core_contract(self):
        return to_core_contract(self)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["core_contract"] = self.to_core_contract().model_dump(mode="json")
        return payload


def to_core_contract(plan: InventionPlan):
    """Convert a drafting plan to the shared evidence-ledger contract."""
    from core.schema import EvidenceLedger, to_core_contract as validate_core

    source_rows = []
    source_lookup: dict[str, SourceDocument] = {}
    for index, document in enumerate(plan.source_documents, start=1):
        valid_sha = (
            document.sha256
            if len(document.sha256) == 64
            and all(character in "0123456789abcdefABCDEF" for character in document.sha256)
            else None
        )
        source_id = valid_sha or f"source-{index}"
        source_rows.append({
            "source_id": source_id,
            "source_name": document.name or document.path,
            "document_type": document.kind or "unknown",
            "sha256": valid_sha,
        })
        source_lookup[document.path] = document
        source_lookup[document.name] = document

    mappings = []
    features = [*plan.technical_features, *plan.protection_candidates]
    for index, feature in enumerate(features, start=1):
        document = source_lookup.get(feature.source)
        page_number = getattr(feature, "page_number", None)
        if document is None or page_number is None:
            continue
        mappings.append({
            "source_id": document.sha256 if len(document.sha256) == 64 else feature.source,
            "source_name": document.name or document.path,
            "page_number": page_number,
            "patent_feature_id": f"feature-{index}",
            "patent_feature": feature.text,
            "relation": "direct",
            "notes": f"category={feature.category}; confidence={feature.confidence:.3f}",
        })

    return validate_core({
        "case_id": plan.title or None,
        "source_documents": source_rows,
        "mappings": mappings,
    }, EvidenceLedger)


@dataclass(frozen=True)
class DrawingSpec:
    number: int
    caption: str
    node_labels: tuple[str, ...] = ()
    nodes: tuple[dict[str, Any], ...] = ()
    edges: tuple[dict[str, Any], ...] = ()
    orientation: str = "horizontal"
    figure_type: str = "flowchart"
    source_image: str | None = None


@dataclass
class PatentDraft:
    title: str
    claims: list[str]
    description_paragraphs: list[str]
    abstract: str
    formulas: list[str] = field(default_factory=list)
    drawings: list[DrawingSpec] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    specification_sections: dict[str, list[str]] = field(default_factory=dict)
    formula_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class FiveBookBundle:
    claims: Path
    description: Path
    abstract: Path
    drawings: Path
    abstract_drawing: Path
    figure_files: tuple[Path, ...]
    validation_report: Path | None = None
    submission_drawings: tuple[Path, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "claims": str(self.claims),
            "description": str(self.description),
            "abstract": str(self.abstract),
            "drawings": str(self.drawings),
            "abstract_drawing": str(self.abstract_drawing),
            "figure_files": [str(path) for path in self.figure_files],
            "submission_drawings": [str(path) for path in self.submission_drawings],
            "validation_report": (
                str(self.validation_report) if self.validation_report else ""
            ),
        }
