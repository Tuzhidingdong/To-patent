"""Stable, JSON-serializable contracts for independent patent audit."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


def _strings(values: Iterable[Any] | None) -> list[str]:
    if not values:
        return []
    return [str(value).strip() for value in values if str(value).strip()]


@dataclass(slots=True)
class TechnicalProposal:
    """Only technical disclosure supplied to the independent examiner.

    No drafting-session state, author prompts, or generated draft context is
    accepted here. The examiner operates from the invention disclosure alone.
    """

    title: str
    technical_field: str = ""
    technical_problem: str = ""
    technical_solution: str = ""
    beneficial_effects: str = ""
    claims: list[str] = field(default_factory=list)
    description: str = ""
    core_features: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    ipc: list[str] = field(default_factory=list)
    cpc: list[str] = field(default_factory=list)
    industrial_applicability: str = ""
    utility_statement: str = ""
    formal_issues: list[str] = field(default_factory=list)
    language: str = "zh"

    def __post_init__(self) -> None:
        self.title = str(self.title or "").strip()
        for name in ("technical_field", "technical_problem", "technical_solution",
                     "beneficial_effects", "description", "industrial_applicability",
                     "utility_statement", "language"):
            setattr(self, name, str(getattr(self, name) or "").strip())
        for name in ("claims", "core_features", "keywords", "ipc", "cpc", "formal_issues"):
            setattr(self, name, _strings(getattr(self, name)))

    @property
    def independent_claims(self) -> list[str]:
        """Return claims which do not appear to be dependent claims."""
        independent: list[str] = []
        for index, claim in enumerate(self.claims, start=1):
            if index == 1 or not _DEPENDENCY_RE.search(claim):
                independent.append(claim)
        return independent or self.claims[:1]

    def disclosure_text(self) -> str:
        parts = [
            self.title, self.technical_field, self.technical_problem,
            self.technical_solution, self.beneficial_effects,
            " ".join(self.claims), self.description,
        ]
        return "\n".join(part for part in parts if part)


try:
    import re as _re
    _DEPENDENCY_RE = _re.compile(
        r"(?:根据|按照|如权利要求|权利要求\s*\d+|according to claim|claim\s+\d+)",
        _re.IGNORECASE,
    )
except Exception:  # pragma: no cover - defensive import fallback
    _DEPENDENCY_RE = None


@dataclass(slots=True)
class PriorArtRecord:
    """Normalized bibliographic and technical data for one prior-art document."""

    publication_number: str
    title: str = ""
    abstract: str = ""
    claims: list[str] = field(default_factory=list)
    publication_date: str = ""
    jurisdiction: str = ""
    source: str = ""
    source_url: str = ""
    inventors: list[str] = field(default_factory=list)
    applicants: list[str] = field(default_factory=list)
    ipc: list[str] = field(default_factory=list)
    cpc: list[str] = field(default_factory=list)
    family_ids: list[str] = field(default_factory=list)
    technical_features: list[str] = field(default_factory=list)
    raw_metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.publication_number = str(self.publication_number or "").strip()
        for name in ("title", "abstract", "publication_date", "jurisdiction",
                     "source", "source_url"):
            setattr(self, name, str(getattr(self, name) or "").strip())
        for name in ("claims", "inventors", "applicants", "ipc", "cpc",
                     "family_ids", "technical_features"):
            setattr(self, name, _strings(getattr(self, name)))
        self.raw_metadata = dict(self.raw_metadata or {})

    @property
    def canonical_publication_number(self) -> str:
        return "".join(ch for ch in self.publication_number.upper() if ch.isalnum())

    def to_core_contract(self):
        return to_core_contract(self)

    @classmethod
    def from_mapping(cls, data: dict[str, Any], *, source: str = "") -> "PriorArtRecord":
        """Map heterogeneous provider fields into the shared record contract."""
        def pick(*keys: str, default: Any = "") -> Any:
            for key in keys:
                value = data.get(key)
                if value not in (None, "", []):
                    return value
            return default

        number = pick("publication_number", "publicationNumber", "document_number",
                      "doc_number", "publication_id", "patent_id", "number", "id")
        if not number:
            number = pick("application_number", "applicationNumber")
        return cls(
            publication_number=str(number),
            title=str(pick("title", "invention_title", "patent_title", "publication_title")),
            abstract=str(pick("publication_abstract", "abstract", "patent_abstract", "summary")),
            claims=_strings(pick("claims", "claim_text", default=[])),
            publication_date=str(pick("publication_date", "date", "patent_date")),
            jurisdiction=str(pick("jurisdiction", "country", "country_code")),
            source=str(pick("source", default=source)),
            source_url=str(pick("source_url", "url", "link")),
            inventors=_strings(pick("inventors", "inventor", default=[])),
            applicants=_strings(pick("applicants", "assignees", "applicant", default=[])),
            ipc=_strings(pick("ipc", "ipc_symbols", default=[])),
            cpc=_strings(pick("cpc", "cpc_symbols", default=[])),
            family_ids=_strings(pick("family_ids", "family", default=[])),
            technical_features=_strings(pick("technical_features", "features", default=[])),
            raw_metadata={k: v for k, v in data.items()
                          if k not in {"claims", "claim_text", "publication_abstract", "abstract", "patent_abstract"}},
        )


@dataclass(slots=True)
class AuditFinding:
    category: str
    severity: str
    title: str
    analysis: str
    evidence: list[str] = field(default_factory=list)
    recommendation: str = ""
    legal_basis: str = ""

    def __post_init__(self) -> None:
        self.evidence = _strings(self.evidence)


@dataclass(slots=True)
class AuditReport:
    proposal_title: str
    conclusion: str
    executive_summary: str
    findings: list[AuditFinding] = field(default_factory=list)
    prior_art: list[PriorArtRecord] = field(default_factory=list)
    search_status: list[dict[str, Any]] = field(default_factory=list)
    dedup_summary: dict[str, Any] = field(default_factory=dict)
    recommendations: list[str] = field(default_factory=list)
    independent_review: bool = True
    limitations: list[str] = field(default_factory=list)
    generated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_core_contract(self):
        return to_core_contract(self)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["core_contract"] = self.to_core_contract().model_dump(mode="json")
        return payload

    def to_json(self, *, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    def to_markdown(self) -> str:
        labels = {
            "建议提交": "建议提交",
            "需规避修改": "需规避修改",
            "风险过高拦截": "风险过高拦截",
        }
        lines = [
            f"# 独立专利审查意见书：{self.proposal_title or '未命名技术方案'}",
            "",
            f"**审查结论：{labels.get(self.conclusion, self.conclusion)}**",
            "",
            f"**审查时间（UTC）：** {self.generated_at}",
            "",
            "## 一、总体意见",
            "",
            self.executive_summary,
            "",
            "## 二、主要审查意见",
            "",
        ]
        if self.findings:
            for index, finding in enumerate(self.findings, start=1):
                lines.extend([
                    f"### {index}. [{finding.severity}] {finding.title}",
                    "",
                    f"**审查维度：** {finding.category}",
                    "",
                    finding.analysis,
                ])
                if finding.legal_basis:
                    lines.extend(["", f"**依据：** {finding.legal_basis}"])
                if finding.evidence:
                    lines.extend(["", "**证据/比对：**"] + [f"- {item}" for item in finding.evidence])
                if finding.recommendation:
                    lines.extend(["", f"**修改建议：** {finding.recommendation}"])
                lines.append("")
        else:
            lines.extend(["未发现明确的高风险事项；仍需结合正式检索结果与完整申请文件复核。", ""])
        lines.extend(["## 三、检索命中摘要", ""])
        if self.prior_art:
            for record in self.prior_art:
                lines.append(
                    f"- {record.publication_number or '公开号待核'} — {record.title or '标题缺失'} "
                    f"({record.jurisdiction or '国家/地区未标注'}；{record.source or '来源未知'})"
                )
                if record.source_url:
                    lines.append(f"  - {record.source_url}")
        else:
            lines.append("当前没有可供实质比对的已归一化专利文献。未命中不等于不存在相关现有技术。")
        lines.extend(["", "## 四、检索源状态", ""])
        for status in self.search_status:
            lines.append(
                f"- {status.get('provider', 'unknown')}: {status.get('status', 'unknown')} "
                f"({status.get('record_count', 0)} 条；{status.get('elapsed_seconds', 0):.2f}s)"
            )
            if status.get("error"):
                lines.append(f"  - 说明：{status['error']}")
            if status.get("search_url"):
                lines.append(f"  - 检索入口：{status['search_url']}")
        lines.extend(["", "## 五、建议修改/补强", ""])
        if self.recommendations:
            lines.extend(f"- {item}" for item in self.recommendations)
        else:
            lines.append("无额外修改建议。")
        if self.limitations:
            lines.extend(["", "## 六、审查边界与限制", ""])
            lines.extend(f"- {item}" for item in self.limitations)
        lines.extend([
            "",
            "> 本意见书为基于现有输入与公开检索结果生成的辅助性预审，不构成专利代理或法律意见；",
            "> 正式提交前应由具备相应资质的专利代理师/律师核验检索完整性、法律状态和权利要求解释。",
            "",
        ])
        return "\n".join(lines)

    def write_outputs(self, output_dir: str | Path) -> tuple[Path, Path]:
        directory = Path(output_dir)
        directory.mkdir(parents=True, exist_ok=True)
        json_path = directory / "audit_report.json"
        markdown_path = directory / "audit_report.md"
        json_path.write_text(self.to_json() + "\n", encoding="utf-8")
        markdown_path.write_text(self.to_markdown(), encoding="utf-8")
        return json_path, markdown_path


def to_core_contract(value: PriorArtRecord | AuditReport):
    """Convert global-audit domain records to strict shared core contracts."""
    from core.schema import (
        AuditReport as CoreAuditReport,
        PatentabilityDecision,
        PriorArtRecord as CorePriorArtRecord,
        to_core_contract as validate_core,
    )

    def parse_datetime(raw: Any):
        if not raw:
            return None
        if isinstance(raw, datetime):
            return raw
        try:
            return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None

    if isinstance(value, PriorArtRecord):
        metadata = value.raw_metadata or {}
        raw_score = next(
            (metadata.get(key) for key in (
                "similarity", "overall_similarity", "relevance_score", "score"
            ) if metadata.get(key) is not None),
            None,
        )
        try:
            score = float(raw_score) if raw_score is not None else None
        except (TypeError, ValueError):
            score = None
        if score is not None and not 0.0 <= score <= 1.0:
            score = None
        url = value.source_url if value.source_url.startswith(("https://", "http://")) else None
        return validate_core({
            "publication_number": value.publication_number,
            "jurisdiction": value.jurisdiction or None,
            "title": value.title or "(title unavailable)",
            "abstract": value.abstract,
            "claims": value.claims,
            "similarity": score,
            "conflict_features": value.technical_features,
            "publication_date": parse_datetime(value.publication_date),
            "source_url": url,
            "search_source": value.source or None,
        }, CorePriorArtRecord)

    if isinstance(value, AuditReport):
        def decision(terms: tuple[str, ...]):
            matched = [
                item for item in value.findings
                if any(term.casefold() in item.category.casefold() for term in terms)
            ]
            if not matched:
                return PatentabilityDecision.NOT_ASSESSED
            severities = {str(item.severity).casefold() for item in matched}
            if severities.intersection({"high", "critical", "严重", "高"}):
                return PatentabilityDecision.NOT_SUPPORTED
            if severities.intersection({"low", "info", "低", "提示"}):
                return PatentabilityDecision.SUPPORTED
            return PatentabilityDecision.UNCERTAIN

        duplicate_rate = None
        for key in ("duplicate_rate", "duplicate_percentage", "duplicate_rate_percent"):
            try:
                candidate = float(value.dedup_summary.get(key))
            except (TypeError, ValueError):
                continue
            if 0.0 <= candidate <= 100.0:
                duplicate_rate = candidate
                break
        blockers = [
            f"{item.title}: {item.analysis}".strip(": ")
            for item in value.findings
            if str(item.severity).casefold() in {"high", "critical", "严重", "高"}
        ]
        notes = [value.executive_summary] if value.executive_summary else []
        notes.extend(value.recommendations)
        notes.extend(value.limitations)
        payload = {
            "novelty": decision(("新颖性", "novelty")),
            "inventiveness": decision(("创造性", "inventive step", "inventiveness")),
            "utility": decision(("工业实用性", "实用性", "industrial applicability", "utility")),
            "duplicate_rate": duplicate_rate,
            "blocking_items": blockers,
            "notes": notes,
            "reviewer": "IndependentPatentExaminer",
        }
        reviewed_at = parse_datetime(value.generated_at)
        if reviewed_at is not None:
            payload["reviewed_at"] = reviewed_at
        return validate_core(payload, CoreAuditReport)

    raise TypeError(f"Unsupported global audit value: {type(value).__name__}")
