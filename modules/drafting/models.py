"""Typed data models shared by patent drafting and export."""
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

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

@dataclass(frozen=True)
class DrawingSpec:
    number: int
    caption: str
    node_labels: tuple[str, ...] = ()

@dataclass
class PatentDraft:
    title: str
    claims: list[str]
    description_paragraphs: list[str]
    abstract: str
    formulas: list[str] = field(default_factory=list)
    drawings: list[DrawingSpec] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)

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
            "validation_report": str(self.validation_report) if self.validation_report else "",
        }
