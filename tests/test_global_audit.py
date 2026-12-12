from __future__ import annotations

import json
import time
from pathlib import Path

from modules.global_audit.dedup import DedupEngine
from modules.global_audit.examiner import IndependentPatentExaminer
from modules.global_audit.models import PriorArtRecord, TechnicalProposal
from modules.global_audit.runner import GlobalAuditRunner
from modules.global_audit.searchers import (
    AdapterResponse, CNIPAAdapter, PatentSearchQuery, SearchAdapter, SearchCoordinator,
)
from modules.global_audit.searchers.http import HttpResponse


class FakeAdapter(SearchAdapter):
    def __init__(self, provider, records, delay=0.0):
        self.provider = provider
        self.records = records
        self.delay = delay

    def search(self, query):
        time.sleep(self.delay)
        return AdapterResponse(
            self.provider, "ok", self.records, elapsed_seconds=self.delay,
            search_url="https://example.test/search",
        )


class FakeTransport:
    def __init__(self, body):
        self.body = body
        self.requested_url = ""

    def get(self, url, *, headers=None, timeout=8.0):
        self.requested_url = url
        return HttpResponse(200, self.body, {"content-type": "text/html"}, url)


def proposal():
    return TechnicalProposal(
        title="锂离子电池温控模块",
        technical_field="电池热管理",
        technical_problem="降低电池模组温差",
        technical_solution="温度传感器根据电芯温度控制液冷板流量",
        beneficial_effects="提高电池模组温度均匀性并延长循环寿命",
        claims=[
            "1. 一种电池温控模块，包括温度传感器和液冷板，所述温度传感器用于控制冷却液流量。",
            "2. 根据权利要求1所述的电池温控模块，其中设置有流量调节阀。",
        ],
        description=(
            "本发明涉及一种电池温控模块，包括温度传感器、液冷板和流量调节阀。"
            "温度传感器检测电芯温度，并根据检测值控制冷却液流量，从而降低模组温差。"
            "该模块能够安装于电池包生产线和储能系统中，具有可重复制造和使用的工业价值。"
        ),
        core_features=["温度传感器根据电芯温度控制液冷板流量"],
        keywords=["锂离子电池", "热管理"],
        ipc=["H01M10/613"],
        cpc=["H01M10/625"],
        industrial_applicability="适用于动力电池包和储能电池系统的热管理制造与使用。",
    )


def test_bilingual_expansion_and_ipc_cpc_expression():
    query = PatentSearchQuery.from_proposal(proposal())
    terms = query.terms()
    assert "锂离子电池" in terms
    assert "lithium-ion battery" in terms
    expression = query.boolean_expression()
    assert "H01M10/613" in expression
    assert "H01M10/625" in expression
    assert " OR " in expression


def test_parallel_search_deduplicates_publication_number():
    first = PriorArtRecord(
        publication_number="CN123456A", title="电池温控模块",
        source="provider-a", source_url="https://a.test/patent/CN123456A",
    )
    second = PriorArtRecord(
        publication_number="CN 123456 A", title="电池温控模块",
        abstract="通过传感器调节冷却液流量",
        source="provider-b", source_url="https://b.test/patent/CN123456A",
    )
    coordinator = SearchCoordinator([
        FakeAdapter("provider-a", [first], delay=0.08),
        FakeAdapter("provider-b", [second], delay=0.08),
    ])
    started = time.monotonic()
    records, statuses = coordinator.search(
        PatentSearchQuery.from_proposal(proposal()), timeout_seconds=2
    )
    elapsed = time.monotonic() - started
    assert len(records) == 1
    assert records[0].abstract == second.abstract
    assert {item["provider"] for item in statuses} == {"provider-a", "provider-b"}
    assert elapsed < 0.5


def test_dedup_reports_keyword_and_feature_metrics_without_fake_semantic_score():
    target = proposal()
    record = PriorArtRecord(
        publication_number="US20240000001A1",
        title=target.title,
        abstract=target.technical_solution,
        technical_features=list(target.core_features),
        source="mock",
    )
    matches = DedupEngine().compare(target, [record])
    assert matches
    assert matches[0].keyword_overlap > 0
    assert matches[0].feature_coverage == 1
    assert matches[0].semantic_similarity is None
    assert matches[0].risk_band == "high"


def test_embedding_similarity_is_reported_only_when_provider_is_configured():
    record = PriorArtRecord(
        publication_number="EP1234567A1", title="battery temperature control",
        abstract="temperature sensor and liquid cooling plate",
    )
    engine = DedupEngine(embedding_provider=lambda texts: [[1.0, 0.0] for _ in texts])
    match = engine.compare(proposal(), [record])[0]
    assert match.semantic_similarity == 1.0


