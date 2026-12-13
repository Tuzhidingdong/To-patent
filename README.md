# To-patent v0.1.0

To-patent is an Agent-oriented workflow for Chinese patent drafting and filing preparation. It connects source reading and technical synthesis with deterministic document generation, loss-preserving revision, independent prior-art audit, and human-supervised CNIPA draft entry.

## Install

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m playwright install chromium
```

## Drafting: two paths

**Paper + SI planning**

```powershell
python to_patent.py --mode draft --paper .\paper.pdf --si .\supporting-information.pdf --output-dir .\case-output
```

Repeat `--si` for multiple files. This path extracts source content, separates actionable technical features from scientific mechanisms, searches prior art, and produces a conservative initial draft and five-book package.

**Agent-authored JSON → deterministic compiler**

```powershell
python to_patent.py --mode draft --draft-json .\draft.json --output-dir .\case-output
```

This route is for an Agent that has already read the complete paper and SI, synthesized claimable technical features, and authored a structured JSON draft. It performs no source reading or network search and does not silently rewrite claim wording.

Required JSON fields: `title`, `claims`, `description_paragraphs`, `abstract`, `drawings`, and `evidence_ledger`. `formulas` is an optional array (use `[]` when none). Text arrays accept strings or objects with a `text`, `latex`, or `content` field. Figure entries accept `number`, `caption`/`title`, `orientation`, `nodes` (each with an id and label), `edges` (from/to node IDs), or simplified `node_labels`. See [examples/draft.json](examples/draft.json).

The compiler emits `五书/` (five DOCX books and validation report), `五书/figures/` (300-DPI monochrome PNG preview, JPG and TIFF), `ckeditor/` (four clean HTML fragments), `evidence-ledger.json`, the original JSON copy, `compiler-report.json`, and `cnipa_submission.template.json`. The submission template uses relative paths and CKEditor mode; replace all `TODO_REQUIRED` applicant/inventor/contact values before use.

The writer inserts formulas in native OMML containers and checks continuous [0001] numbering, formula count, figure references, abstract length, drawing color mode, dimensions, DPI and drawing-batch size. Review rendered files: a structural pass is not legal approval.

## Loss-preserving revision

Create an `edits.json` array with exact `before`, `after`, `reason` (optionally `paragraph_index` and `occurrence`), then run:

```powershell
python to_patent.py --mode revise --source .\source.docx --output .\revised.docx --edits-json .\edits.json
```

The source file is never overwritten. The engine checks untouched package parts, paragraph/run properties, OMML subtrees, paragraph structure and numbering, and then performs incremental prior-art search and claim-support review. Inspect the revision log; failed gates block output publication.

## Independent examination

Run in a fresh Agent/reviewer context with no access to the original drafting conversation or desired conclusion:

```powershell
python to_patent.py --mode audit --input .\disclosure.json --output .\audit-output --browser-search
```

The report should contain a three-step inventive-step analysis: closest prior art; distinguishing features and objective technical problem; and whether the skilled person would have arrived at the claimed solution. Search-provider failure/login states are not no-hit results. Heuristic scores are not legal conclusions.

## CNIPA draft entry

Use an independent local directory and isolated browser profile for each application:

```powershell
msedge.exe --remote-debugging-port=9223 --user-data-dir="D:\CNIPA\case-001-profile"
python to_patent.py --mode submit --config .\case-output\cnipa_submission.template.json --cdp-endpoint http://127.0.0.1:9223 --selectors .\modules\cnipa_submit\selectors\cnipa_real_selectors.json --work-dir .\case-output\cnipa-run
```

Dry-run is the default. The workflow may prefill fields, validate, preview, save a draft and hand control to a human. It must not click formal submit, signature, payment or declaration controls. The `--live` flag does not authorize unattended filing; the final filing action remains human-operated.

## Network configuration quick reference

| Route | Settings | Notes |
|---|---|---|
| EPO OPS | `EPO_OPS_KEY`, `EPO_OPS_SECRET` | OAuth client credentials; without both, the adapter returns `requires_credentials`, not a no-results result. |
| HTTP proxy | `HTTPS_PROXY`, `HTTP_PROXY`, optional `PATENT_SEARCH_PROXY`; timeout `PATENT_SEARCH_HTTP_TIMEOUT` | Explicit transport options take precedence over environment variables. |
| CDP/browser | `PATENT_SEARCH_CDP_URL`, `PATENT_SEARCH_USER_DATA_DIR`; CLI `--browser-cdp-url` and submit `--cdp-endpoint` | CDP attaches to a logged-in browser and retains its existing network configuration. CNIPA SOP uses port 9223. |

Other browser search settings: `PATENT_SEARCH_HEADLESS`, `PATENT_SEARCH_TIMEOUT_MS`, `PATENT_SEARCH_SETTLE_MS`, and `PATENT_SEARCH_CNIPA_URL`. Keep tokens, proxy credentials, cookies and browser profiles out of Git.

## Safety and quality boundaries

- Never invent experimental data, embodiments, parameter ranges, citations, source anchors, formula/figure IDs, publication dates, search hits or applicant data.
- Keep scientific mechanisms separate from claimable technical features; unsupported features require inventor confirmation.
- Provider timeout, authentication, login wall, missing full text or unavailable Playwright is not proof that no prior art exists.
- Never overwrite a source DOCX or skip revision-integrity / claim-support gates.
- Applicant/inventor identity, credentials, cookies and browser profiles are private local data.
- No unattended CNIPA formal submission, electronic signature, payment, declaration or confirmation of applicant intent. Final filing requires an authorized human.
- The tool is not legal advice and does not guarantee patentability or grant.

## Test

```powershell
pytest core/ tests/ -m "not network"
```

Public endpoint smoke tests are opt-in. See [NOTICE.md](NOTICE.md) for full upstream attribution and license details. v0.1.0 acknowledges Apache-2.0 helpers from TujinoO/Skill-Patent_Writing and MIT helpers from HuangXinzhe/cn-patent-drafting; Paper-to-patent-Skill was reviewed as a reference only, with no code copied because no license was declared.
