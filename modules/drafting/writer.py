"""Generate patent five-book DOCX files, monochrome figures and CNIPA export bundles."""
from __future__ import annotations
import base64
import html
import json
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from .models import DrawingSpec, FiveBookBundle, InventionPlan, PatentDraft
from .docx_visual import (
    add_scaled_picture, apply_docx_visual_defaults, set_document_runs_black,
 )
from .prepare_patent_figure import prepare_patent_figure
from .validator import (
    MAX_DRAWING_BATCH_BYTES, MAX_DRAWING_HEIGHT, MAX_DRAWING_WIDTH,
    validate_five_books,
)

@dataclass(frozen=True)
class CNIPAExportPackage:
    html_fragments: Mapping[str, Path]
    zip_path: Path


def _add_omml_formula(paragraph, formula: str) -> None:
    """Append an editable Office Math formula, using structured LaTeX-to-OMML conversion."""
    from .math_to_omml import latex_to_omml

    converted = latex_to_omml(formula)
    math = converted.find("{http://schemas.openxmlformats.org/officeDocument/2006/math}oMath")
    if math is None:
        raise ValueError("LaTeX converter returned no native m:oMath element.")
    paragraph._p.append(math)


def _draft_sections(draft: PatentDraft) -> dict[str, list[str]]:
    keys = ("technical_field", "background", "invention_content", "figure_descriptions", "embodiments")
    structured = getattr(draft, "specification_sections", {}) or {}
    sections = {key: [str(item) for item in structured.get(key, [])] for key in keys}
    if any(sections.values()):
        if not sections["invention_content"] and not any(sections[key] for key in ("technical_field", "background")):
            sections["invention_content"].extend(str(item) for item in draft.description_paragraphs)
    else:
        for raw in draft.description_paragraphs:
            item = str(raw).strip()
            if not item:
                continue
            if item.startswith(("【技术领域】", "技术领域：")) or ("技术领域" in item and not sections["technical_field"]):
                sections["technical_field"].append(item.replace("【技术领域】", "").replace("技术领域：", "").strip())
            elif item.startswith(("【背景技术】", "背景技术：")) or (("现有技术" in item or "背景技术" in item) and not sections["background"]):
                sections["background"].append(item.replace("【背景技术】", "").replace("背景技术：", "").strip())
            else:
                sections["invention_content"].append(item)
    if not sections["figure_descriptions"]:
        figures = draft.drawings or [DrawingSpec(1, "技术方案流程示意图")]
        sections["figure_descriptions"] = [f"图{figure.number}为{figure.caption}。" for figure in figures]
    return sections


def _formula_map(draft: PatentDraft) -> dict[str, str]:
    identifiers = list(getattr(draft, "formula_ids", []) or [])
    return {
        (identifiers[index] if index < len(identifiers) else f"eq{index + 1}"): formula
        for index, formula in enumerate(draft.formulas)
    }


def _add_numbered_paragraph(document, text: str, number: int, formulas: dict[str, str], used: set[str]) -> None:
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.line_spacing = 1.5
    paragraph.add_run(f"[{number:04d}] ")
    value = str(text)
    cursor = 0
    for match in re.finditer(r"\{\{EQ:([A-Za-z][A-Za-z0-9_-]*)\}\}", value):
        paragraph.add_run(value[cursor:match.start()])
        formula_id = match.group(1)
        if formula_id not in formulas:
            raise ValueError(f"Unknown inline equation placeholder: {{EQ:{formula_id}}}")
        _add_omml_formula(paragraph, formulas[formula_id])
        used.add(formula_id)
        cursor = match.end()
    paragraph.add_run(value[cursor:])


def _html_numbered_paragraph(text: str, number: int, formulas: dict[str, str]) -> str:
    value = str(text)
    cursor = 0
    parts = [f"<p>[{number:04d}] "]
    for match in re.finditer(r"\{\{EQ:([A-Za-z][A-Za-z0-9_-]*)\}\}", value):
        parts.append(html.escape(value[cursor:match.start()]))
        formula_id = match.group(1)
        if formula_id not in formulas:
            raise ValueError(f"Unknown inline equation placeholder: {{EQ:{formula_id}}}")
        parts.append(
            f'<span class="formula" data-equation="{html.escape(formula_id, quote=True)}">'
            f'{html.escape(formulas[formula_id])}</span>'
        )
        cursor = match.end()
    parts.append(html.escape(value[cursor:]))
    parts.append("</p>")
    return "".join(parts)


