"""Adapter for the concrete GlobalAuditRunner API.

The independent audit module exposes TechnicalProposal/run_global_audit and an
IndependentPatentExaminer, rather than a generic gateway. This adapter keeps
drafting/revision independent from those implementation details.
"""
from __future__ import annotations

import os
import re
from typing import Any, Mapping, Sequence

from .audit_protocol import AuditIntegrationError, to_mapping


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _environment_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    return default if value is None else _as_bool(value)


class GlobalAuditRunnerAdapter:
    def __init__(
        self,
        global_audit_module,
        *,
        browser_search: bool | None = None,
        browser_cdp_url: str | None = None,
        browser_user_data_dir: str | None = None,
        browser_headed: bool | None = None,
    ):
        self.module = global_audit_module
        self.browser_search = (
            _environment_bool("PATENT_SEARCH_BROWSER_SEARCH")
            if browser_search is None else _as_bool(browser_search)
        )
        self.browser_cdp_url = browser_cdp_url or os.getenv("PATENT_SEARCH_CDP_URL") or None
        self.browser_user_data_dir = (
            browser_user_data_dir or os.getenv("PATENT_SEARCH_USER_DATA_DIR") or None
        )
        if browser_headed is None:
            env_headed = os.getenv("PATENT_SEARCH_BROWSER_HEADED")
            self.browser_headed = _as_bool(env_headed) if env_headed is not None else None
        else:
            self.browser_headed = _as_bool(browser_headed)
        for name in ("TechnicalProposal", "run_global_audit", "IndependentPatentExaminer"):
            if not hasattr(global_audit_module, name):
                raise AuditIntegrationError(
                    f"modules.global_audit is missing required export: {name}"
                )

    def _build_proposal(self, query: str):
        terms = re.findall(r"[\u4e00-\u9fff]{2,}|[A-Za-z][A-Za-z0-9-]{2,}", query)
        return self.module.TechnicalProposal(
            title=(query[:120] or "Patent technical proposal"),
            technical_solution=query,
            core_features=[query] if query.strip() else [],
            keywords=list(dict.fromkeys(terms))[:16],
            language="zh",
        )

    def _run_search(self, query: str, limit: int) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        audit_kwargs: dict[str, Any] = {
            "max_results_per_provider": max(1, min(int(limit), 100)),
        }
        browser_requested = (
            self.browser_search
            or self.browser_cdp_url is not None
            or self.browser_user_data_dir is not None
            or self.browser_headed is not None
        )
        if browser_requested:
            from dataclasses import replace

            from modules.global_audit.searchers.browser_search import BrowserSearchConfig

            browser_config = BrowserSearchConfig.from_environment()
            overrides: dict[str, Any] = {}
            if self.browser_cdp_url is not None:
                overrides["cdp_url"] = self.browser_cdp_url
            if self.browser_user_data_dir is not None:
                overrides["user_data_dir"] = self.browser_user_data_dir
            if self.browser_headed is not None:
                overrides["headless"] = not self.browser_headed
            if overrides:
                browser_config = replace(browser_config, **overrides)

            adapter_builder = getattr(self.module, "build_default_adapters", None)
            if not callable(adapter_builder):
                raise AuditIntegrationError(
                    "modules.global_audit does not expose build_default_adapters() "
                    "required for browser search."
                )
            audit_kwargs["adapters"] = adapter_builder(
                browser_search=True,
                browser_config=browser_config,
            )

        report = self.module.run_global_audit(
            self._build_proposal(query),
            **audit_kwargs,
        )
        data = to_mapping(report)
        statuses = list(data.get("search_status") or [])
        successful = [
            item for item in statuses
            if str(item.get("status", "")).lower() in {"ok", "no_results"}
        ]
        if not successful:
            details = "; ".join(
                f"{item.get('provider', 'unknown')}={item.get('status', 'unknown')}"
                for item in statuses
            ) or "global_audit returned no provider status"
            raise AuditIntegrationError(
                "Global patent search did not complete at any structured provider; "
                "portal-only, timeout and authentication states are not zero-hit searches. "
                + details
            )

        scores = {
            str(item.get("publication_number") or "").upper(): item.get("overall_similarity")
            for item in (data.get("dedup_summary") or {}).get("top_matches", [])
        }
        records = []
        for record in data.get("prior_art") or []:
            item = dict(record) if isinstance(record, Mapping) else to_mapping(record)
            key = str(item.get("publication_number") or "").upper()
            if key in scores and scores[key] is not None:
                item["relevance_score"] = scores[key]
            item.setdefault("url", item.get("source_url", ""))
            item.setdefault("applicant", ", ".join(item.get("applicants") or []))
            records.append(item)
        return records, data

    @staticmethod
    def _filter_jurisdictions(
        records: Sequence[Mapping[str, Any]],
        jurisdictions: Sequence[str],
    ) -> list[dict[str, Any]]:
        allowed = {str(item).strip().upper() for item in jurisdictions if str(item).strip()}
        if not allowed:
            return [dict(item) for item in records]
        return [
            dict(item) for item in records
            if not item.get("jurisdiction")
            or str(item.get("jurisdiction")).strip().upper() in allowed
        ]

    def search(
        self,
        query: str,
        jurisdictions: Sequence[str],
        limit: int = 20,
    ) -> Sequence[Mapping[str, Any]]:
        records, _ = self._run_search(query, limit)
        return self._filter_jurisdictions(records, jurisdictions)[:limit]

    def incremental_search(
        self,
        query: str,
        jurisdictions: Sequence[str],
        limit: int = 20,
    ) -> Sequence[Mapping[str, Any]]:
        # A fresh independent audit run is intentionally used; no drafting
        # state or previous proposal context is passed to the examiner.
        records, _ = self._run_search(query, limit)
        return self._filter_jurisdictions(records, jurisdictions)[:limit]

    def review_claim_support(
        self,
        claims: Sequence[str],
        evidence: Sequence[Mapping[str, Any]],
    ) -> Sequence[Mapping[str, Any]]:
        evidence_rows = [
            dict(item) if isinstance(item, Mapping) else to_mapping(item)
            for item in evidence
        ]
        description = "\n".join(
            str(item.get("text") or item.get("abstract") or item.get("title") or "")
            for item in evidence_rows
        ).strip()
        results: list[dict[str, Any]] = []
        for claim in claims:
            proposal = self.module.TechnicalProposal(
                title="Patent claim support review",
                technical_solution=description,
                description=description,
                claims=[str(claim)],
                language="zh",
            )
            report = self.module.IndependentPatentExaminer().examine(proposal, prior_art=[])
            findings = [
                item for item in getattr(report, "findings", [])
                if getattr(item, "category", "") == "权利要求支持"
            ]
            finding = findings[0] if findings else None
            severity = getattr(finding, "severity", "unknown")
            supported = severity == "low"
            results.append({
                "claim": str(claim),
                "supported": supported,
                "evidence_ids": [str(index) for index, row in enumerate(evidence_rows)
                                 if str(row.get("text") or "").strip()],
                "unsupported_features": [] if supported else [str(claim)],
                "rationale": (
                    getattr(finding, "analysis", "")
                    if finding is not None
                    else "Independent examiner did not return a claim-support finding."
                ),
                "severity": severity,
            })
        return results
