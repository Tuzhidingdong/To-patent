---
name: to-patent
description: Evidence-traceable Agent Skill for Chinese patent drafting, DOCX revision, independent examination and CNIPA draft entry.
---

# To-patent Agent Skill

## Mission

Use the Agent/LLM for complete source reading, technical synthesis, claim drafting and reasoning. Use scripts for deterministic document compilation, validation, file-integrity checks, prior-art retrieval and browser form operations. The source is the authority: scripts must not invent technical content, and fluent model prose is not evidence.

Four modes: `draft`, `revise`, `audit`, `submit`. Install requirements with `python -m pip install -r requirements.txt`; install Playwright Chromium with `python -m playwright install chromium`.

## SOP 1 — Paper + SI → patent

1. **Read every source to completion before marking gaps.** Exhaustively read all files under `paper/` and `si/`, including Methods, Experimental Section, every table cell, all figure captions, supplementary figures, appendices, headers/footers and equations. Inspect extracted text and page images when extraction appears incomplete. Only after this full read may an item be marked `[TO CONFIRM]`; do not use it as a shortcut for missing source review. Record source hashes and exact page/section/table/figure/equation anchors in the evidence ledger.
2. **Extract claimable implementation.** Separate concrete compositions, materials, apparatus structures, manufacturing/process/method steps, parameter ranges and control logic from scientific mechanisms, hypotheses, energy/kinetic explanations and observed effects. Mechanisms can explain technical effects but are not claimable implementation by themselves.
3. **Prior-art search before final claims.** Search available CN, WO, US, EP, JP and KR sources; use browser adapters for interactive/login portals. Compare feature-by-feature and preserve publication dates, sources and query scope. Timeout, login-required and unavailable providers must never be reported as zero hits.
4. **Agent writes `draft.json`.** Include `title`, `claims`, `description_paragraphs` or structured `specification`, `abstract`, `formulas`, `drawings`, and `evidence_ledger`. Map every material claim feature to an exact source file and verifiable page/figure/table/paragraph anchor. Evidence ledgers and source anchors belong only in `evidence-ledger.json`; never place evidence IDs, paper paragraph numbers, source filenames or internal review notes in the specification body. State unsupported details as limitations; do not fabricate parameter ranges or experimental results.
5. **Apply mandatory CNIPA drafting rules.**
   - The claims book and `claims.html` start with claim `1.`; do not render the invention title or a standalone claims heading before claim 1.
   - Use exactly these five specification chapters, in order: 技术领域、背景技术、发明内容、附图说明、具体实施方式. Never insert generic placeholder sentences for technical field/background.
   - Multiple dependent claims must not cite another multiple dependent claim (no “多引多”).
   - Independent claims must define a supported, workable process window; dependent claims narrow it progressively. Put material performance/precise characterization thresholds in product claims, not as isolated measured single points in method claims.
   - Ratios must state their basis and units (for example g/mL or g/g); vague exclusions such as “不包括高温焙烧” need an objective temperature/parameter threshold.
   - Use Chinese statutory units throughout; convert gal, psi, inch, ft, lb and °F to lawful SI/Chinese legal units with explicit conversion before release.
   - Put formulas at their point of use with `{{EQ:eq1}}` placeholders so DOCX compilation inserts native OMML inline.
6. **Compile and validate.** Formal-submission mode is fail-closed by default; do not pass `--allow-draft-markers` for a filing-ready build. That flag is reserved for internal review and downgrades only draft markers/internal review residue to warnings; source-file/paragraph residue and non-statutory units remain hard errors.
   ```powershell
   python to_patent.py --mode draft --draft-json .\draft.json --output-dir .\case-output
   ```
   Inspect `compiler-report.json`, all five DOCX outputs, validation report, four CKEditor fragments, JPG/TIF dimensions and DPI, formulas and figure references, the preserved evidence ledger, and the CNIPA template. Resolve all errors and visually review the rendered documents.
7. **Human release gate.** Obtain inventor/agent confirmation of claim support, enablement, prior-art coverage, publication dates, ownership, IPC and filing readiness. A structural PASS is not a legal opinion.

For a conservative script-generated initial plan (not an Agent-authored final draft):
```powershell
python to_patent.py --mode draft --paper .\paper.pdf --si .\SI.pdf --output-dir .\plan-output
```

## SOP 2 — Loss-preserving patent revision

1. Read the source DOCX and identify exact text changes. Do not reconstruct/re-render the whole source document from extracted text.
2. Create `edits.json` entries with exact `before`, `after`, `reason`; add `paragraph_index` and `occurrence` if needed to disambiguate.
3. Execute:
   ```powershell
   python to_patent.py --mode revise --source .\source.docx --output .\revised.docx --edits-json .\edits.json
   ```
4. Inspect the revision log and integrity map. Untouched package parts, styles, footers/sections, bookmarks, OMML subtrees, paragraph structure and numbering must remain intact. Never overwrite the source DOCX.
5. Require duplicate search and claim-support review for **100% of extracted claims**. Compare every revised claim feature against the description/evidence ledger; inspect all high-similarity results, incomplete providers and terminology/antecedent-basis changes. Failed integrity, search or support gates block release.