def export_drawing_assets(source_path: str | Path, output_dir: str | Path, stem: str | None = None) -> dict[str, Path]:
    """Create a monochrome 300-DPI PNG preview plus CNIPA-oriented JPG and TIFF copies."""
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError("Pillow is required to export patent drawings.") from exc

    source = Path(source_path)
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    file_stem = stem or source.stem
    png_path = target / f"{file_stem}.png"
    jpg_path = target / f"{file_stem}.jpg"
    tif_path = target / f"{file_stem}.tif"

    with Image.open(source) as opened:
        grayscale = opened.convert("L")
        width, height = grayscale.size
        scale = min(1.0, MAX_DRAWING_WIDTH / width, MAX_DRAWING_HEIGHT / height)
        if scale < 1.0:
            size = (max(1, int(round(width * scale))), max(1, int(round(height * scale))))
            grayscale = grayscale.resize(size, Image.Resampling.LANCZOS)
        monochrome = grayscale.point(lambda value: 0 if value < 180 else 255, mode="1")
        # PNG remains available for internal review and previews.
        monochrome.save(png_path, format="PNG", dpi=(300, 300), optimize=True)
        # JPEG is grayscale (not RGB) and uses the same capped pixel dimensions.
        monochrome.convert("L").save(
            jpg_path, format="JPEG", dpi=(300, 300), quality=95, subsampling=0, optimize=True
        )
        # TIFF is stored as 1-bit bilevel line art.
        monochrome.save(tif_path, format="TIFF", dpi=(300, 300), compression="tiff_lzw")
    return {"png": png_path, "jpg": jpg_path, "tif": tif_path}


def _make_line_art(path: Path, spec: DrawingSpec) -> Path:
    """Render node/edge figure content as patent-style black-and-white line art."""
    from .render_flowchart_svg import render_png

    nodes = [dict(node) for node in spec.nodes]
    if not nodes:
        labels = list(spec.node_labels) or ["Input", "Process", "Output"]
        nodes = [{"id": f"N{index}", "label": label} for index, label in enumerate(labels, start=1)]
    for index, node in enumerate(nodes, start=1):
        node.setdefault("id", f"N{index}")
        node.setdefault("label", f"Step {index}")
    edges = [dict(edge) for edge in spec.edges]
    if not edges and len(nodes) > 1:
        edges = [{"from": nodes[index]["id"], "to": nodes[index + 1]["id"]} for index in range(len(nodes) - 1)]
    figure = {
        "number": spec.number, "title": spec.caption,
        "orientation": spec.orientation, "nodes": nodes, "edges": edges,
    }
    try:
        render_png(figure, path)
    except UnicodeError:
        # Minimal CI containers may not provide a CJK font; keep the graph renderable.
        fallback = {
            **figure,
            "title": f"Figure {spec.number}",
            "nodes": [{**node, "label": f"Step {index}"} for index, node in enumerate(nodes, start=1)],
        }
        render_png(fallback, path)
    return path


def build_draft(plan: InventionPlan) -> PatentDraft:
    """Create a conservative draft using only source-backed, actionable features."""
    candidates = plan.protection_candidates
    if not candidates:
        raise ValueError(
            "未识别到来源直接披露的可实施技术特征；停止生成五书，不能以待补充占位文本充当正式专利稿。"
        )

    feature_lines = [item.text.rstrip("。.") for item in candidates[:8]]
    first = candidates[0]
    independent = (
        f"一种{plan.title}相关的{first.category}技术方案，其特征在于，"
        f"包括以下技术特征：{feature_lines[0]}。"
    )
    claims = [independent]
    for feature in candidates[1:8]:
        claims.append(f"根据权利要求1所述的技术方案，其特征在于：{feature.text}")

    # Do not invent background, technical effects, or drafting instructions.
    # Missing disclosure remains a gap for inventor review, not formal prose.
    description = [f"本申请涉及{plan.title}相关技术领域。", *feature_lines]
    description.extend(plan.scientific_mechanisms[:3])
    abstract_source = "；".join(feature_lines[:3])
    abstract = f"本申请涉及{plan.title}相关技术，提供一种技术方案。该方案包括：{abstract_source}。"
    if len(re.sub(r"\s+", "", abstract)) > 300:
        abstract = f"本申请涉及{plan.title}相关技术，提供一种技术方案，包括：{feature_lines[0][:120]}。"

    return PatentDraft(
        title=plan.title,
        claims=claims,
        description_paragraphs=description,
        abstract=abstract,
        formulas=list(plan.formulae),
        drawings=[DrawingSpec(1, "技术方案流程示意图", ("Input", "Process", "Output"))],
        limitations=list(plan.limitations),
    )


