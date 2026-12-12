"""Reserved J-PlatPat and KIPRIS adapters with honest portal/auth states."""

from __future__ import annotations

import os
import time
from urllib.parse import quote_plus

from .base import AdapterResponse, PatentSearchQuery, SearchAdapter


class JPlatPatAdapter(SearchAdapter):
    provider = "J-PlatPat"
    home_url = "https://www.j-platpat.inpit.go.jp/"

    def search(self, query: PatentSearchQuery) -> AdapterResponse:
        started = time.monotonic()
        expression = " ".join(query.terms()[:8]) or query.title
        return AdapterResponse(
            self.provider, "portal_only", elapsed_seconds=time.monotonic() - started,
            error="J-PlatPat has no stable public anonymous search API contract in this adapter; browser automation is intentionally not attempted.",
            search_url=self.home_url + "#/search/" + quote_plus(expression),
            metadata={"adapter_state": "reserved", "country": "JP"},
        )


class KIPRISAdapter(SearchAdapter):
    provider = "KIPRIS"
    home_url = "https://www.kipris.or.kr/khome/main.jsp"

    def __init__(self, api_key: str | None = None):
        self.api_key = api_key or os.getenv("KIPRIS_API_KEY", "")

    def search(self, query: PatentSearchQuery) -> AdapterResponse:
        started = time.monotonic()
        expression = " ".join(query.terms()[:8]) or query.title
        if not self.api_key:
            return AdapterResponse(
                self.provider, "requires_credentials", elapsed_seconds=time.monotonic() - started,
                error="Configure KIPRIS_API_KEY and the account-specific Open API service code to enable structured retrieval.",
                search_url=self.home_url,
                metadata={"adapter_state": "reserved", "country": "KR"},
            )
        return AdapterResponse(
            self.provider, "not_configured", elapsed_seconds=time.monotonic() - started,
            error="KIPRIS API credentials are present, but an account-specific approved service endpoint is still required; no undocumented endpoint is guessed.",
            search_url=self.home_url + "?query=" + quote_plus(expression),
            metadata={"adapter_state": "reserved", "country": "KR"},
        )
