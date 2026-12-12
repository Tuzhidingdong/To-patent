from __future__ import annotations

import sys
import types
from dataclasses import dataclass

import pytest

from core.audit_protocol import AuditIntegrationError, load_global_audit_gateway


@dataclass
class FakePriorArt:
    publication_number: str
    title: str = "Prior art title"
    abstract: str = "Prior art abstract"
    jurisdiction: str = "CN"
    source_url: str = "https://example.test/patent"
    applicants: tuple[str, ...] = ("Example applicant",)
    publication_date: str = "2024-01-01"


@dataclass
class FakeFinding:
    category: str
    severity: str
    analysis: str


@dataclass
class FakeReport:
    prior_art: list
    search_status: list
    dedup_summary: dict
    findings: list


def _install_fake_global_audit(monkeypatch, *, search_status=None):
    module = types.ModuleType("modules.global_audit")

    class TechnicalProposal:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    class IndependentPatentExaminer:
        def examine(self, proposal, prior_art=()):
            return FakeReport(
                prior_art=[],
                search_status=[],
                dedup_summary={},
                findings=[
                    FakeFinding(
                        category="权利要求支持",
                        severity="low" if "支持证据" in proposal.description else "high",
                        analysis="fixture support check",
                    )
                ],
            )

    def run_global_audit(proposal, max_results_per_provider=25):
        assert proposal.technical_solution
        return FakeReport(
            prior_art=[FakePriorArt("CN123456A")],
            search_status=search_status or [{"provider": "CNIPA", "status": "ok"}],
            dedup_summary={
                "top_matches": [{
                    "publication_number": "CN123456A",
                    "overall_similarity": 0.73,
                }]
            },
            findings=[],
        )

    module.TechnicalProposal = TechnicalProposal
    module.IndependentPatentExaminer = IndependentPatentExaminer
    module.run_global_audit = run_global_audit
    monkeypatch.setitem(sys.modules, "modules.global_audit", module)
    monkeypatch.delitem(sys.modules, "modules.global_audit.gateway", raising=False)
    return module


def test_loads_actual_global_audit_runner_contract(monkeypatch):
    _install_fake_global_audit(monkeypatch)
    gateway = load_global_audit_gateway()

    records = gateway.search("电极材料热处理", ("CN", "WO"), limit=10)
    assert len(records) == 1
    assert records[0]["publication_number"] == "CN123456A"
    assert records[0]["relevance_score"] == 0.73
    assert records[0]["applicant"] == "Example applicant"

    support = gateway.review_claim_support(
        ["一种材料制备方法"],
        [{"paragraph_index": 1, "text": "支持证据：材料制备方法"}],
    )
    assert support[0]["supported"] is True


def test_search_rejects_all_portal_only_results(monkeypatch):
    _install_fake_global_audit(
        monkeypatch,
        search_status=[{"provider": "CNIPA", "status": "portal_only"}],
    )
    gateway = load_global_audit_gateway()
    with pytest.raises(AuditIntegrationError):
        gateway.search("sample feature", ("CN",), limit=5)