## SOP 3 — Independent examination

1. **Isolate context.** Start a fresh reviewer session without the drafting conversation, author rationale, preferred conclusion or internal claim strategy. Provide only the disclosure, claims and source documents required for examination.
2. Prepare neutral `disclosure.json` input describing the technical proposal.
3. Run:
   ```powershell
   python to_patent.py --mode audit --input .\disclosure.json --output .\audit-output --browser-search
   ```
4. Produce a three-step inventive-step opinion: (i) select the closest prior art and establish its date/technical field; (ii) identify distinguishing features and formulate the objective technical problem without importing the claimed solution; (iii) explain whether the skilled person would have arrived at the proposed solution from the cited prior art and common general knowledge. Separately report novelty, claim support, industrial applicability and evidence gaps.
5. Record search-provider coverage, exact publication dates, citations, uncertainty and missing full texts. Heuristic metrics are screening metadata, not legal conclusions.

## SOP 4 — CNIPA draft entry

1. Use a separate local work directory and browser profile for each application. Copy the compiled output into the case folder and replace all `TODO_REQUIRED` applicant, inventor and contact values in `cnipa_submission.template.json`. Confirm applicant identity, address, contact and IPC details with the authorized operator. Keep all identity data out of Git.
2. Start Edge/Chrome with an isolated profile and CDP 9223:
   ```powershell
   msedge.exe --remote-debugging-port=9223 --user-data-dir="D:\CNIPA\case-001-profile"
   ```
   Log in and complete identity verification manually. Attach to the session:
   ```powershell
   python to_patent.py --mode submit --config .\cnipa_submission.template.json --cdp-endpoint http://127.0.0.1:9223 --selectors .\modules\cnipa_submit\selectors\cnipa_real_selectors.json --work-dir .\cnipa-run
   ```
3. **Dry-run is the default.** Prefill the form and CKEditor tabs, upload/validate configured drawings, inspect preflight and save a draft. Review screenshots, validation output, state checkpoint and all portal fields.
4. Hand the browser to the human for final review and filing. Never automate formal submit, signature, payment, declaration or confirmation of applicant intent. `--live` continues only the guarded draft-save/manual-handoff workflow; it does not authorize unattended filing.
5. Store state/screenshots/private config/browser profiles locally with access controls. Never commit passwords, cookies, identity numbers or private browser profiles.

## Network configuration quick reference

### EPO OPS OAuth

```powershell
$env:EPO_OPS_KEY = "..."
$env:EPO_OPS_SECRET = "..."
```
Both are required. Without them the adapter reports `requires_credentials`, not a successful no-hit search.

### Proxy

```powershell
$env:HTTPS_PROXY = "http://127.0.0.1:7890"
$env:HTTP_PROXY = "http://127.0.0.1:7890"
$env:PATENT_SEARCH_PROXY = "http://127.0.0.1:7890"
$env:PATENT_SEARCH_HTTP_TIMEOUT = "30"
```
Explicit transport config takes precedence. Do not commit proxy credentials or secrets.

### CDP / browser

- Search and revision: `--browser-cdp-url http://127.0.0.1:9223` or `PATENT_SEARCH_CDP_URL`.
- CNIPA submit: `--cdp-endpoint http://127.0.0.1:9223`.
- Persistent browser alternative: `--browser-user-data-dir PATH` / `--user-data-dir PATH`.
- Other settings: `PATENT_SEARCH_USER_DATA_DIR`, `PATENT_SEARCH_HEADLESS`, `PATENT_SEARCH_TIMEOUT_MS`, `PATENT_SEARCH_SETTLE_MS`, `PATENT_SEARCH_CNIPA_URL`.
- CDP attaches to an existing browser and retains its current proxy/network configuration.

## Outputs and contracts

- `draft.input.json`: source JSON preserved byte-for-byte.
- `evidence-ledger.json`: supplied evidence ledger; missing anchors are not inferred; all source paragraph/figure/table anchors stay here and never appear in five-book body text.
- `五书/`: five DOCX books and validation report.
- `ckeditor/`: four HTML snippets (`claims`, `description`, `drawings`, `abstract`).
- `cnipa_submission.template.json`: CKEditor paths and drawing assets relative to the template.
- `compiler-report.json`: input hash and artifact paths.
- Shared typed contracts are in `core/schema.py`: EvidenceLedger, PriorArtRecord, AuditReport and SubmissionState.

Run `pytest core/ tests/ -m "not network"`.

## Absolute safety red lines

1. No fabricated experiments, embodiments, numerical ranges, source-page anchors, formula/figure IDs, citations, publication dates, prior-art hits or applicant/inventor details.
2. Never promote a scientific mechanism into a technical feature or claim without a disclosed implementation.
3. Never interpret timeout, authentication, unavailable portal, absent full text or missing browser dependencies as a successful zero-result search.
4. Never overwrite the source DOCX or bypass integrity, full-claim support or duplicate-risk gates.
5. Never send OAuth secrets, proxy credentials, passwords, cookies, identity numbers or private browser profiles to the model or repository.
6. No unattended CNIPA formal submission, signature, payment, declaration or applicant-intent confirmation. Dry-run is default; final filing is a human action.
7. This is a drafting and technical screening aid, not legal advice or a grant guarantee. A qualified patent professional must approve filing readiness.

