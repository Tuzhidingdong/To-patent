"""End-to-end global search and independent examination orchestration."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from .dedup import DedupEngine
from .examiner import IndependentPatentExaminer
from .models import AuditReport, TechnicalProposal
from .searchers import SearchCoordinator, build_default_adapters
from .searchers.base import PatentSearchQuery


class GlobalAuditRunner:
    def __init__(
        self,
        coordinator: SearchCoordinator | None = None,
        examiner: IndependentPatentExaminer | None = None,
        dedup_engine: DedupEngine | None = None,
        *,
        translator=None,
    ):
        self.coordinator = coordinator or SearchCoordinator(build_default_adapters())
        self.dedup_engine = dedup_engine or DedupEngine()
        self.examiner = examiner or IndependentPatentExaminer(self.dedup_engine)
        self.translator = translator

    def run(
        self,
        proposal: TechnicalProposal,
        *,
        timeout_seconds: float = 60.0,
        max_results_per_provider: int = 25,
        output_dir: str | Path | None = None,
    ) -> AuditReport:
        """Search providers concurrently, compare hits, then issue an independent report."""
        query = PatentSearchQuery.from_proposal(
            proposal, max_results=max_results_per_provider, translator=self.translator
        )
        prior_art, statuses = self.coordinator.search(query, timeout_seconds=timeout_seconds)
        matches = self.dedup_engine.compare(proposal, prior_art)
        report = self.examiner.examine(
            proposal, prior_art, dedup_matches=matches, search_status=statuses
        )
        if output_dir is not None:
            report.write_outputs(output_dir)
        return report


def run_global_audit(
    proposal: TechnicalProposal,
    *,
    adapters: Iterable | None = None,
    timeout_seconds: float = 60.0,
    max_results_per_provider: int = 25,
    output_dir: str | Path | None = None,
    translator=None,
    embedding_provider=None,
) -> AuditReport:
    dedup = DedupEngine(embedding_provider=embedding_provider)
    coordinator = SearchCoordinator(
        list(adapters) if adapters is not None else build_default_adapters()
    )
    examiner = IndependentPatentExaminer(dedup)
    return GlobalAuditRunner(
        coordinator, examiner, dedup, translator=translator
    ).run(
        proposal,
        timeout_seconds=timeout_seconds,
        max_results_per_provider=max_results_per_provider,
        output_dir=output_dir,
    )
