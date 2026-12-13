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
    """Create a conservative first draft from disclosed technical features only."""
    candidates = plan.protection_candidates
    if candidates:
        feature_lines = [item.text.rstrip("。.") for item in candidates[:8]]
        first = candidates[0]
        independent = (
            f"一种{plan.title}相关的{first.category}技术方案，其特征在于，"
            f"包括以下技术特征：{feature_lines[0]}。"
        )
        claims = [independent]
        for feature in candidates[1:8]:
            claims.append(f"根据权利要求1所述的技术方案，其特征在于：{feature.text}")
    else:
        claims = ["【待补充】请补充至少一项可实施的材料组成、工艺步骤、方法步骤或装置结构后再形成权利要求。"]
        feature_lines = []
    description = [
        f"本申请涉及{plan.title}相关技术领域。",
        "现有技术存在的具体技术问题应结合检索到的现有专利和原始实验材料进一步确认。",
        "本申请拟保护的技术方案围绕以下已披露技术特征展开：",
    ]
    description.extend(feature_lines or ["【待补充】当前输入未识别到可保护的技术特征。"])
    if plan.scientific_mechanisms:
        description.append(
            "所披露的科学机理用于解释技术方案可能产生的有益效果，不单独作为缺少实施步骤的权利要求主题："
            + "；".join(plan.scientific_mechanisms[:3])
        )
    description.append("有益效果应以原始数据、对照实验或可重复验证结果为依据；未提供的数据不得在本说明书中推定。")
    abstract_source = "；".join(feature_lines[:3]) or "【待补充】请补充能够解决技术问题的具体技术方案。"
    abstract = f"本申请涉及{plan.title}相关技术，提供一种技术方案。该方案包括：{abstract_source}。"
    if len(re.sub(r"\s+", "", abstract)) > 300:
        short_source = feature_lines[0][:120] if feature_lines else "【待补充技术方案】"
        abstract = f"本申请涉及{plan.title}相关技术，提供一种技术方案，包括：{short_source}。"
    return PatentDraft(
        title=plan.title, claims=claims, description_paragraphs=description, abstract=abstract,
        formulas=list(plan.formulae),
        drawings=[DrawingSpec(1, "技术方案流程示意图", ("Input", "Process", "Output"))],
        limitations=list(plan.limitations),
    )


def write_five_books(draft: PatentDraft, output_dir: str | Path, validate: bool = True) -> FiveBookBundle:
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
        source_png = figure_dir / f"figure_{spec.number}-source.png"
        _make_line_art(source_png, spec)
        assets = export_drawing_assets(source_png, figure_dir, f"figure_{spec.number}")
        preview_files.append(assets["png"])
        submission_files.extend([assets["jpg"], assets["tif"]])
        source_png.unlink(missing_ok=True)

    claims_path = target / "权利要求书.docx"
    claims_doc = Document()
    claims_doc.add_heading("权利要求书", 0)
    claims_doc.add_paragraph(draft.title)
    for number, claim in enumerate(draft.claims, start=1):
        claims_doc.add_paragraph(f"{number}. {claim}")
    claims_doc.save(claims_path)

    description_path = target / "说明书.docx"
    desc_doc = Document()
    desc_doc.add_heading("说明书", 0)
    desc_doc.add_heading("技术领域", level=1)
    numbered_content = [
        "本申请涉及的技术领域和背景技术以原始披露及检索结果为准。",
        *list(draft.description_paragraphs),
    ]
    desc_doc.add_heading("具体技术方案", level=1)
    next_number = 1
    for paragraph_text in numbered_content:
        clean_text = re.sub(r"^\s*\[\d{4,}\]\s*", "", str(paragraph_text)).strip()
        if not clean_text:
            continue
        desc_doc.add_paragraph(f"[{next_number:04d}] {clean_text}")
        next_number += 1
    for formula in draft.formulas:
        paragraph = desc_doc.add_paragraph(f"[{next_number:04d}] ")
        _add_omml_formula(paragraph, formula)
        next_number += 1
    for spec in specs:
        desc_doc.add_paragraph(f"[{next_number:04d}] 如图{spec.number}所示，{spec.caption}。")
        next_number += 1
    desc_doc.save(description_path)

    abstract_path = target / "说明书摘要.docx"
    abstract_doc = Document()
    abstract_doc.add_heading("说明书摘要", 0)
    abstract_doc.add_paragraph(draft.abstract)
    abstract_doc.save(abstract_path)

    drawings_path = target / "说明书附图.docx"
    drawings_doc = Document()
    drawings_doc.add_heading("说明书附图", 0)
    for spec, figure_path in zip(specs, preview_files):
        drawings_doc.add_paragraph(f"图{spec.number}：{spec.caption}")
        drawings_doc.add_picture(str(figure_path), width=Inches(5.8))
    drawings_doc.save(drawings_path)

    # Kept as a review-only compatibility artifact. CNIPA submission no longer requires this DOCX.
    abstract_drawing_path = target / "摘要附图-预览.docx"
    abstract_drawing_doc = Document()
    abstract_drawing_doc.add_heading("摘要附图（预览）", 0)
    abstract_drawing_doc.add_picture(str(preview_files[0]), width=Inches(5.8))
    abstract_drawing_doc.add_paragraph(f"图{specs[0].number}：{specs[0].caption}")
    abstract_drawing_doc.save(abstract_drawing_path)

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
    claims = "<ol>" + "".join(f"<li>{html.escape(text)}</li>" for text in draft.claims) + "</ol>"
    description_items = [
        "本申请涉及的技术领域和背景技术以原始披露及检索结果为准。",
        *list(draft.description_paragraphs),
    ]
    description_parts: list[str] = []
    number = 1
    for item in description_items:
        clean_item = re.sub(r"^\s*\[\d{4,}\]\s*", "", str(item)).strip()
        if clean_item:
            description_parts.append(f"<p>[{number:04d}] {html.escape(clean_item)}</p>")
            number += 1
    for formula in draft.formulas:
        description_parts.append(f"<p>[{number:04d}] {html.escape(formula)}</p>")
        number += 1
    for spec in draft.drawings:
        description_parts.append(
            f"<p>[{number:04d}] 如图{spec.number}所示，{html.escape(spec.caption)}。</p>"
        )
        number += 1
    description = "".join(description_parts)
    abstract = f"<p>{html.escape(draft.abstract)}</p>"
    drawing_parts: list[str] = []
    for index, spec in enumerate(draft.drawings):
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
