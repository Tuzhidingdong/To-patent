from __future__ import annotations

import json

from core.schema import PatentabilityDecision, SubmissionStep
from modules.cnipa_submit.state import SubmissionState as BrowserSubmissionState
from modules.cnipa_submit.state import to_core_contract as browser_to_core
from modules.drafting.models import (
    InventionPlan,
    SourceDocument,
    TechnicalFeature,
    to_core_contract as drafting_to_core,
)
from modules.global_audit.models import (
    AuditFinding as GlobalAuditFinding,
    AuditReport as GlobalAuditReport,
    PriorArtRecord as GlobalPriorArtRecord,
    to_core_contract as audit_to_core,
)
from modules.revision.models import RevisionLog, to_core_contract as revision_to_core


def test_drafting_plan_converts_sources_without_inventing_page_anchors():
    plan = InventionPlan(
        title="Example invention",
        source_documents=[
            SourceDocument(
                path="paper.pdf",
                name="paper.pdf",
                kind="paper",
                text="disclosure",
                sha256="a" * 64,
            )
        ],
        scientific_mechanisms=["mechanistic explanation"],
        technical_features=[
            TechnicalFeature("material", "a material feature", "paper.pdf")
        ],
        protection_candidates=[],
    )
    contract = drafting_to_core(plan)
    assert contract.case_id == "Example invention"
    assert contract.source_documents[0].source_name == "paper.pdf"
    assert contract.mappings == []
    assert plan.to_dict()["core_contract"]["source_documents"][0]["sha256"] == "a" * 64


def test_revision_log_converts_blocked_warnings_to_core_blockers():
    log = RevisionLog(
        source_path="input.docx",
        output_path="output.docx",
        status="blocked",
        warnings=["incremental audit incomplete"],
    )
    contract = revision_to_core(log)
    assert contract.blocking_items == ["incremental audit incomplete"]
    assert log.to_dict()["core_contract"]["reviewer"] == "revision_engine"


def test_global_audit_preserves_unknown_similarity_and_maps_high_novelty_risk():
    record = GlobalPriorArtRecord(
        publication_number="WO2024123456A1",
        title="Prior art title",
        jurisdiction="WO",
        source="WIPO",
        source_url="https://example.test/patent/WO2024123456A1",
    )
    contract = audit_to_core(record)
    assert contract.similarity is None
    assert contract.jurisdiction == "WO"

    report = GlobalAuditReport(
        proposal_title="Example",
        conclusion="风险过高拦截",
        executive_summary="A high-risk novelty finding exists.",
        findings=[
            GlobalAuditFinding(
                category="新颖性",
                severity="high",
                title="Novelty conflict",
                analysis="A single document discloses all features.",
            )
        ],
    )
    report_contract = audit_to_core(report)
    assert report_contract.novelty == PatentabilityDecision.NOT_SUPPORTED
    assert report.to_dict()["core_contract"]["blocking_items"]


def test_browser_state_persists_validated_contract_and_human_gate(tmp_path):
    state = BrowserSubmissionState(
        submission_id="test-submission",
        current_step="awaiting_human_finalization",
        uploaded_documents=["claims.docx"],
        pending_hitl=None,
    )
    contract = browser_to_core(state)
    assert contract.current_step == SubmissionStep.WAITING_HUMAN
    assert contract.waiting_for_human is True
    assert contract.human_handoff_reason

    state_path = tmp_path / "state.json"
    state.save(state_path)
    saved = json.loads(state_path.read_text(encoding="utf-8"))
    assert saved["core_contract"]["current_step"] == "waiting_human"
    restored = BrowserSubmissionState.load_or_create(state_path, "test-submission")
    assert restored.uploaded_documents == ["claims.docx"]
