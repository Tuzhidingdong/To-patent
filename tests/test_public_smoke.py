"""Opt-in live search smoke tests; never required for normal CI."""

from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import pytest

from modules.global_audit.searchers import PatentSearchQuery, build_default_adapters


@pytest.mark.network
def test_public_patent_search_interfaces_smoke():
    if os.getenv("RUN_PUBLIC_SMOKE") != "1":
        pytest.skip("set RUN_PUBLIC_SMOKE=1 to contact public patent databases")
    adapters = build_default_adapters()
    query = PatentSearchQuery(
        title="semiconductor device",
        technical_solution="semiconductor device thermal management",
        keywords=["semiconductor device", "半导体器件"],
        ipc=["H01L"],
        max_results=3,
    )
    started = time.monotonic()
    results = []
    with ThreadPoolExecutor(max_workers=len(adapters)) as pool:
        futures = {pool.submit(adapter.search, query): adapter for adapter in adapters}
        for future in as_completed(futures, timeout=55):
            results.append(future.result())
    elapsed = time.monotonic() - started
    assert len(results) == len(adapters)
    assert elapsed < 60
    allowed_states = {
        "ok", "no_results", "portal_only", "requires_credentials",
        "not_configured", "unavailable", "error",
    }
    assert all(result.status in allowed_states for result in results)
    # At least one actual public search portal must respond; the reserved JP/KR
    # adapters and missing API credentials do not count as a live endpoint.
    public_portals = {"CNIPA", "Google Patents", "WIPO PATENTSCOPE"}
    assert any(
        result.provider in public_portals and result.status in {"ok", "portal_only"}
        for result in results
    ), "No public patent search portal responded successfully."
    # Keep the per-provider status visible in CI logs without assuming every portal is scrapeable.
    for result in sorted(results, key=lambda item: item.provider):
        print(
            f"{result.provider}: {result.status}; "
            f"{len(result.records)} records; {result.elapsed_seconds:.2f}s; "
            f"{result.search_url}; error={result.error}"
        )
