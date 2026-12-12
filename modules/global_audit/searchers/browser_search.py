"""Optional Playwright search adapters for browser-rendered patent portals.

The HTML parsers are pure functions for deterministic offline testing. Browser
access failures, authentication walls and unrendered result pages are retained
as statuses; they are never converted into fabricated zero-hit searches.
"""
from __future__ import annotations

import os
import re
import time
import threading
from contextlib import suppress
from dataclasses import asdict, dataclass
from typing import Any, Mapping, Sequence
from urllib.parse import unquote, urlencode, urljoin, urlsplit

from lxml import html as lxml_html

from ..models import PriorArtRecord
from .base import AdapterResponse, PatentSearchQuery, SearchAdapter
from .http import resolve_proxy


PROVIDERS = ("google_patents", "wipo", "uspto", "cnipa")
PUBLICATION_RE = re.compile(
    r"\b(?:US|WO|CN|EP|JP|KR|DE|FR|GB|CA|AU|IN)\s*[A-Z]?\s*\d{4,}[A-Z]?\d?\b",
    re.IGNORECASE,
)
NO_RESULTS_TERMS = (
    "no results found", "no documents found", "0 results",
    "未找到相关专利", "未检索到相关结果", "无检索结果", "没有找到相关结果",
)
LOGIN_TERMS = (
    "请先登录", "请登录后", "登录后访问", "统一身份认证", "用户登录",
    "sign in to continue", "log in to continue", "authentication required",
)


@dataclass(frozen=True)
class PatentSearchRecord:
    publication_number: str
    title: str
    abstract: str = ""
    url: str = ""
    jurisdiction: str = ""
    provider: str = ""
    publication_date: str = ""

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass(frozen=True)
class BrowserSearchOutcome:
    provider: str
    status: str
    records: tuple[PatentSearchRecord, ...] = ()
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "status": self.status,
            "detail": self.detail,
            "records": [record.to_dict() for record in self.records],
            "record_count": len(self.records),
        }


@dataclass(frozen=True)
class BrowserSearchConfig:
    cdp_url: str | None = None
    user_data_dir: str | None = None
    headless: bool = True
    timeout_ms: int = 30000
    settle_ms: int = 900
    proxy: str | None = None
    cnipa_url: str = "https://pss-system.cponline.cnipa.gov.cn/conventionalSearch"

    @classmethod
    def from_environment(cls) -> "BrowserSearchConfig":
        return cls(
            cdp_url=os.getenv("PATENT_SEARCH_CDP_URL") or None,
            user_data_dir=os.getenv("PATENT_SEARCH_USER_DATA_DIR") or None,
            headless=os.getenv("PATENT_SEARCH_HEADLESS", "true").strip().lower()
            not in {"0", "false", "no", "off"},
            timeout_ms=_positive_int(os.getenv("PATENT_SEARCH_TIMEOUT_MS"), 30000),
            settle_ms=_positive_int(os.getenv("PATENT_SEARCH_SETTLE_MS"), 900),
            proxy=resolve_proxy(),
            cnipa_url=os.getenv(
                "PATENT_SEARCH_CNIPA_URL",
                "https://pss-system.cponline.cnipa.gov.cn/conventionalSearch",
            ),
        )


def _positive_int(value: str | None, default: int) -> int:
    try:
        return max(1, int(value)) if value else default
    except (TypeError, ValueError):
        return default


