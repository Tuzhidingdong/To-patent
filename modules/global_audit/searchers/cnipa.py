"""CNIPA public patent-search portal adapter.

The portal is a JavaScript-driven public search application rather than a
stable documented anonymous JSON API. This adapter captures server-rendered
patent links when available and otherwise returns a portal-only status and
the exact search URL for browser-assisted continuation.
"""

from __future__ import annotations

import time
from urllib.parse import urlencode

from .base import AdapterResponse, PatentSearchQuery, SearchAdapter
from .http import HttpTransport
from .parsing import records_from_patent_html


class CNIPAAdapter(SearchAdapter):
    provider = "CNIPA"
    home_url = "https://pss-system.cponline.cnipa.gov.cn/conventionalSearch"

    def __init__(self, transport: HttpTransport | None = None, timeout: float = 8.0):
        self.transport = transport or HttpTransport()
        self.timeout = timeout

    def search(self, query: PatentSearchQuery) -> AdapterResponse:
        started = time.monotonic()
        search_text = " ".join(query.terms()[:8])
        params = {"searchWord": search_text}
        if query.ipc:
            params["ipc"] = " OR ".join(query.ipc)
        if query.cpc:
            params["cpc"] = " OR ".join(query.cpc)
        url = self.home_url + "?" + urlencode(params)
        try:
            response = self.transport.get(url, headers={"User-Agent": "To-patent/0.2"}, timeout=self.timeout)
            records = records_from_patent_html(
                response.body, provider=self.provider, base_url=response.url, jurisdiction="CN"
            )[:query.max_results]
            return AdapterResponse(
                provider=self.provider,
                status="ok" if records else "portal_only",
                records=records,
                elapsed_seconds=time.monotonic() - started,
                search_url=url,
                error="" if records else "Public portal loaded but no server-rendered patent records were exposed; browser/session search may be required.",
            )
        except Exception as exc:
            return AdapterResponse(
                self.provider, "unavailable", elapsed_seconds=time.monotonic() - started,
                error=str(exc), search_url=url,
            )