## Upstream attribution

See `NOTICE.md` for file-level attribution and licenses. Do not copy code from a reviewed source without a compatible license.


## 五书 DOCX 视觉质量与实验数据附图（强制要求）

- 五书 DOCX 的标题、小标题、正文、图题、页眉页脚及样式定义必须使用显式纯黑（RGB `000000`）；不得依赖 Word 默认 Heading 主题颜色或保留非黑色 `themeColor`。中文字体统一使用宋体/黑体，不得依赖主题字体回退。
- 所有含图片的段落必须居中、单倍行距（`WD_LINE_SPACING.SINGLE`）、段前段后间距合理、首行缩进为零；禁止固定值（exactly）行距。图片按等比例缩放，DOCX 安全版心不超过 15.0 cm × 20.5 cm，宽高双限幅，不能只限制宽度。
- `drawings` / `figures` 支持两类附图：`flowchart`（由结构化节点和连线生成）与 `source_image`（从论文 DOCX 的 `word/media/` 解包或 PDF 提取的原始实验图、或基于真实实验数据重绘的图）。数据图字段示例：`{"type":"source_image","number":2,"caption":"实施例1的XRD衍射图","source_image":"extracted/figure-2.png"}`。路径必须指向实际存在的图像文件；不得伪造或凭空生成实验结果。
- 使用 `python -m modules.drafting.prepare_patent_figure SOURCE --output-dir compiled/figures` 将实验图裁去白边、去除浅灰底并输出 300 DPI 灰度 PNG/JPG 与 1-bit TIFF；处理后检查坐标轴、刻度、图例和曲线没有丢失。JPG 使用 L 模式，TIF 使用 1-bit 模式；缩放上限为 16.5 cm × 24.5 cm。
- 凡材料、化学、催化、电池、电极、工艺或器件专利明确涉及实验、表征或性能测试，附图不得只有文字流程图：必须包含支撑实施例的核心实验数据图。每张 `source_image` 数据图都必须在说明书“附图说明”和“具体实施方式”中以相同图号一一对应引用。
- 生成 DOCX 后必须执行 XML 视觉门禁，并生成逐页预览供肉眼检查：`python -m modules.drafting.render_preview compiled/五书/权利要求书.docx compiled/五书/说明书.docx compiled/五书/说明书摘要.docx compiled/五书/说明书附图.docx compiled/五书/摘要附图-预览.docx --output-dir compiled/preview_pages`。工具优先使用 Windows Word COM，其他环境使用 LibreOffice；若两者均不可用，必须报告转换依赖缺失，不能声称已完成页面渲染。
- 预览检查必须逐页确认无彩色字、无图片裁切、无跨页异常和无空白/重叠图页；任何视觉问题修复后重新生成预览与验证报告。


## 国知局附图纯黑、裁切核验与中文标注（强制）

- 五书 DOCX 严禁任何彩色边框、底纹或装饰性横线；标题不得使用带蓝色底边框的 Word Title 样式。标题必须显式居中、加粗并使用纯黑字体。样式、正文、表格、页眉和页脚中的边框/底纹颜色仅允许黑色、白色、auto 或 none，不得残留主题色。
- 从论文提取多子图时必须逐张设置并核验裁切框。执行示例：
  python -m modules.drafting.prepare_patent_figure SOURCE --output-dir compiled/figures --crop x1,y1,x2,y2
  坐标可使用像素值，也可使用 0–1 归一化比例。工具会生成同源的 *_crop_check.png 红框核验图；在确认红框未截断坐标轴、刻度、图例、曲线和文字，且未带入相邻子图残边及论文面板序号（如 (a)、(b)）后，方可采用处理结果。四边裁切边界附近出现高密度深色像素时，必须检查并处理 CROP_EDGE_TRUNCATION 警告，不得直接忽略。
- 图中所有完整英文单词（包括坐标轴名称、图例文字、曲线/区域注释）必须替换为规范中文。可通过 --labels-json labels.json 指定原图坐标框、中文文本、旋转角度、字号和对齐方式；横排用于 X 轴、图例和注释，Y 轴标题使用逆时针 90° 竖排。覆盖原英文文字时使用纯白底，重绘文字使用纯黑中文字体（优先宋体/黑体）。
- 样品编号（如 SG、HRG、M-HRG、CG）、化学式/峰位符号（如 LiF、C-F、F 1s）、物理量和国际单位（如 2θ、mAh/g、cm⁻¹、eV、Ω）保留原样，不翻译、不改写。不得将样品编号或化学/物理符号误判为英文单词。
- 中文化后仍须输出 300 DPI 灰度 L-JPG 与 1-bit TIFF，并检查图中坐标轴、刻度、图例和曲线完整；不得通过重绘或删改实验数据改变原始曲线、测量点或实验含义。
