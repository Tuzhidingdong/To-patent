"""Generate the five patent books as separate DOCX deliverables."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .models import DrawingSpec, FiveBookBundle, InventionPlan, PatentDraft
from .validator import validate_five_books


def _add_omml_formula(paragraph, formula: str) -> None:
    from docx.oxml import OxmlElement

    math = OxmlElement("m:oMath")
    run = OxmlElement("m:r")
    text = OxmlElement("m:t")
    text.text = formula
    run.append(text)
    math.append(run)
    paragraph._p.append(math)


def _make_line_art(path: Path, spec: DrawingSpec) -> Path:
    try:
        from PIL import Image, ImageDraw
    except ImportError as exc:
        raise RuntimeError("Pillow is required to create patent line drawings.") from exc

    width, height = 1800, 1200
    image = Image.new("1", (width, height), 1)
    draw = ImageDraw.Draw(image)
    margin = 150
    labels = list(spec.node_labels) or ["Input", "Processing", "Output"]
    count = min(max(len(labels), 1), 5)
    box_width = min(270, (width - 2 * margin) // count - 30)
    gap = (width - 2 * margin - count * box_width) // max(count - 1, 1)
    y0, y1 = 440, 700
    for index, _label in enumerate(labels[:count]):
        x0 = margin + index * (box_width + gap)
        x1 = x0 + box_width
        draw.rectangle((x0, y0, x1, y1), outline=0, width=5)
        draw.line((x0 + 24, y0 + 38, x1 - 24, y0 + 38), fill=0, width=3)
        if index < count - 1:
            arrow_start = (x1 + 8, (y0 + y1) // 2)
            arrow_end = (x1 + gap - 8, (y0 + y1) // 2)
            draw.line((arrow_start, arrow_end), fill=0, width=5)
            draw.line((arrow_end, (arrow_end[0] - 22, arrow_end[1] - 18)), fill=0, width=5)
            draw.line((arrow_end, (arrow_end[0] - 22, arrow_end[1] + 18)), fill=0, width=5)
    draw.rectangle((80, 80, width - 80, height - 80), outline=0, width=3)
    image.save(path, format="PNG", dpi=(300, 300), optimize=True)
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
        claims = [
            "【待补充】请补充至少一项可实施的材料组成、工艺步骤、方法步骤或装置结构后再形成权利要求。"
        ]
        feature_lines = []

    description = [
        f"本申请涉及{plan.title}相关技术领域。",
        "现有技术存在的具体技术问题应结合检索到的现有专利和原始实验材料进一步确认。",
        "本申请拟保护的技术方案围绕以下已披露技术特征展开："
    ]
    description.extend(feature_lines or ["【待补充】当前输入未识别到可保护的技术特征。"])
    if plan.scientific_mechanisms:
        description.append(
            "所披露的科学机理用于解释技术方案可能产生的有益效果，不单独作为缺少实施步骤的权利要求主题："
            + "；".join(plan.scientific_mechanisms[:3])
        )
    description.append(
        "有益效果应以原始数据、对照实验或可重复验证结果为依据；未提供的数据不得在本说明书中推定。"
    )

    abstract_source = "；".join(feature_lines[:3]) or "【待补充】请补充能够解决技术问题的具体技术方案。"
    abstract = f"本申请涉及{plan.title}相关技术，提供一种技术方案。该方案包括：{abstract_source}。"
    if len(re.sub(r"\s+", "", abstract)) > 300:
        short_source = feature_lines[0][:120] if feature_lines else "【待补充技术方案】"
        abstract = f"本申请涉及{plan.title}相关技术，提供一种技术方案，包括：{short_source}。"
    return PatentDraft(
        title=plan.title,
        claims=claims,
        description_paragraphs=description,
        abstract=abstract,
        formulas=list(plan.formulae),
        drawings=[DrawingSpec(1, "技术方案流程示意图", ("Input", "Process", "Output"))],
        limitations=list(plan.limitations),
    )


def write_five_books(
    draft: PatentDraft,
    output_dir: str | Path,
    validate: bool = True,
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
    figure_files: list[Path] = []
    for spec in specs:
        figure_path = figure_dir / f"figure_{spec.number}.png"
        figure_files.append(_make_line_art(figure_path, spec))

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
    for text in numbered_content:
        desc_doc.add_paragraph(f"[{next_number:04d}] {text}")
        next_number += 1
    for formula in draft.formulas:
        paragraph = desc_doc.add_paragraph(f"[{next_number:04d}] ")
        _add_omml_formula(paragraph, formula)
        next_number += 1
    for spec in specs:
        desc_doc.add_paragraph(
            f"[{next_number:04d}] 如图{spec.number}所示，{spec.caption}。"
        )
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
    for spec, figure_path in zip(specs, figure_files):
        drawings_doc.add_paragraph(f"图{spec.number}：{spec.caption}")
        drawings_doc.add_picture(str(figure_path), width=Inches(5.8))
    drawings_doc.save(drawings_path)

    abstract_drawing_path = target / "摘要附图.docx"
    abstract_drawing_doc = Document()
    abstract_drawing_doc.add_heading("摘要附图", 0)
    abstract_drawing_doc.add_picture(str(figure_files[0]), width=Inches(5.8))
    abstract_drawing_doc.add_paragraph(f"图{specs[0].number}：{specs[0].caption}")
    abstract_drawing_doc.save(abstract_drawing_path)

    bundle = FiveBookBundle(
        claims=claims_path,
        description=description_path,
        abstract=abstract_path,
        drawings=drawings_path,
        abstract_drawing=abstract_drawing_path,
        figure_files=tuple(figure_files),
    )

    if validate:
        files_map = {
            "claims": claims_path,
            "description": description_path,
            "abstract": abstract_path,
            "drawings": drawings_path,
            "abstract_drawing": abstract_drawing_path,
        }
        report = validate_five_books(
            files=files_map,
            abstract_text=draft.abstract,
            description_docx=description_path,
            figure_references=[f"图{spec.number}" for spec in specs],
            figure_labels=[f"图{spec.number}" for spec in specs],
            figure_paths=figure_files,
            expected_formula_count=len(draft.formulas),
        )
        report_path = target / "validation-report.json"
        report_path.write_text(json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        if not report.valid:
            report.raise_for_errors()
        bundle = FiveBookBundle(
            claims=bundle.claims,
            description=bundle.description,
            abstract=bundle.abstract,
            drawings=bundle.drawings,
            abstract_drawing=bundle.abstract_drawing,
            figure_files=bundle.figure_files,
            validation_report=report_path,
        )
    return bundle
