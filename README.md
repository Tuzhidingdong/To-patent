# To-patent

A modular, evidence-traceable toolkit for preparing Chinese patent application materials, with paper-to-patent drafting, loss-preserving revision, independent prior-art audit, and human-authorized filing support.

## Workflow

The four top-level modes are draft, revise, audit, and submit. Cross-module data contracts live in core/schema.py. Operating rules and third-party attribution are documented in SKILL.md and NOTICE.md.

## Quick start

    python -m pip install -r requirements.txt
    python to_patent.py --mode draft
    pytest core/ tests/

## Paper and Supporting Information to five books

Install the dependencies above, plus PyMuPDF for improved PDF layout extraction when desired (pypdf is the supported fallback).

    python -m modules.drafting.cli --paper ./paper.pdf --si ./supporting-information.pdf --output-dir ./patent-output

Repeat --si for multiple Supporting Information files. The planner extracts technical content from the paper and SI, separates scientific mechanisms (technical rationale/beneficial effects) from material/process/method/apparatus features, and dispatches concurrent searches through modules.global_audit. It writes a "专利撰写规划与避重方案.docx" report plus five separate DOCX books: claims, description, abstract, drawings, and abstract drawing.

The abstract validator enforces 300 non-whitespace characters maximum; the description validator enforces continuous [0001] numbering, OMML formula presence, drawing-reference consistency, and monochrome 300-DPI line art. The first draft is deliberately conservative: it does not fabricate experimental values and flags missing disclosure for completion.

## Loss-preserving revision of an existing DOCX

Prepare an edits JSON array. Each entry has before, after, reason, and optionally paragraph_index and occurrence.

    python -m modules.revision.cli --source ./existing-patent.docx --output ./revised-patent.docx --edits-json ./edits.json

The revision engine edits only WordprocessingML text nodes in word/document.xml. It verifies that all other package parts, Run/paragraph properties, OMML formula subtrees, paragraph count, and [0001] paragraph-number prefixes remain unchanged. The source file is never overwritten.

Every attempt writes a sibling revision-log JSON with edit positions, before/after text, reasons, incremental prior-art results, claim-support results, and integrity checks. Publishing is blocked when global search is incomplete, high-similarity prior art is found, or claim support is missing/negative.

## Global audit integration

The audit adapter supports the formal gateway contract in core/audit_protocol.py and the concrete GlobalAuditRunner API (TechnicalProposal, run_global_audit, IndependentPatentExaminer). Global search must report at least one structured provider success/no-results state; portal-only, timeout, and authentication states are not treated as successful zero-hit searches.

The independent audit implementation is supplied by the separate global-search-and-examiner change. Install/merge that module before running online patent drafting or revision. Until then, online audit calls fail closed.

## Important boundary

Generated documents are technical first drafts and audit reports are preliminary screening aids. Neither is a legal opinion or an assurance of grant. A qualified patent professional must verify claim scope, disclosure support, prior-art completeness, legal status, formalities, and filing readiness. The submission module does not silently sign or file documents.
