"""Contract tests kept under core/ so pytest core/ is an acceptance check."""

import pytest
from pydantic import ValidationError

from core.schema import (
    AuditReport, EvidenceLedger, EvidenceMapping, PatentabilityDecision,
    PriorArtRecord, SubmissionState, SubmissionStep,
)


def test_evidence_ledger_json_round_trip():
    ledger = EvidenceLedger(mappings=[EvidenceMapping(
        source_id="paper-1", source_name="paper.pdf", page_number=4,
        formula_refs=["Eq. (2)"], figure_refs=["Fig. 3"],
        patent_feature_id="F-01", patent_feature="基于输入特征计算目标参数",
    )])
    restored = EvidenceLedger.model_validate_json(ledger.model_dump_json())
    assert restored.mappings[0].page_number == 4
    assert restored.mappings[0].formula_refs == ["Eq. (2)"]


def test_prior_art_similarity_is_normalized():
    record = PriorArtRecord(
        publication_number="WO2024123456A1", jurisdiction="WO", title="Example prior art",
        similarity=0.82, claims=["1. A method comprising ..."], conflict_features=["F-01"],
    )
    assert record.model_dump(mode="json")["similarity"] == 0.82
    with pytest.raises(ValidationError):
        PriorArtRecord(publication_number="X", jurisdiction="CN", title="bad", similarity=82)


def test_audit_report_has_explicit_decisions_and_blockers():
    report = AuditReport(
        novelty=PatentabilityDecision.SUPPORTED,
        inventiveness=PatentabilityDecision.UNCERTAIN,
        utility=PatentabilityDecision.SUPPORTED,
        duplicate_rate=12.5, grant_probability_score=0.61,
        blocking_items=["缺少实施例参数来源"],
    )
    assert report.blocking_items
    assert report.grant_probability_score == 0.61


def test_submission_handoff_requires_reason_and_matching_step():
    with pytest.raises(ValidationError):
        SubmissionState(waiting_for_human=True)
    state = SubmissionState(
        current_step=SubmissionStep.WAITING_HUMAN,
        waiting_for_human=True,
        human_handoff_reason="需要发明人确认申请人信息",
    )
    assert state.model_dump(mode="json")["waiting_for_human"] is True
