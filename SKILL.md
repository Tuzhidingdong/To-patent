---
name: to-patent
description: Evidence-traceable Chinese patent drafting, revision, independent audit, and CNIPA submission preparation.
---

# To-patent workflow

## Purpose
Convert technical papers and supporting materials into structured Chinese patent drafts while retaining source-page, formula, and figure traceability. This repository is a workflow scaffold and engineering toolkit; it does not provide legal advice, guarantee grantability, or autonomously complete a filing.

## CLI routing
Run python to_patent.py with one of the modes draft, revise, audit, or submit. The root CLI forwards audit options to the global-audit module. Browser-rendered retrieval is opt-in:

    python to_patent.py --mode audit --input disclosure.json --browser-search
    python to_patent.py --mode audit --input disclosure.json --browser-search --browser-cdp-url http://127.0.0.1:9222

Install the requirements from requirements.txt and Chromium using python -m playwright install chromium. Use --browser-user-data-dir PATH to launch a persistent browser profile; the default browser mode is headless. A configured HTTP proxy is applied to newly launched Chromium. An attached CDP browser retains its existing network configuration.

## Patent search network configuration
- HTTP clients read HTTP_PROXY and HTTPS_PROXY, with PATENT_SEARCH_PROXY as a universal fallback.
- Explicit transport configuration (proxy, proxies, timeout, backend) takes precedence over environment values.
- Set PATENT_SEARCH_HTTP_TIMEOUT to override the default HTTP request timeout.
- HTTP transport prefers reusable httpx connection pooling and retains a stdlib urllib fallback.
- Browser settings may use PATENT_SEARCH_CDP_URL, PATENT_SEARCH_USER_DATA_DIR, PATENT_SEARCH_HEADLESS, PATENT_SEARCH_TIMEOUT_MS, PATENT_SEARCH_SETTLE_MS, and PATENT_SEARCH_CNIPA_URL.
- USPTO Patent Public Search requires USPTO.gov authentication; attach to a logged-in local browser session.

## Search status semantics
Only an explicit portal no-results message may produce no_results. HTTP 412, authentication pages, timeout, unavailable Playwright, and pages without structured rendered records remain portal_only/login_required/timeout/unavailable. These states are not zero-hit searches.

## Shared contracts
All modules exchange Pydantic contracts from core/schema.py:
- EvidenceLedger: paper page/formula/figure anchors mapped to patent technical features.
- PriorArtRecord: global patent search hit and feature-level conflict information.
- AuditReport: novelty, inventiveness, utility, duplicate-rate, heuristic score, and blocking items.
- SubmissionState: CNIPA submission progress, uploaded files, and explicit human handoff.

Use model_dump(mode="json") for JSON payloads and model_json_schema() to export the JSON Schema definition.

## Module boundaries
- modules/drafting/: PDF extraction, equations, flowchart rendering, DOCX rendering and package assembly.
- modules/revision/: versioned output paths and append-only revision history.
- modules/global_audit/: independent review and prior-art audit orchestration.
- modules/cnipa_submit/: submission checklist/state tracking. Actual portal submission must remain gated by human approval.

## Evidence and legal-quality rules
1. Do not invent page numbers, formula identifiers, figure numbers, patent publications, claims, or search results.
2. Mark unsupported technical details as requiring inventor confirmation; do not silently fill gaps.
3. Similarity and grant-probability values are heuristic metadata, not legal conclusions.
4. Treat published papers and public disclosures as potential novelty-impacting prior art; preserve exact publication dates.
5. Any CNIPA electronic submission, signature, applicant identity, fee, or declaration action requires an authorized human operator.

## Validation
Install requirements.txt, then run:

    pytest core/
    pytest tests/

Third-party vendored files and their original licenses are listed in NOTICE.md.
