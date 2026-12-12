"""Adapter for the concrete GlobalAuditRunner API.

The independent audit module exposes TechnicalProposal/run_global_audit and an
IndependentPatentExaminer, rather than a generic gateway. This adapter keeps
drafting/revision independent from those implementation details.
"""
from __future__ import annotations

import re
from typing import Any, Mapping, Sequence

from .audit_protocol import AuditIntegrationError, to_mapping


class GlobalAuditRunnerAdapter:
    def __init__(self, global_audit_module):
        self.module = global_audit_module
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
        report = self.module.run_global_audit(
            self._build_proposal(query),
            max_results_per_provider=max(1, min(int(limit), 100)),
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
