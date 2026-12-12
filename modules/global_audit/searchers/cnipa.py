"""CNIPA public patent-search portal adapter with honest access-state reporting."""

from __future__ import annotations

import time
from urllib.parse import urlencode

from .base import AdapterResponse, PatentSearchQuery, SearchAdapter
from .http import HttpTransport
from .parsing import records_from_patent_html


class CNIPAAdapter(SearchAdapter):
    provider = "CNIPA"
    home_url = "https://pss-system.cponline.cnipa.gov.cn/conventionalSearch"

    def __init__(self, transport: HttpTransport | None = None, timeout: float | None = None):
        self.transport = transport or HttpTransport()
        self.timeout = max(0.5, float(timeout if timeout is not None else getattr(self.transport, "timeout", 8.0)))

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
            response = self.transport.get(
                url, headers={"User-Agent": "To-patent/0.3"}, timeout=self.timeout,
            )
            if response.status == 412:
                return AdapterResponse(
                    self.provider, "portal_only",
                    elapsed_seconds=time.monotonic() - started,
                    error="CNIPA PSS returned HTTP 412; attach to a logged-in local browser session.",
                    search_url=url,
                    metadata={"http_status": 412, "authentication_required": True},
                )
            login_markers = ("统一身份认证", "请先登录", "用户登录", "登录后访问")
            if any(marker in (response.body or "") for marker in login_markers):
                return AdapterResponse(
                    self.provider, "portal_only",
                    elapsed_seconds=time.monotonic() - started,
                    error="CNIPA PSS returned a login/identity page; browser session required.",
                    search_url=url,
                    metadata={"http_status": response.status, "authentication_required": True},
                )
            records = records_from_patent_html(
                response.body or "", provider=self.provider, base_url=response.url, jurisdiction="CN",
            )[:query.max_results]
            return AdapterResponse(
                self.provider,
                "ok" if records else "portal_only",
                records=records,
                elapsed_seconds=time.monotonic() - started,
                search_url=url,
                error="" if records else "Public portal exposed no server-rendered records; use --browser-search with a logged-in session.",
                metadata={"http_status": response.status},
            )
        except Exception as exc:
            message = str(exc)
            status = "timeout" if "timeout" in message.casefold() else "unavailable"
            return AdapterResponse(
                self.provider, status, elapsed_seconds=time.monotonic() - started,
                error=message, search_url=url,
            )
