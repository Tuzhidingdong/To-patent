# Third-party notices

This repository contains a small set of vendored helper scripts. The scripts remain under their respective upstream licenses; their presence does not relicense the repository as a whole.

## Apache License 2.0

Source: https://github.com/TujinoO/Skill-Patent_Writing, directory skills/cn-patent-writing/scripts/.

The following files are copied from the upstream repository without intentional source changes:
- modules/drafting/extract_pdf_text.py — upstream extract_pdf_text.py.
- modules/drafting/math_to_omml.py — upstream math_to_omml.py.
- modules/drafting/render_flowchart_svg.py — upstream render_flowchart_svg.py.
- modules/drafting/render_patent_docx.py — upstream render_patent_docx.py.
- modules/drafting/build_patent_package.py — upstream build_patent_package.py.
- modules/drafting/validate_patent_draft.py — upstream validate_patent_draft.py.
- modules/drafting/audit_claims.py — upstream audit_claims.py.

License text: licenses/Apache-2.0.txt. These files are distributed under Apache License, Version 2.0. No upstream NOTICE file was present in the source repository at the time of review.

## MIT License

Source: https://github.com/HuangXinzhe/cn-patent-drafting, directory scripts/.

The following files are copied from the upstream repository without intentional source changes:
- modules/revision/append_revision_log.py — upstream append_revision_log.py.
- modules/revision/make_output_paths.py — upstream make_output_paths.py.

Copyright (c) 2026 Huang Xinzhe. License text: licenses/MIT.txt.

## Reviewed but not copied

https://github.com/snipp-zha/Paper-to-patent-Skill was reviewed as a functional reference for the paper-to-patent workflow. GitHub reports no declared repository license (license: null); therefore no source code from that repository is redistributed here.

## First-party code

core/, to_patent.py, module package initializers, tests, workflow documentation, and CI configuration are newly authored for this repository. This notice does not grant an additional license to those first-party files.