def _clean(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    return re.sub(r"\s+", " ", str(value)).strip()


def _node_text(node: Any) -> str:
    if isinstance(node, str):
        return _clean(node)
    return _clean(" ".join(node.itertext())) if node is not None else ""


def _first_text(node: Any, expressions: Sequence[str]) -> str:
    for expression in expressions:
        with suppress(Exception):
            for match in node.xpath(expression):
                value = _node_text(match)
                if value:
                    return value
    return ""


def _attribute(node: Any, names: Sequence[str]) -> str:
    for name in names:
        value = _clean(node.get(name)) if hasattr(node, "get") else ""
        if value:
            return value
    return ""


def _publication_number(node: Any, link: str, full_text: str) -> str:
    explicit = _attribute(node, (
        "data-publication-number", "data-pub-number", "data-doc-number",
        "data-publicationnumber", "data-document-number",
    ))
    if explicit:
        return re.sub(r"\s+", "", explicit).upper()
    for candidate in (link, full_text):
        match = PUBLICATION_RE.search(candidate or "")
        if match:
            return re.sub(r"\s+", "", match.group(0)).upper()
    return ""


def _parse_document(raw_html: str):
    if not _clean(raw_html):
        return None
    try:
        return lxml_html.fromstring(raw_html)
    except (TypeError, ValueError):
        return None


def _extract_from_nodes(
    provider: str,
    root: Any,
    selectors: Sequence[str],
    base_url: str,
    limit: int,
) -> tuple[PatentSearchRecord, ...]:
    rows: list[Any] = []
    for selector in selectors:
        with suppress(Exception):
            rows.extend(root.xpath(selector))
    unique_nodes: list[Any] = []
    seen_nodes: set[int] = set()
    for row in rows:
        if id(row) not in seen_nodes:
            seen_nodes.add(id(row))
            unique_nodes.append(row)

    records: list[PatentSearchRecord] = []
    seen_records: set[str] = set()
    for row in unique_nodes:
        anchors = []
        with suppress(Exception):
            anchors = row.xpath(".//a[@href]")
        anchor = anchors[0] if anchors else None
        href = _clean(anchor.get("href")) if anchor is not None else ""
        full_text = _node_text(row)
        publication_number = _publication_number(row, href, full_text)
        if not publication_number:
            continue
        title = _first_text(row, (
            ".//*[@itemprop='title']",
            ".//*[contains(concat(' ', normalize-space(@class), ' '), ' title ')]",
            ".//h2", ".//h3", ".//a[@href]",
        ))
        abstract = _first_text(row, (
            ".//*[@itemprop='abstract']",
            ".//*[contains(concat(' ', normalize-space(@class), ' '), ' abstract ')]",
            ".//*[contains(concat(' ', normalize-space(@class), ' '), ' snippet ')]",
            ".//*[contains(concat(' ', normalize-space(@class), ' '), ' summary ')]",
        ))
        date = _first_text(row, (
            ".//*[@itemprop='publicationDate']",
            ".//*[contains(@class, 'date')]", ".//time",
        ))
        url = urljoin(base_url, href) if href else base_url
        key = publication_number.casefold()
        if key in seen_records:
            continue
        seen_records.add(key)
        jurisdiction_match = re.match(r"([A-Z]{2})", publication_number)
        records.append(PatentSearchRecord(
            publication_number=publication_number,
            title=title or publication_number,
            abstract=abstract,
            url=url,
            jurisdiction=jurisdiction_match.group(1) if jurisdiction_match else "",
            provider=provider,
            publication_date=date,
        ))
        if len(records) >= max(1, limit):
            break
    return tuple(records)


def parse_google_patents_html(
    raw_html: str,
    base_url: str = "https://patents.google.com/",
    limit: int = 20,
) -> tuple[PatentSearchRecord, ...]:
    root = _parse_document(raw_html)
    if root is None:
        return ()
    return _extract_from_nodes("google_patents", root, (
        "//*[local-name()='search-result-item']",
        "//*[contains(concat(' ', normalize-space(@class), ' '), ' search-result-item ')]",
        "//article[contains(@class, 'result')]",
        "//tr[.//a[contains(@href, '/patent/')]]",
    ), base_url, limit)


def parse_wipo_html(
    raw_html: str,
    base_url: str = "https://patentscope.wipo.int/",
    limit: int = 20,
) -> tuple[PatentSearchRecord, ...]:
    root = _parse_document(raw_html)
    if root is None:
        return ()
    return _extract_from_nodes("wipo", root, (
        "//*[@id='resultListTable']//tr[td]",
        "//table[contains(@class, 'result')]//tr[td]",
        "//*[contains(@class, 'result-row')]",
        "//*[contains(@class, 'search-result')]",
    ), base_url, limit)


def parse_uspto_html(
    raw_html: str,
    base_url: str = "https://ppubs.uspto.gov/pubwebapp/",
    limit: int = 20,
) -> tuple[PatentSearchRecord, ...]:
    root = _parse_document(raw_html)
    if root is None:
        return ()
    return _extract_from_nodes("uspto", root, (
        "//*[contains(@class, 'search-result')]",
        "//*[contains(@class, 'result-row')]",
        "//*[contains(@class, 'document-result')]",
        "//table//tr[td]",
        "//li[.//a[@href]]",
    ), base_url, limit)


def parse_cnipa_html(
    raw_html: str,
    base_url: str = "https://pss-system.cponline.cnipa.gov.cn/",
    limit: int = 20,
) -> tuple[PatentSearchRecord, ...]:
    root = _parse_document(raw_html)
    if root is None:
        return ()
    return _extract_from_nodes("cnipa", root, (
        "//*[contains(@class, 'el-table__row')]",
        "//*[contains(@class, 'ant-table-row')]",
        "//*[contains(@class, 'result-row')]",
        "//*[contains(@class, 'search-result')]",
        "//table//tr[td]",
        "//li[.//a[@href]]",
    ), base_url, limit)


PARSERS = {
    "google_patents": parse_google_patents_html,
    "wipo": parse_wipo_html,
    "uspto": parse_uspto_html,
    "cnipa": parse_cnipa_html,
}


def classify_portal_page(
    provider: str, html_text: str, http_status: int | None = None,
) -> tuple[str, str]:
    """Return status/detail; empty status means no access gate was recognized."""
    if http_status == 412:
        return "portal_only", "HTTP 412 from portal; browser session or human sign-in may be required."
    text = _clean(html_text).casefold()
    if provider == "cnipa" and any(term.casefold() in text for term in LOGIN_TERMS):
        return "portal_only", "CNIPA PSS returned a login or identity-verification page."
    if any(term.casefold() in text for term in LOGIN_TERMS):
        return "login_required", "Portal requires an authenticated browser session."
    if any(term.casefold() in text for term in NO_RESULTS_TERMS if term != "0 results"):
        return "no_results", "The portal explicitly reported that the query returned no results."
    if re.search(r"(?<!\d)0\s+results?\b", text):
        return "no_results", "The portal explicitly reported that the query returned no results."
    return "", ""


def build_search_url(provider: str, query: str, cnipa_url: str | None = None) -> str:
    if provider == "google_patents":
        return "https://patents.google.com/?" + urlencode({"q": query})
    if provider == "wipo":
        return "https://patentscope.wipo.int/search/en/result.jsf?" + urlencode({
            "query": f"FP:({query})",
        })
    if provider == "uspto":
        return "https://ppubs.uspto.gov/pubwebapp/external.html?" + urlencode({
            "q": f"({query})",
            "db": "USPAT,US-PGPUB,USOCR",
            "type": "queryString",
        })
    if provider == "cnipa":
        return cnipa_url or "https://pss-system.cponline.cnipa.gov.cn/conventionalSearch"
    raise ValueError(f"Unsupported patent search provider: {provider}")


def _proxy_options(proxy_url: str | None) -> dict[str, str] | None:
    if not proxy_url:
        return None
    parsed = urlsplit(proxy_url)
    if not parsed.scheme or not parsed.netloc:
        return {"server": proxy_url}
    options: dict[str, str] = {"server": f"{parsed.scheme}://{parsed.hostname}"}
    if parsed.port:
        options["server"] += f":{parsed.port}"
    if parsed.username:
        options["username"] = unquote(parsed.username)
    if parsed.password:
        options["password"] = unquote(parsed.password)
    return options


class BrowserPatentSearcher:
    """Search the four browser portals using CDP, persistent, or headless Chromium."""

    def __init__(self, config: BrowserSearchConfig | Mapping[str, Any] | None = None):
        if config is None:
            self.config = BrowserSearchConfig.from_environment()
        elif isinstance(config, BrowserSearchConfig):
            self.config = config
        else:
            self.config = BrowserSearchConfig(**dict(config))
        self._profile_lock = threading.Lock()

    def _search_one(self, provider: str, query: str, limit: int) -> BrowserSearchOutcome:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            return BrowserSearchOutcome(
                provider, "unavailable",
                detail="Playwright is not installed. Install requirements.txt and Chromium.",
            )

        target_url = build_search_url(provider, query, self.config.cnipa_url)
        proxy = self.config.proxy or resolve_proxy(url=target_url)
        browser = context = page = None
        owns_browser = owns_context = False
        try:
            with sync_playwright() as playwright:
                if self.config.cdp_url:
                    browser = playwright.chromium.connect_over_cdp(
                        self.config.cdp_url, timeout=self.config.timeout_ms,
                    )
                    context = browser.contexts[0] if browser.contexts else browser.new_context()
                    owns_context = not bool(browser.contexts)
                elif self.config.user_data_dir:
                    context = playwright.chromium.launch_persistent_context(
                        self.config.user_data_dir,
                        headless=self.config.headless,
                        proxy=_proxy_options(proxy),
                    )
                    owns_context = True
                    browser = context.browser
                else:
                    browser = playwright.chromium.launch(
                        headless=self.config.headless,
                        proxy=_proxy_options(proxy),
                    )
                    owns_browser = True
                    context = browser.new_context()
                    owns_context = True

                page = context.new_page()
                response = page.goto(
                    target_url, wait_until="domcontentloaded",
                    timeout=self.config.timeout_ms,
                )
                http_status = response.status if response is not None else None
                initial_html = page.content()
                landed_url = (page.url or "").casefold()
                if provider == "uspto" and any(token in landed_url for token in ("/login", "/signin", "sign-in")):
                    return BrowserSearchOutcome(
                        provider, "login_required",
                        detail="USPTO PPUBS redirected to an account sign-in page; reuse a logged-in CDP browser.",
                    )
                gate_status, gate_detail = classify_portal_page(provider, initial_html, http_status)
                if gate_status in {"portal_only", "login_required"}:
                    return BrowserSearchOutcome(provider, gate_status, detail=gate_detail)

                if provider == "cnipa":
                    self._submit_cnipa_query(page, query)
                selectors = {
                    "google_patents": "search-result-item, .search-result-item, article.result",
                    "wipo": "#resultListTable tr, .result-row, .search-result",
                    "uspto": ".search-result, .result-row, .document-result, table tr",
                    "cnipa": ".el-table__row, .ant-table-row, .result-row, table tr",
                }[provider]
                with suppress(Exception):
                    page.wait_for_selector(selectors, timeout=min(self.config.timeout_ms, 12000))
                if self.config.settle_ms:
                    page.wait_for_timeout(self.config.settle_ms)

                rendered_html = page.content()
                gate_status, gate_detail = classify_portal_page(provider, rendered_html, http_status)
                if gate_status:
                    return BrowserSearchOutcome(provider, gate_status, detail=gate_detail)
                records = PARSERS[provider](rendered_html, base_url=page.url or target_url, limit=limit)
                if records:
                    return BrowserSearchOutcome(provider, "ok", records=records)
                return BrowserSearchOutcome(
                    provider, "unavailable",
                    detail="No structured result rows were rendered; this is not treated as zero hits.",
                )
        except Exception as exc:
            detail = _clean(exc)[:500]
            status = "timeout" if "timeout" in detail.casefold() else "unavailable"
            return BrowserSearchOutcome(provider, status, detail=detail)
        finally:
            if page is not None:
                with suppress(Exception):
                    page.close()
            if owns_context and context is not None:
                with suppress(Exception):
                    context.close()
            if owns_browser and browser is not None:
                with suppress(Exception):
                    browser.close()

    @staticmethod
    def _submit_cnipa_query(page: Any, query: str) -> None:
        selectors = (
            "input[placeholder*='检索']", "input[placeholder*='关键词']",
            "input[placeholder*='发明名称']", "input[type='search']",
            "input[name*='search']",
        )
        for selector in selectors:
            with suppress(Exception):
                field = page.locator(selector).first
                if field.count():
                    field.fill(query, timeout=2500)
                    field.press("Enter", timeout=2500)
                    return

    def search(
        self, provider: str, query: str, limit: int = 20,
    ) -> BrowserSearchOutcome:
        normalized = provider.strip().lower().replace("-", "_")
        normalized = {
            "google": "google_patents", "google_patents": "google_patents",
            "wipo": "wipo", "patentscope": "wipo",
            "uspto": "uspto", "ppubs": "uspto",
            "cnipa": "cnipa", "pss": "cnipa",
        }.get(normalized, normalized)
        if normalized not in PROVIDERS:
            return BrowserSearchOutcome(normalized, "unavailable", detail="Unsupported provider.")
        if not query.strip():
            return BrowserSearchOutcome(normalized, "unavailable", detail="A non-empty query is required.")
        bounded_limit = max(1, min(int(limit), 100))
        if self.config.user_data_dir and not self.config.cdp_url:
            # One Chromium process owns a profile directory at a time. Search
            # providers are concurrent in SearchCoordinator, so serialize
            # persistent-profile launches while leaving CDP/headless parallel.
            with self._profile_lock:
                return self._search_one(normalized, query.strip(), bounded_limit)
        return self._search_one(normalized, query.strip(), bounded_limit)

    def search_all(
        self, query: str, limit: int = 20, providers: Sequence[str] = PROVIDERS,
    ) -> tuple[BrowserSearchOutcome, ...]:
        return tuple(self.search(provider, query, limit) for provider in providers)


_PROVIDER_LABELS = {
    "google_patents": "Google Patents",
    "wipo": "WIPO PATENTSCOPE",
    "uspto": "USPTO Patent Public Search",
    "cnipa": "CNIPA PSS",
}


class BrowserPortalAdapter(SearchAdapter):
    """SearchAdapter wrapper allowing SearchCoordinator to audit browser results."""

    def __init__(
        self,
        provider: str,
        searcher: BrowserPatentSearcher | None = None,
        *,
        config: BrowserSearchConfig | None = None,
    ):
        if provider not in PROVIDERS:
            raise ValueError(f"Unsupported browser provider: {provider}")
        self.portal = provider
        self.provider = _PROVIDER_LABELS[provider]
        self.searcher = searcher or BrowserPatentSearcher(config)

    def search(self, query: PatentSearchQuery) -> AdapterResponse:
        started = time.monotonic()
        expression = query.boolean_expression() or query.title or " ".join(query.terms())
        result = self.searcher.search(self.portal, expression, query.max_results)
        records = [
            PriorArtRecord(
                publication_number=item.publication_number,
                title=item.title,
                abstract=item.abstract,
                publication_date=item.publication_date,
                jurisdiction=item.jurisdiction,
                source=self.provider,
                source_url=item.url,
            )
            for item in result.records
        ]
        return AdapterResponse(
            provider=self.provider,
            status=result.status,
            records=records,
            elapsed_seconds=time.monotonic() - started,
            error=result.detail,
            search_url=build_search_url(self.portal, expression),
            metadata={"adapter": "playwright", "browser_provider": self.portal},
        )


def build_browser_adapters(
    config: BrowserSearchConfig | None = None,
) -> list[BrowserPortalAdapter]:
    """Return browser adapters for Google Patents, WIPO, USPTO PPUBS and CNIPA."""
    searcher = BrowserPatentSearcher(config)
    return [BrowserPortalAdapter(provider, searcher) for provider in PROVIDERS]
