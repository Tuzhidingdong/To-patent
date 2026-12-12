"""EPO Open Patent Services (OPS) adapter with OAuth client credentials."""

from __future__ import annotations

import base64
import os
import time
import xml.etree.ElementTree as ET
from urllib.parse import quote

from ..models import PriorArtRecord
from .base import AdapterResponse, PatentSearchQuery, SearchAdapter
from .http import HttpTransport


class EPOOPSAdapter(SearchAdapter):
    provider = "EPO OPS"
    home_url = "https://worldwide.espacenet.com/"
    api_root = "https://ops.epo.org/3.2/rest-services"

    def __init__(self, transport: HttpTransport | None = None, timeout: float | None = None,
                 consumer_key: str | None = None, consumer_secret: str | None = None):
        self.transport = transport or HttpTransport()
        self.timeout = max(0.5, float(timeout if timeout is not None else getattr(self.transport, "timeout", 9)))
        self.consumer_key = consumer_key or os.getenv("EPO_OPS_KEY", "")
        self.consumer_secret = consumer_secret or os.getenv("EPO_OPS_SECRET", "")

    def _token(self) -> str:
        if not self.consumer_key or not self.consumer_secret:
            raise RuntimeError("EPO_OPS_KEY and EPO_OPS_SECRET are required for OPS API access")
        credentials = base64.b64encode(
            f"{self.consumer_key}:{self.consumer_secret}".encode("utf-8")
        ).decode("ascii")
        response = self.transport.post(
            self.api_root + "/auth/accesstoken",
            headers={
                "Authorization": "Basic " + credentials,
                "Content-Type": "application/x-www-form-urlencoded",
            },
            body=b"grant_type=client_credentials",
            timeout=self.timeout,
        )
        import json
        token = json.loads(response.body).get("access_token")
        if not token:
            raise RuntimeError("EPO OPS OAuth response did not include access_token")
        return str(token)

    @staticmethod
    def _epo_expression(query: PatentSearchQuery) -> str:
        terms = query.terms()
        expression = " OR ".join(f'ti="{term}"' for term in terms[:8])
        classifications = [*query.ipc, *query.cpc]
        if classifications:
            class_part = " OR ".join(f'cpc="{item}"' for item in classifications)
            expression = f"({expression}) AND ({class_part})" if expression else class_part
        return expression or f'ti="{query.title}"'

    @staticmethod
    def _parse_xml(document: str) -> list[PriorArtRecord]:
        root = ET.fromstring(document)
        records: list[PriorArtRecord] = []
        for node in root.iter():
            if not node.tag.endswith("exchange-document"):
                continue
            country = node.attrib.get("country", "")
            doc_number = node.attrib.get("doc-number", "")
            kind = node.attrib.get("kind", "")
            publication = "".join([country, doc_number, kind])
            title = ""
            abstract = ""
            applicants: list[str] = []
            ipc: list[str] = []
            cpc: list[str] = []
            for child in node.iter():
                local = child.tag.split("}")[-1]
                if local == "invention-title" and not title:
                    title = " ".join("".join(child.itertext()).split())
                elif local == "abstract" and not abstract:
                    abstract = " ".join("".join(child.itertext()).split())
                elif local == "applicant":
                    name = " ".join("".join(child.itertext()).split())
                    if name:
                        applicants.append(name)
                elif local in {"classification-ipcr", "classification-cpc"}:
                    code = " ".join("".join(child.itertext()).split())
                    if code:
                        (ipc if local == "classification-ipcr" else cpc).append(code)
            if publication:
                records.append(PriorArtRecord(
                    publication_number=publication, title=title, abstract=abstract,
                    jurisdiction=country, source="EPO OPS",
                    source_url=f"https://worldwide.espacenet.com/publicationDetails/biblio?CC={country}&NR={doc_number}&KC={kind}",
                    applicants=applicants, ipc=ipc, cpc=cpc,
                ))
        return records

    def search(self, query: PatentSearchQuery) -> AdapterResponse:
        started = time.monotonic()
        expression = self._epo_expression(query)
        search_url = self.home_url + "?q=" + quote(expression)
        if not self.consumer_key or not self.consumer_secret:
            return AdapterResponse(
                self.provider, "requires_credentials", elapsed_seconds=time.monotonic() - started,
                error="Configure EPO_OPS_KEY and EPO_OPS_SECRET; the public Espacenet entry is retained.",
                search_url=search_url,
            )
        try:
            token = self._token()
            url = self.api_root + "/published-data/search?q=" + quote(expression, safe="=()\" ")
            response = self.transport.get(url, headers={
                "Authorization": "Bearer " + token,
                "Accept": "application/exchange+xml",
                "X-OPS-Range": f"1-{query.max_results}",
            }, timeout=self.timeout)
            records = self._parse_xml(response.body)[:query.max_results]
            return AdapterResponse(self.provider, "ok" if records else "no_results",
                                   records, time.monotonic() - started, search_url=search_url)
        except Exception as exc:
            status = "timeout" if "timeout" in str(exc).casefold() else "error"
            return AdapterResponse(self.provider, status, elapsed_seconds=time.monotonic() - started,
                                   error=str(exc), search_url=search_url)
