# Global patent search and independent audit

## Scope

The global-audit module accepts a self-contained technical disclosure and runs an independent prior-art search and preliminary examination. It does not read drafting-session state, prompt history, generated draft commentary, or authoring context.

The main API is GlobalAuditRunner.run(TechnicalProposal). The command-line entry point reads a UTF-8 JSON object and emits audit_report.json plus audit_report.md.

## Search providers

| Provider | Adapter behavior | Credentials / limitations |
| --- | --- | --- |
| CNIPA | Public PSS conventional-search portal URL; parse server-rendered patent links when exposed | The public portal is JavaScript-driven and is not treated as a stable anonymous JSON API. A portal-only result retains the exact search link. |
| Google Patents | Public search URL and HTML patent-link extraction | HTML structure may change or block automated access; the query URL is retained. |
| WIPO PATENTSCOPE | Public structured-search portal URL and HTML patent-link extraction | Web session/cookie or dynamic rendering may be required; no unauthenticated private API is assumed. |
| EPO OPS | OPS published-data search with OAuth client credentials | Set EPO_OPS_KEY and EPO_OPS_SECRET. The adapter parses the OPS XML response. |
| USPTO PatentsView | PatentSearch publication endpoint | Set PATENTSVIEW_API_KEY; the official API requires the X-Api-Key header and enforces rate limits. |
| USPTO Patent Public Search (PPUBS) | Optional browser adapter at ppubs.uspto.gov | Requires USPTO.gov sign-in; reuse a logged-in CDP browser. |
| J-PlatPat | Reserved portal adapter and public entry URL | No undocumented browser scraping is attempted. |
| KIPRIS | Reserved Open API adapter | Set KIPRIS_API_KEY and configure the approved service endpoint when available; this version does not guess account-specific endpoint contracts. |

All search sources implement the same AdapterResponse status contract. Statuses include ok, no_results, portal_only, requires_credentials, not_configured, timeout, unavailable and error. A missing/blocked endpoint is not silently reported as zero prior-art hits. `portal_only` means the portal responded but the server-rendered result page did not expose records to this parser; it is not a zero-hit search. The live smoke suite requires at least one real public portal (CNIPA PSS, Google Patents, or WIPO PATENTSCOPE) to respond successfully.

## Proxy, timeout and browser-rendered search

HttpTransport prefers reusable httpx connection pooling and retains a stdlib urllib fallback. Proxy precedence is explicit HttpTransport arguments/config, PATENT_SEARCH_PROXY, then HTTP_PROXY / HTTPS_PROXY. The default HTTP timeout is eight seconds; set PATENT_SEARCH_HTTP_TIMEOUT or pass a timeout/config value to change it. Google Patents, WIPO, EPO OPS, PatentsView and CNIPA adapters inherit the configured transport timeout.

Browser mode is opt-in and runs in the same SearchCoordinator and independent audit report:

    python to_patent.py --mode audit --input disclosure.json --browser-search
    python to_patent.py --mode audit --input disclosure.json --browser-search --browser-cdp-url http://127.0.0.1:9222
    python to_patent.py --mode audit --input disclosure.json --browser-search --browser-user-data-dir C:\PatentBrowserProfile

Browser adapters replace the HTTP-only Google Patents, WIPO and CNIPA providers and add USPTO PPUBS; EPO OPS, PatentsView, J-PlatPat and KIPRIS keep their existing adapters. A new Chromium process receives the configured proxy. CDP attachment reuses the existing browser's cookies and network settings.

Install Playwright's Chromium binary with python -m playwright install chromium. The CLI also accepts PATENT_SEARCH_CDP_URL, PATENT_SEARCH_USER_DATA_DIR, PATENT_SEARCH_HEADLESS, PATENT_SEARCH_TIMEOUT_MS, PATENT_SEARCH_SETTLE_MS and PATENT_SEARCH_CNIPA_URL. USPTO PPUBS requires an authenticated USPTO.gov browser session.

Chinese-English query expansion uses an offline glossary and supports an injected translator callable. IPC and CPC codes are combined with keyword expressions. The coordinator submits provider searches concurrently and de-duplicates records by normalized publication number, preferring the most complete bibliographic record.

## Runtime and outputs

A normal run has a 60-second global deadline. Individual HTTP calls have bounded timeouts and are executed concurrently. Results are deduplicated before similarity analysis and examiner review.

The CLI accepts a technical disclosure JSON object with these fields:

- title
- technical_field
- technical_problem
- technical_solution
- beneficial_effects
- claims
- description
- core_features
- keywords
- ipc
- cpc
- industrial_applicability
- utility_statement
- formal_issues
- language

Example invocation:

    python -m modules.global_audit.cli --input disclosure.json --output audit-output --timeout 60

The report conclusion is one of:
- 建议提交
- 需规避修改
- 风险过高拦截

Both outputs include source status, evidence links, findings and proposed amendments.

## Similarity semantics

The dedup engine combines:
1. Keyword overlap (Jaccard score over Chinese bigrams and English tokens).
2. Optional embedding cosine similarity, only when a real embedding provider is injected.
3. Feature-by-feature coverage against titles, abstracts, claims and extracted technical features.

If no embedding provider is configured, semantic_similarity is null and the overall score is reweighted over lexical and feature coverage. A lexical score is never presented as a semantic score.

## Examiner checklist

The examiner is independent of drafting state and performs a rule-based preliminary check:
- Novelty: whether a single retrieved document appears to disclose the extracted claim features.
- Inventive step: three-step structure (closest prior art, distinguishing features/objective technical problem, and possible teaching to combine).
- Industrial applicability/practicality: whether the disclosure identifies a repeatable use or effect.
- Claim support: feature coverage against the description, with Article 26(4) as the legal reference.
- Formalities: basic title, claim numbering, dependency references and required-text checks.

The heuristic is only a locator for potential issues. It is not a legal conclusion on claim construction, priority, disclosure dates, effective prior art, enablement, or obviousness. Final review must inspect full documents and legal status.

## Tests

Default tests are deterministic and network-free:

    python -m pytest -q

Public endpoint search smoke tests are optional because they depend on external network conditions and provider availability:

    RUN_PUBLIC_SMOKE=1 python -m pytest -q -m network

The smoke suite records a result for each public provider; it does not treat authentication-required or browser-only portals as successful structured searches.
