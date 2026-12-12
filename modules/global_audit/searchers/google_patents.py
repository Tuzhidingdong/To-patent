"""Google Patents public HTML search adapter."""

from __future__ import annotations

import time
from urllib.parse import quote_plus

from .base import AdapterResponse, PatentSearchQuery, SearchAdapter
from .http import HttpTransport
from .parsing import records_from_patent_html


class GooglePatentsAdapter(SearchAdapter):
    provider = "Google Patents"
    home_url = "https://patents.google.com/"

    def __init__(self, transport: HttpTransport | None = None, timeout: float | None = None):
        self.transport = transport or HttpTransport()
        self.timeout = max(0.5, float(timeout if timeout is not None else getattr(self.transport, "timeout", 8)))

    def search(self, query: PatentSearchQuery) -> AdapterResponse:
        started = time.monotonic()
        expression = query.boolean_expression() or query.title
        url = self.home_url + "?q=" + quote_plus(expression)
        try:
            response = self.transport.get(
                url,
                headers={"User-Agent": "Mozilla/5.0 (compatible; To-patent/0.2; patent-prior-art-search)"},
                timeout=self.timeout,
            )
            records = records_from_patent_html(
                response.body, provider=self.provider, base_url=response.url
            )[:query.max_results]
            return AdapterResponse(
                self.provider, "ok" if records else "portal_only", records,
                time.monotonic() - started,
                "" if records else "Search page returned no parseable patent links; query link is retained for follow-up.",
                url,
            )
        except Exception as exc:
            return AdapterResponse(self.provider, "timeout" if "timeout" in str(exc).casefold() else "unavailable",
                                   elapsed_seconds=time.monotonic() - started,
                                   error=str(exc), search_url=url)
