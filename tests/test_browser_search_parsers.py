from modules.global_audit.searchers.browser_search import (
    BrowserPortalAdapter,
    BrowserSearchOutcome,
    build_search_url,
    classify_portal_page,
    parse_cnipa_html,
    parse_google_patents_html,
    parse_uspto_html,
    parse_wipo_html,
)
from modules.global_audit.searchers.base import PatentSearchQuery


def test_google_patents_parser_extracts_bibliographic_record():
    fixture = """
    <html><body><search-result-item>
      <a href="/patent/US20240123456A1/en">
        <h3 itemprop="title">Electrode with improved thermal stability</h3>
      </a>
      <span itemprop="abstract">A layered electrode having improved thermal stability.</span>
    </search-result-item></body></html>
    """
    records = parse_google_patents_html(fixture)
    assert len(records) == 1
    assert records[0].publication_number == "US20240123456A1"
    assert records[0].title == "Electrode with improved thermal stability"
    assert records[0].abstract.startswith("A layered electrode")
    assert records[0].url == "https://patents.google.com/patent/US20240123456A1/en"


def test_wipo_parser_extracts_javascript_rendered_result_mock():
    fixture = """
    <html><body><table id="resultListTable"><tbody><tr>
      <td><a href="/search/en/detail.jsf?docId=WO2024123456">WO2024123456A1</a></td>
      <td class="title">A process for recycling battery materials</td>
      <td class="abstract">The process separates active materials from a battery.</td>
    </tr></tbody></table></body></html>
    """
    records = parse_wipo_html(fixture)
    assert len(records) == 1
    assert records[0].publication_number == "WO2024123456"
    assert records[0].title == "A process for recycling battery materials"
    assert records[0].url.startswith("https://patentscope.wipo.int/search/en/detail.jsf")


def test_uspto_ppubs_parser_extracts_document_rows():
    fixture = """
    <html><body><table class="results"><tbody>
      <tr data-publication-number="US20240099999A1">
        <td><a href="/pubwebapp/noauth.html?q=US20240099999A1">US20240099999A1</a></td>
        <td class="title">Thermal management for battery modules</td>
        <td class="abstract">A cooling plate and associated control method.</td>
      </tr>
    </tbody></table></body></html>
    """
    records = parse_uspto_html(fixture)
    assert len(records) == 1
    assert records[0].publication_number == "US20240099999A1"
    assert records[0].title == "Thermal management for battery modules"
    assert records[0].abstract.startswith("A cooling plate")


def test_cnipa_parser_and_login_gate():
    fixture = """
    <html><body><div class="el-table__row" data-publication-number="CN118765432A">
      <a href="/patent/CN118765432A">CN118765432A</a>
      <span class="title">一种电池热管理方法</span>
      <span class="abstract">根据温度信息调节冷却回路。</span>
    </div></body></html>
    """
    records = parse_cnipa_html(fixture)
    assert len(records) == 1
    assert records[0].publication_number == "CN118765432A"
    assert records[0].title == "一种电池热管理方法"
    status, detail = classify_portal_page("cnipa", "<html>统一身份认证，请先登录</html>")
    assert status == "portal_only"
    assert "identity" in detail.lower()


def test_access_states_never_become_zero_hits():
    assert classify_portal_page("cnipa", "<html>blocked</html>", 412)[0] == "portal_only"
    assert classify_portal_page("uspto", "<html>Sign in to continue</html>")[0] == "login_required"
    assert classify_portal_page("google_patents", "<html>No results found</html>")[0] == "no_results"
    assert classify_portal_page("google_patents", "<html>100 results</html>")[0] == ""
    assert classify_portal_page("google_patents", "<html>Loading...</html>")[0] == ""


def test_uspto_url_uses_ppubs_not_retired_patft():
    url = build_search_url("uspto", "battery thermal control")
    assert url.startswith("https://ppubs.uspto.gov/pubwebapp/external.html?")
    assert "q=" in url and "db=" in url and "type=queryString" in url
    assert "patft.uspto.gov" not in url


def test_browser_adapter_converts_to_global_prior_art_contract():
    from modules.global_audit.searchers.browser_search import PatentSearchRecord

    class FakeSearcher:
        def search(self, provider, query, limit):
            return BrowserSearchOutcome(
                provider, "ok",
                records=(PatentSearchRecord(
                    "US20240123456A1", "Thermal method", "Cooling system",
                    "https://example.test/patent", "US", provider,
                ),),
            )

    adapter = BrowserPortalAdapter("uspto", searcher=FakeSearcher())
    response = adapter.search(PatentSearchQuery(title="battery", max_results=5))
    assert response.status == "ok"
    assert response.records[0].publication_number == "US20240123456A1"
    assert response.records[0].source == "USPTO Patent Public Search"
    assert response.records[0].source_url == "https://example.test/patent"


def test_browser_adapters_are_opt_in_and_replace_http_portal_peers():
    from modules.global_audit.searchers import build_default_adapters

    default = build_default_adapters()
    assert not any(getattr(item, "portal", None) for item in default)
    browser = build_default_adapters(browser_search=True)
    providers = {adapter.provider for adapter in browser}
    assert "USPTO Patent Public Search" in providers
    assert "Google Patents" in providers
    assert "WIPO PATENTSCOPE" in providers
    assert "CNIPA PSS" in providers
    assert len(browser) == 8
