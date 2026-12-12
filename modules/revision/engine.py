"""Audited DOCX revision orchestration and durable RevisionLog output."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Sequence

from core.audit_protocol import (
    AuditIntegrationError,
    PatentAuditGateway,
    load_global_audit_gateway,
    normalize_patent_record,
    to_mapping,
)
from .models import RevisionEdit, RevisionLog, RevisionResult
from .xml_editor import apply_docx_xml_edits


class RevisionAuditRejected(RuntimeError):
    """A proposed edit failed incremental prior-art or claim-support review."""


def _read_paragraph_texts(path: Path) -> list[str]:
    from lxml import etree
    import zipfile

    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with zipfile.ZipFile(path) as archive:
        root = etree.fromstring(archive.read("word/document.xml"))
    body = root.find(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}body")
    if body is None:
        return []
    return [
        "".join(paragraph.xpath(".//w:t/text()", namespaces=ns))
        for paragraph in body.xpath(".//w:p", namespaces=ns)
    ]


_CLAIMS_HEADING_RE = re.compile(
    r"^(?:(?:一、|二、)\s*)?权利要求书?$|^claims?$",
    re.IGNORECASE,
)


def _extract_claims(paragraphs: Sequence[str]) -> list[str]:
    claims: list[str] = []
    in_claims = False
    for paragraph in paragraphs:
        clean = paragraph.strip()
        if not clean:
            continue
        if _CLAIMS_HEADING_RE.fullmatch(clean):
            in_claims = True
            continue
        if in_claims and re.match(r"^\s*(?:\d+[.、)]|[（(]?\d+[）)])", clean):
            claims.append(clean)
        elif in_claims and ("说明书" in clean or "技术领域" in clean):
            break
    return claims


def _jsonable_record(item: Any) -> dict[str, Any]:
    record = normalize_patent_record(item)
    return {
        "jurisdiction": record.jurisdiction,
        "publication_number": record.publication_number,
        "title": record.title,
        "abstract": record.abstract,
        "url": record.url,
        "applicant": record.applicant,
        "publication_date": record.publication_date,
        "relevance_score": record.relevance_score,
    }


def _claim_support_mapping(item: Any) -> dict[str, Any]:
    data = to_mapping(item)
    supported = data.get("supported")
    if supported is None:
        supported = data.get("is_supported")
    if supported is None:
        supported = data.get("result")
    return {
        "claim": str(data.get("claim") or data.get("claim_text") or ""),
        "supported": bool(supported) if supported is not None else None,
        "evidence_ids": list(data.get("evidence_ids") or data.get("references") or []),
        "unsupported_features": list(data.get("unsupported_features") or []),
        "rationale": str(data.get("rationale") or data.get("reason") or ""),
    }


def revise_docx(
    source_path: str | Path,
    output_path: str | Path,
    edits: Sequence[RevisionEdit],
    auditor: PatentAuditGateway | None = None,
    jurisdictions: Sequence[str] = ("CN", "WO", "US", "EP", "JP", "KR"),
    duplicate_score_threshold: float = 0.95,
    claims_to_review: Sequence[str] | None = None,
    browser_search: bool | None = None,
    browser_cdp_url: str | None = None,
    browser_user_data_dir: str | None = None,
    browser_headed: bool | None = None,
) -> RevisionResult:
    """Revise a patent DOCX, run incremental audit, then publish only if it passes."""
    source = Path(source_path).expanduser().resolve()
    output = Path(output_path).expanduser().resolve()
    if source == output:
        raise ValueError("Output path must differ from source path; source documents are never overwritten.")

    output.parent.mkdir(parents=True, exist_ok=True)
    stage = output.with_name(output.stem + ".staged" + output.suffix)
    log_path = output.with_name(output.stem + ".revision-log.json")
    revision_log = RevisionLog(
        source_path=str(source),
        output_path=str(output),
        status="PENDING",
    )

    try:
        if auditor is None:
            auditor = load_global_audit_gateway(
                browser_search=browser_search,
                browser_cdp_url=browser_cdp_url,
                browser_user_data_dir=browser_user_data_dir,
                browser_headed=browser_headed,
            )
        applied, integrity = apply_docx_xml_edits(source, stage, edits)
        revision_log.edits = applied
        revision_log.package_integrity = integrity.to_dict()

        changed_text = "\n".join(
            f"原文：{item.before}\n修改：{item.after}\n理由：{item.reason}"
            for item in applied
        )
        incremental_hits = auditor.incremental_search(
            changed_text,
            jurisdictions=jurisdictions,
            limit=25,
        )
        hits = [_jsonable_record(item) for item in (incremental_hits or ())]
        revision_log.duplicate_hits = hits

        high_similarity = [
            hit for hit in hits
            if hit.get("relevance_score") is not None
            and hit["relevance_score"] >= duplicate_score_threshold
        ]
        if high_similarity:
            revision_log.status = "BLOCKED_DUPLICATE_RISK"
            raise RevisionAuditRejected(
                f"Incremental patent search returned {len(high_similarity)} high-similarity hit(s)."
            )
        if hits and any(hit.get("relevance_score") is None for hit in hits):
            revision_log.warnings.append(
                "部分增量检索命中未提供 relevance_score，需人工逐项复核其技术特征相似性。"
            )

        staged_paragraphs = _read_paragraph_texts(stage)
        claims = list(claims_to_review) if claims_to_review is not None else _extract_claims(staged_paragraphs)
        if not claims:
            revision_log.status = "BLOCKED_CLAIM_SUPPORT"
            raise RevisionAuditRejected(
                "未识别到权利要求文本；请在文档中保留权利要求章节，或通过 claims_to_review 显式提供权利要求。"
            )

        description_evidence = [
            {
                "source_type": "specification_paragraph",
                "paragraph_index": index,
                "text": text,
            }
            for index, text in enumerate(staged_paragraphs)
            if text.strip() and not re.search(r"权利要求|^\s*\d+[.、)]", text)
        ]
        support_raw = auditor.review_claim_support(claims, evidence=description_evidence)
        support = [_claim_support_mapping(item) for item in (support_raw or ())]
        revision_log.claim_support = support
        if len(support) < len(claims) or any(item["supported"] is not True for item in support):
            revision_log.status = "BLOCKED_CLAIM_SUPPORT"
            raise RevisionAuditRejected(
                "Claim support review was incomplete or found unsupported claim feature(s)."
            )

        output.unlink(missing_ok=True)
        stage.replace(output)
        revision_log.status = "APPROVED"
    except Exception as exc:
        stage.unlink(missing_ok=True)
        if revision_log.status == "PENDING":
            revision_log.status = "FAILED"
        revision_log.warnings.append(f"{type(exc).__name__}: {exc}")
        log_path.write_text(
            json.dumps(revision_log.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        if isinstance(exc, (RevisionAuditRejected, AuditIntegrationError)):
            raise
        raise
    else:
        log_path.write_text(
            json.dumps(revision_log.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return RevisionResult(output_path=output, log_path=log_path, revision_log=revision_log)
