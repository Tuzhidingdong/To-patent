"""USPTO PatentsView PatentSearch API adapter (API-key protected)."""

from __future__ import annotations

import json
import os
import time
from urllib.parse import urlencode

from ..models import PriorArtRecord
from .base import AdapterResponse, PatentSearchQuery, SearchAdapter
from .http import HttpTransport


class PatentsViewAdapter(SearchAdapter):
    provider = "USPTO PatentsView"
    home_url = "https://ppubs.uspto.gov/pubwebapp/"
    api_url = "https://search.patentsview.org/api/v1/publication/"

    def __init__(self, transport: HttpTransport | None = None, timeout: float | None = None,
                 api_key: str | None = None):
        self.transport = transport or HttpTransport()
        self.timeout = max(0.5, float(timeout if timeout is not None else getattr(self.transport, "timeout", 9)))
        self.api_key = api_key or os.getenv("PATENTSVIEW_API_KEY", "")

    def search(self, query: PatentSearchQuery) -> AdapterResponse:
        started = time.monotonic()
        terms = query.terms()
        search_url = self.home_url
        if not self.api_key:
            return AdapterResponse(
                self.provider, "requires_credentials", elapsed_seconds=time.monotonic() - started,
                error="Configure PATENTSVIEW_API_KEY (X-Api-Key header); USPTO Patent Public Search remains available.",
                search_url=search_url,
            )
        try:
            text_query = " ".join(terms[:8]) or query.title
            api_query = {"_text_any": {"publication_title": text_query}}
            fields = [
                "document_number", "publication_title", "publication_abstract",
                "publication_date",
            ]
            params = urlencode({"q": json.dumps(api_query), "f": json.dumps(fields)})
            response = self.transport.get(
                self.api_url + "?" + params,
                headers={"X-Api-Key": self.api_key, "Accept": "application/json"},
                timeout=self.timeout,
            )
            payload = json.loads(response.body)
            if payload.get("error"):
                raise RuntimeError(str(payload.get("error")))
            raw_records = (
                payload.get("publications") or payload.get("data") or
                payload.get("patents") or []
            )
            records = [
                PriorArtRecord.from_mapping(item, source=self.provider)
                for item in raw_records if isinstance(item, dict)
            ]
            for record in records:
                record.jurisdiction = record.jurisdiction or "US"
                if not record.source_url and record.publication_number:
                    record.source_url = "https://ppubs.uspto.gov/pubwebapp/"
            return AdapterResponse(self.provider, "ok" if records else "no_results",
                                   records[:query.max_results], time.monotonic() - started,
                                   search_url=search_url,
                                   metadata={"total_hits": payload.get("total_hits")})
        except Exception as exc:
            status = "timeout" if "timeout" in str(exc).casefold() else "error"
            return AdapterResponse(self.provider, status, elapsed_seconds=time.monotonic() - started,
                                   error=str(exc), search_url=search_url)
