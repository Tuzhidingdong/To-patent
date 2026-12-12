"""Shared search contracts, query construction, and concurrent execution."""

from __future__ import annotations

import concurrent.futures
import re
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

from ..models import PriorArtRecord, TechnicalProposal
from .expansion import expand_bilingual_keywords


@dataclass(slots=True)
class PatentSearchQuery:
    title: str = ""
    technical_solution: str = ""
    claims: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    ipc: list[str] = field(default_factory=list)
    cpc: list[str] = field(default_factory=list)
    max_results: int = 25
    translated_keywords: list[str] = field(default_factory=list)

    @classmethod
    def from_proposal(cls, proposal: TechnicalProposal, *, max_results: int = 25,
                      translator=None) -> "PatentSearchQuery":
        raw_terms = list(proposal.keywords)
        if proposal.title:
            raw_terms.append(proposal.title)
        if proposal.technical_solution:
            raw_terms.extend(_extract_phrases(proposal.technical_solution))
        expanded = expand_bilingual_keywords(raw_terms, translator=translator)
        return cls(
            title=proposal.title,
            technical_solution=proposal.technical_solution,
            claims=list(proposal.independent_claims),
            keywords=list(dict.fromkeys(raw_terms)),
            ipc=list(proposal.ipc),
            cpc=list(proposal.cpc),
            max_results=max(1, min(int(max_results), 100)),
            translated_keywords=[term for term in expanded if term.casefold() not in
                                 {value.casefold() for value in raw_terms}],
        )

    def terms(self) -> list[str]:
        values = [*self.keywords, *self.translated_keywords]
        if not values:
            values.extend(_extract_phrases(" ".join([self.title, self.technical_solution])))
        result: list[str] = []
        seen: set[str] = set()
        for item in values:
            item = re.sub(r"\s+", " ", str(item)).strip()
            if item and item.casefold() not in seen:
                seen.add(item.casefold())
                result.append(item)
        return result[:16]

    def boolean_expression(self) -> str:
        clauses: list[str] = []
        terms = self.terms()
        if terms:
            clauses.append("(" + " OR ".join(
                '"' + term.replace('"', "") + '"' for term in terms
            ) + ")")
        classes = [*self.ipc, *self.cpc]
        if classes:
            clauses.append("(" + " OR ".join('"' + code + '"' for code in classes) + ")")
        return " AND ".join(clauses)


def _extract_phrases(text: str) -> list[str]:
    text = re.sub(r"[，。；;,.()\[\]{}:：\n\r]+", " ", text)
    candidates = [part.strip() for part in text.split() if len(part.strip()) > 1]
    return candidates[:12]


@dataclass(slots=True)
class AdapterResponse:
    provider: str
    status: str
    records: list[PriorArtRecord] = field(default_factory=list)
    elapsed_seconds: float = 0.0
    error: str = ""
    search_url: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def status_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "status": self.status,
            "record_count": len(self.records),
            "elapsed_seconds": round(self.elapsed_seconds, 3),
            "error": self.error,
            "search_url": self.search_url,
            "metadata": self.metadata,
        }


class SearchAdapter:
    provider = "abstract"
    home_url = ""

    def search(self, query: PatentSearchQuery) -> AdapterResponse:
        raise NotImplementedError

    def smoke_test(self, timeout: float = 8.0) -> AdapterResponse:
        """Probe the public landing page without making a patentability assertion."""
        from .http import HttpTransport

        transport = getattr(self, "transport", HttpTransport())
        started = time.monotonic()
        try:
            response = transport.get(self.home_url, timeout=timeout)
            return AdapterResponse(
                self.provider,
                "available" if 200 <= response.status < 400 else "http_error",
                elapsed_seconds=time.monotonic() - started,
                search_url=self.home_url,
                metadata={"http_status": response.status},
            )
        except Exception as exc:
            return AdapterResponse(
                self.provider,
                "unavailable",
                elapsed_seconds=time.monotonic() - started,
                error=str(exc),
                search_url=self.home_url,
            )


class SearchCoordinator:
    """Run all configured providers concurrently and de-duplicate by publication number."""

    def __init__(self, adapters: Iterable[SearchAdapter], *, max_workers: int = 8):
        self.adapters = list(adapters)
        self.max_workers = max(1, min(max_workers, 16))

    def search(self, query: PatentSearchQuery, *, timeout_seconds: float = 60.0) -> tuple[list[PriorArtRecord], list[dict[str, Any]]]:
        started = time.monotonic()
        timeout_seconds = max(1.0, float(timeout_seconds))
        responses: list[AdapterResponse] = []
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=self.max_workers)
        futures = {pool.submit(adapter.search, query): adapter for adapter in self.adapters}
        try:
            try:
                for future in concurrent.futures.as_completed(
                    futures, timeout=max(0.1, timeout_seconds - (time.monotonic() - started))
                ):
                    adapter = futures[future]
                    try:
                        responses.append(future.result())
                    except Exception as exc:
                        responses.append(AdapterResponse(
                            provider=adapter.provider, status="error",
                            elapsed_seconds=time.monotonic() - started, error=str(exc),
                        ))
            except concurrent.futures.TimeoutError:
                pass
            for future, adapter in futures.items():
                if not future.done():
                    future.cancel()
                    responses.append(AdapterResponse(
                        provider=adapter.provider, status="timeout",
                        elapsed_seconds=timeout_seconds,
                        error=f"provider exceeded the {timeout_seconds:.0f}s global deadline",
                    ))
        finally:
            # Do not wait for a stuck third-party adapter after the global deadline.
            pool.shutdown(wait=False, cancel_futures=True)

        unique: dict[str, PriorArtRecord] = {}
        without_number: list[PriorArtRecord] = []
        for response in responses:
            for record in response.records:
                key = record.canonical_publication_number
                if key:
                    current = unique.get(key)
                    if current is None or _record_completeness(record) > _record_completeness(current):
                        unique[key] = record
                else:
                    without_number.append(record)
        records = list(unique.values()) + without_number
        records.sort(key=lambda item: (item.publication_date or "", item.publication_number), reverse=True)
        status = [response.status_dict() for response in sorted(responses, key=lambda item: item.provider)]
        return records, status


def _record_completeness(record: PriorArtRecord) -> int:
    return sum(bool(value) for value in (
        record.title, record.abstract, record.publication_date, record.source_url,
        record.claims, record.ipc, record.cpc,
    ))