def test_strict_examiner_blocks_single_document_full_feature_overlap():
    target = proposal()
    record = PriorArtRecord(
        publication_number="CN123456A",
        title=target.title,
        abstract=target.technical_solution,
        claims=list(target.claims[:1]),
        technical_features=list(target.core_features),
        publication_date="2020-01-01",
        jurisdiction="CN",
        source="mock",
        source_url="https://example.test/patent/CN123456A",
    )
    report = IndependentPatentExaminer().examine(target, [record])
    assert report.independent_review is True
    assert report.conclusion == "风险过高拦截"
    assert any(f.category == "新颖性" and f.severity == "high" for f in report.findings)
    assert any("三步法" in f.analysis for f in report.findings if f.category == "创造性")


def test_no_search_hits_are_reported_as_insufficient_evidence():
    report = IndependentPatentExaminer().examine(
        proposal(), [], search_status=[{"provider": "mock", "status": "portal_only"}]
    )
    assert report.conclusion == "需规避修改"
    assert any(f.category == "检索完整性" and f.severity == "unknown" for f in report.findings)


def test_runner_writes_json_and_markdown_reports(tmp_path: Path):
    target = proposal()
    fake_record = PriorArtRecord(
        publication_number="WO2020000001A1", title="Related battery cooling system",
        source="mock", source_url="https://example.test/patent/WO2020000001A1",
    )
    runner = GlobalAuditRunner(
        coordinator=SearchCoordinator([FakeAdapter("mock", [fake_record])])
    )
    report = runner.run(target, output_dir=tmp_path, timeout_seconds=2)
    json_path = tmp_path / "audit_report.json"
    md_path = tmp_path / "audit_report.md"
    assert json_path.exists() and md_path.exists()
    assert json.loads(json_path.read_text(encoding="utf-8"))["proposal_title"] == target.title
    assert "独立专利审查意见书" in md_path.read_text(encoding="utf-8")
    assert report.conclusion in {"建议提交", "需规避修改", "风险过高拦截"}


def test_cnipa_html_adapter_parses_publication_and_keeps_search_url():
    html = (
        '<html><a href="https://pss.test/patent/CN123456A">一种电池温控模块</a></html>'
    )
    transport = FakeTransport(html)
    adapter = CNIPAAdapter(transport=transport)
    response = adapter.search(PatentSearchQuery(title="电池温控"))
    assert response.status == "ok"
    assert response.records[0].publication_number == "CN123456A"
    assert "searchWord" in response.search_url


def test_official_api_adapters_surface_missing_credentials():
    from modules.global_audit.searchers.epo_ops import EPOOPSAdapter
    from modules.global_audit.searchers.patentsview import PatentsViewAdapter

    query = PatentSearchQuery(title="semiconductor device")
    assert EPOOPSAdapter(consumer_key="", consumer_secret="").search(query).status == "requires_credentials"
    assert PatentsViewAdapter(api_key="").search(query).status == "requires_credentials"


def test_patentsview_publication_api_uses_official_field_contract():
    import json
    from urllib.parse import parse_qs, urlparse

    from modules.global_audit.searchers.patentsview import PatentsViewAdapter

    class FakePublicationTransport:
        def __init__(self):
            self.url = ""
            self.headers = {}

        def get(self, url, *, headers=None, timeout=8.0):
            self.url = url
            self.headers = headers or {}
            payload = {
                "error": False,
                "count": 1,
                "total_hits": 1,
                "publications": [{
                    "document_number": "US20240001234A1",
                    "publication_title": "Thermal management of battery modules",
                    "publication_abstract": "A temperature sensor controls a liquid cooling plate.",
                    "publication_date": "2024-01-18",
                }],
            }
            return HttpResponse(200, json.dumps(payload), {"content-type": "application/json"}, url)

    transport = FakePublicationTransport()
    response = PatentsViewAdapter(transport=transport, api_key="test-key").search(
        PatentSearchQuery(title="battery thermal management")
    )
    params = parse_qs(urlparse(transport.url).query)
    fields = json.loads(params["f"][0])
    assert "document_number" in fields
    assert response.status == "ok"
    assert response.records[0].publication_number == "US20240001234A1"
    assert response.records[0].abstract.startswith("A temperature sensor")
    assert transport.headers["X-Api-Key"] == "test-key"
