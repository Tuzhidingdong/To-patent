---
name: to-patent
description: Evidence-traceable Chinese patent drafting, revision, independent audit, and CNIPA submission preparation.
---

# To-patent workflow

## Purpose
Convert technical papers and supporting materials into structured Chinese patent drafts while retaining source-page, formula, and figure traceability. This repository is a workflow scaffold and engineering toolkit; it does not provide legal advice, guarantee grantability, or autonomously complete a filing.

## CLI routing
Run python to_patent.py with one of the modes draft, revise, audit, or submit. The current CLI is an executable router; workflow implementations are maintained behind their package boundaries.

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
