from __future__ import annotations

from types import SimpleNamespace

from core.global_audit_adapter import GlobalAuditRunnerAdapter


class FakeProposal:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


def _fake_module(calls):
    def build_default_adapters(*, browser_search=False, browser_config=None):
        calls["builder"] = {
            "browser_search": browser_search,
            "browser_config": browser_config,
        }
        return ["browser-adapter"]

    def run_global_audit(proposal, **kwargs):
        calls["run"] = {"proposal": proposal, **kwargs}
        return {
            "search_status": [{"provider": "CNIPA PSS", "status": "ok"}],
            "prior_art": [],
            "dedup_summary": {},
        }

    return SimpleNamespace(
        TechnicalProposal=FakeProposal,
        run_global_audit=run_global_audit,
        IndependentPatentExaminer=object,
        build_default_adapters=build_default_adapters,
    )


def test_global_audit_adapter_reads_browser_options_from_environment(monkeypatch):
    calls = {}
    monkeypatch.setenv("PATENT_SEARCH_BROWSER_SEARCH", "true")
    monkeypatch.setenv("PATENT_SEARCH_CDP_URL", "http://127.0.0.1:9222")
    monkeypatch.setenv("PATENT_SEARCH_USER_DATA_DIR", "/tmp/patent-profile")
    monkeypatch.setenv("PATENT_SEARCH_BROWSER_HEADED", "true")
    adapter = GlobalAuditRunnerAdapter(_fake_module(calls))

    adapter._run_search("battery process", 12)

    assert calls["builder"]["browser_search"] is True
    config = calls["builder"]["browser_config"]
    assert config.cdp_url == "http://127.0.0.1:9222"
    assert config.user_data_dir == "/tmp/patent-profile"
    assert config.headless is False
    assert calls["run"]["adapters"] == ["browser-adapter"]


def test_global_audit_adapter_explicit_options_override_environment(monkeypatch):
    calls = {}
    monkeypatch.setenv("PATENT_SEARCH_BROWSER_SEARCH", "false")
    monkeypatch.setenv("PATENT_SEARCH_CDP_URL", "http://127.0.0.1:9000")
    monkeypatch.setenv("PATENT_SEARCH_USER_DATA_DIR", "/tmp/old-profile")
    monkeypatch.setenv("PATENT_SEARCH_BROWSER_HEADED", "false")
    adapter = GlobalAuditRunnerAdapter(
        _fake_module(calls),
        browser_search=True,
        browser_cdp_url="http://127.0.0.1:9223",
        browser_user_data_dir="/tmp/new-profile",
        browser_headed=True,
    )

    adapter._run_search("battery process", 12)

    config = calls["builder"]["browser_config"]
    assert calls["builder"]["browser_search"] is True
    assert config.cdp_url == "http://127.0.0.1:9223"
    assert config.user_data_dir == "/tmp/new-profile"
    assert config.headless is False
    assert calls["run"]["adapters"] == ["browser-adapter"]