def _add_plain_black_title(document, text: str) -> None:
    """Add a centered black title without the decorated Word Title style."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from .docx_visual import set_run_black

    from docx.enum.style import WD_STYLE_TYPE

    style_name = "PatentCoverTitle"
    try:
        title_style = document.styles[style_name]
    except KeyError:
        title_style = document.styles.add_style(style_name, WD_STYLE_TYPE.PARAGRAPH)
        title_style.base_style = document.styles["Normal"]
    title_style.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_style.font.name = "黑体"
    title_style.font.bold = True
    paragraph = document.add_paragraph(style=title_style)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run(text)
    run.bold = True
    set_run_black(run, font_name="黑体")


def write_five_books(
    draft: PatentDraft,
    output_dir: str | Path,
    validate: bool = True,
    *,
    allow_draft_markers: bool = False,
) -> FiveBookBundle:
    try:
        from docx import Document
        from docx.shared import Inches
    except ImportError as exc:
        raise RuntimeError("Five-book generation requires python-docx.") from exc

    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    figure_dir = target / "figures"
    figure_dir.mkdir(parents=True, exist_ok=True)
    specs = draft.drawings or [DrawingSpec(1, "技术方案流程示意图")]
    preview_files: list[Path] = []
    submission_files: list[Path] = []
    for spec in specs:
        if spec.figure_type == "source_image":
            if not spec.source_image:
                raise ValueError(f"Figure {spec.number} source_image path is required.")
            assets = prepare_patent_figure(
                spec.source_image, figure_dir, f"figure_{spec.number}"
            )
        else:
            source_png = figure_dir / f"figure_{spec.number}-source.png"
            _make_line_art(source_png, spec)
            assets = export_drawing_assets(source_png, figure_dir, f"figure_{spec.number}")
            source_png.unlink(missing_ok=True)
        preview_files.append(assets["png"])
        submission_files.extend([assets["jpg"], assets["tif"]])

    claims_path = target / "权利要求书.docx"
    claims_doc = Document()
    for number, claim in enumerate(draft.claims, start=1):
        claims_doc.add_paragraph(f"{number}. {claim}")
    set_document_runs_black(claims_doc)
    claims_doc.save(claims_path)
    apply_docx_visual_defaults(claims_path)

    description_path = target / "说明书.docx"
    desc_doc = Document()
    _add_plain_black_title(desc_doc, "说明书")
    desc_doc.add_heading(draft.title, level=1)
    sections = _draft_sections(draft)
    formulas_by_id = _formula_map(draft)
    used_formulas: set[str] = set()
    next_number = 1
    section_content = (
        ("技术领域", sections["technical_field"]),
        ("背景技术", sections["background"]),
        ("发明内容", sections["invention_content"]),
        ("附图说明", sections["figure_descriptions"]),
        ("具体实施方式", sections["embodiments"]),
    )
    for heading, paragraphs in section_content:
        desc_doc.add_heading(heading, level=1)
        for paragraph_text in paragraphs:
            clean_text = re.sub(r"^\s*\[\d{4,}\]\s*", "", str(paragraph_text)).strip()
            if clean_text:
                _add_numbered_paragraph(desc_doc, clean_text, next_number, formulas_by_id, used_formulas)
                next_number += 1
        if heading == "发明内容":
            for formula_id, formula in formulas_by_id.items():
                if formula_id not in used_formulas:
                    _add_numbered_paragraph(desc_doc, f"相关参数关系如下（{formula_id}）：", next_number, {}, set())
                    _add_omml_formula(desc_doc.paragraphs[-1], formula)
                    used_formulas.add(formula_id)
                    next_number += 1
    set_document_runs_black(desc_doc)
    desc_doc.save(description_path)
    apply_docx_visual_defaults(description_path)

    abstract_path = target / "说明书摘要.docx"
    abstract_doc = Document()
    _add_plain_black_title(abstract_doc, "说明书摘要")
    abstract_doc.add_paragraph(draft.abstract)
    set_document_runs_black(abstract_doc)
    abstract_doc.save(abstract_path)
    apply_docx_visual_defaults(abstract_path)

    drawings_path = target / "说明书附图.docx"
    drawings_doc = Document()
    _add_plain_black_title(drawings_doc, "说明书附图")
    for spec, figure_path in zip(specs, preview_files):
        drawings_doc.add_paragraph(f"图{spec.number}：{spec.caption}")
        add_scaled_picture(drawings_doc.add_paragraph(), figure_path)
    set_document_runs_black(drawings_doc)
    drawings_doc.save(drawings_path)
    apply_docx_visual_defaults(drawings_path)

    # Kept as a review-only compatibility artifact. CNIPA submission no longer requires this DOCX.
    abstract_drawing_path = target / "摘要附图-预览.docx"
    abstract_drawing_doc = Document()
    _add_plain_black_title(abstract_drawing_doc, "摘要附图（预览）")
    add_scaled_picture(abstract_drawing_doc.add_paragraph(), preview_files[0])
    abstract_drawing_doc.add_paragraph(f"图{specs[0].number}：{specs[0].caption}")
    set_document_runs_black(abstract_drawing_doc)
    abstract_drawing_doc.save(abstract_drawing_path)
    apply_docx_visual_defaults(abstract_drawing_path)

    bundle = FiveBookBundle(
        claims=claims_path, description=description_path, abstract=abstract_path,
        drawings=drawings_path, abstract_drawing=abstract_drawing_path,
        figure_files=tuple(preview_files), submission_drawings=tuple(submission_files),
    )
    if validate:
        files_map = {
            "claims": claims_path, "description": description_path, "abstract": abstract_path,
            "drawings": drawings_path, "abstract_drawing": abstract_drawing_path,
        }
        all_figure_files = [*preview_files, *submission_files]
        report = validate_five_books(
            files=files_map, abstract_text=draft.abstract, description_docx=description_path,
            figure_references=[f"图{spec.number}" for spec in specs],
            figure_labels=[f"图{spec.number}" for spec in specs],
            figure_paths=all_figure_files, expected_formula_count=len(draft.formulas),
            max_drawing_batch_bytes=MAX_DRAWING_BATCH_BYTES,
            allow_draft_markers=allow_draft_markers,
            figure_types={spec.number: spec.figure_type for spec in specs},
            # Classify only disclosed specification content, not the invention title
            # or claim labels (e.g. "测试材料" is not evidence of testing).
            technical_context=" ".join(
                paragraph for section in sections.values() for paragraph in section
            ),
        )
        report_path = target / "validation-report.json"
        report_path.write_text(json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        if not report.valid:
            report.raise_for_errors()
        bundle = FiveBookBundle(
            claims=bundle.claims, description=bundle.description, abstract=bundle.abstract,
            drawings=bundle.drawings, abstract_drawing=bundle.abstract_drawing,
            figure_files=bundle.figure_files, validation_report=report_path,
            submission_drawings=bundle.submission_drawings,
        )
    return bundle


def export_ckeditor_html_fragments(
    draft: PatentDraft,
    output_dir: str | Path,
    figure_paths: tuple[Path, ...] | list[Path] = (),
) -> dict[str, Path]:
    """Write four CKEditor-safe HTML fragments without document/head/script/style wrappers."""
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    if not draft.claims:
        raise ValueError("A formal claims HTML fragment must contain at least one claim.")
    claims = "".join(f"<p>{number}. {html.escape(text)}</p>" for number, text in enumerate(draft.claims, start=1))
    sections = _draft_sections(draft)
    formulas_by_id = _formula_map(draft)
    description_parts: list[str] = []
    number = 1
    for heading, key in (
        ("技术领域", "technical_field"),
        ("背景技术", "background"),
        ("发明内容", "invention_content"),
        ("附图说明", "figure_descriptions"),
        ("具体实施方式", "embodiments"),
    ):
        description_parts.append(f"<h3>{heading}</h3>")
        for item in sections[key]:
            clean_item = re.sub(r"^\s*\[\d{4,}\]\s*", "", str(item)).strip()
            if clean_item:
                description_parts.append(_html_numbered_paragraph(clean_item, number, formulas_by_id))
                number += 1
        if heading == "发明内容":
            for formula_id, formula in formulas_by_id.items():
                if not any(f"{{{{EQ:{formula_id}}}}}" in item for item in sections[key]):
                    description_parts.append(
                        f'<p>[{number:04d}] 相关参数关系如下（{html.escape(formula_id)}）：'
                        f'<span class="formula" data-equation="{html.escape(formula_id, quote=True)}">{html.escape(formula)}</span></p>'
                    )
                    number += 1
    description = "".join(description_parts)
    abstract = f"<p>{html.escape(draft.abstract)}</p>"
    drawing_parts: list[str] = []
    figures = draft.drawings or [DrawingSpec(1, "技术方案流程示意图")]
    for index, spec in enumerate(figures):
        drawing_parts.append(f"<p>图{spec.number}：{html.escape(spec.caption)}</p>")
        if index < len(figure_paths):
            path = Path(figure_paths[index])
            encoded = base64.b64encode(path.read_bytes()).decode("ascii")
            drawing_parts.append(
                f'<figure><img src="data:image/png;base64,{encoded}" alt="图{spec.number}：'
                f'{html.escape(spec.caption, quote=True)}" /></figure>'
            )
    fragments = {
        "claims": claims, "description": description,
        "drawings": "".join(drawing_parts), "abstract": abstract,
    }
    paths: dict[str, Path] = {}
    for key, fragment in fragments.items():
        path = target / f"{key}.html"
        path.write_text(fragment, encoding="utf-8")
        paths[key] = path
    return paths


def build_cnipa_zip_placeholder(
    bundle: FiveBookBundle,
    request_docx: str | Path,
    output_zip: str | Path,
    *,
    abstract_figure_number: int | None = None,
    html_fragments: Mapping[str, str | Path] | None = None,
) -> Path:
    """Create a replaceable five-book ZIP adapter; the portal's official ZIP schema remains an external contract."""
    request_path = Path(request_docx)
    if not request_path.is_file() or request_path.suffix.lower() != ".docx":
        raise ValueError("request_docx must be an existing .docx file.")
    target = Path(output_zip)
    target.parent.mkdir(parents=True, exist_ok=True)
    documents = [
        (request_path, "请求书.docx"),
        (bundle.description, "说明书.docx"),
        (bundle.claims, "权利要求书.docx"),
        (bundle.abstract, "说明书摘要.docx"),
        (bundle.drawings, "说明书附图.docx"),
    ]
    for source, _ in documents:
        if not Path(source).is_file():
            raise FileNotFoundError(f"Missing five-book document: {source}")
    figure_assets = list(bundle.submission_drawings) or [
        path.with_suffix(ext) for path in bundle.figure_files for ext in (".jpg", ".tif")
        if path.with_suffix(ext).is_file()
    ]
    manifest = {
        "format": "cnipa-five-books-zip-placeholder",
        "version": 1,
        "official_schema_verified": False,
        "abstract_figure_number": abstract_figure_number,
        "documents": [name for _, name in documents],
        "drawing_assets": [Path(path).name for path in figure_assets],
        "note": "Replace this manifest/layout adapter when the official portal ZIP contract is supplied.",
    }
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for source, name in documents:
            archive.write(source, name)
        for asset in figure_assets:
            archive.write(asset, f"附图/{Path(asset).name}")
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        for key, fragment_path in (html_fragments or {}).items():
            archive.write(fragment_path, f"ckeditor/{key}.html")
    return target


def write_cnipa_export_package(
    draft: PatentDraft,
    bundle: FiveBookBundle,
    output_dir: str | Path,
    request_docx: str | Path,
    *,
    abstract_figure_number: int | None = None,
) -> CNIPAExportPackage:
    target = Path(output_dir)
    html_paths = export_ckeditor_html_fragments(draft, target / "ckeditor", list(bundle.figure_files))
    zip_path = build_cnipa_zip_placeholder(
        bundle, request_docx, target / "cnipa-five-books.zip",
        abstract_figure_number=abstract_figure_number, html_fragments=html_paths,
    )
    return CNIPAExportPackage(html_fragments=html_paths, zip_path=zip_path)
