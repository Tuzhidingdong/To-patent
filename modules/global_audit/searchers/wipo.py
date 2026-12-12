"""WIPO PATENTSCOPE public search portal adapter."""

from __future__ import annotations

import time
from urllib.parse import quote_plus

from .base import AdapterResponse, PatentSearchQuery, SearchAdapter
from .http import HttpTransport
from .parsing import records_from_patent_html


class WIPOPatentscopeAdapter(SearchAdapter):
    provider = "WIPO PATENTSCOPE"
    home_url = "https://patentscope.wipo.int/search/en/structuredSearch.jsf"

    def __init__(self, transport: HttpTransport | None = None, timeout: float | None = None):
        self.transport = transport or HttpTransport()
        self.timeout = max(0.5, float(timeout if timeout is not None else getattr(self.transport, "timeout", 8)))

    def search(self, query: PatentSearchQuery) -> AdapterResponse:
        started = time.monotonic()
        expression = query.boolean_expression() or query.title
        url = self.home_url + "?query=" + quote_plus(expression)
        try:
            response = self.transport.get(
                url, headers={"User-Agent": "Mozilla/5.0 (compatible; To-patent/0.2)"},
                timeout=self.timeout,
            )
            records = records_from_patent_html(
                response.body, provider=self.provider, base_url=response.url
            )[:query.max_results]
            return AdapterResponse(
                self.provider, "ok" if records else "portal_only", records,
                time.monotonic() - started,
                "" if records else "PATENTSCOPE page exposed no parseable server-rendered records; public browser search remains available.",
                url,
            )
        except Exception as exc:
            return AdapterResponse(self.provider, "timeout" if "timeout" in str(exc).casefold() else "unavailable",
                                   elapsed_seconds=time.monotonic() - started,
                                   error=str(exc), search_url=url)
