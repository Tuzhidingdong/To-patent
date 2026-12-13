# Changelog

## v0.1.0 — Agent Skill orchestration and release

### Added
- Deterministic `--draft-json` compilation for Agent-authored drafts, without source parsing or network calls.
- One-step generation of five DOCX books, editable OMML formula containers, 300-DPI monochrome drawing assets, four CKEditor HTML fragments, evidence-ledger export and CNIPA submission template.
- Four Agent SOPs: paper/SI drafting, loss-preserving revision, independent examination and human-supervised CNIPA draft entry.
- EPO OPS OAuth, proxy and CDP 9223 configuration quick reference.
- Structured draft example and compiler/template integration tests.

### Changed
- README, SKILL.md and manifest describe the v0.1.0 Agent workflow and safety requirements.
- Aligned package and CLI version metadata with v0.1.0.

### Safety
- CNIPA remains dry-run by default; no unattended formal submit, signature, payment or declaration.
- Applicant/inventor identity, OAuth secrets, proxy credentials, cookies and browser profiles remain local-only.
- Tool output is not legal advice or a guarantee of patentability/grant.

### Upstream acknowledgements
- Apache-2.0 helpers from [TujinoO/Skill-Patent_Writing](https://github.com/TujinoO/Skill-Patent_Writing).
- MIT revision helpers from [HuangXinzhe/cn-patent-drafting](https://github.com/HuangXinzhe/cn-patent-drafting).
- [snipp-zha/Paper-to-patent-Skill](https://github.com/snipp-zha/Paper-to-patent-Skill) reviewed as a functional reference only; no code copied because no license was declared.
- Full file-level credits and license texts are in `NOTICE.md`.
