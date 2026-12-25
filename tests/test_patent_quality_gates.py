from __future__ import annotations

import json
import re
from pathlib import Path
from zipfile import ZipFile

import pytest
from docx import Document
from docx.oxml.ns import qn

from modules.drafting.audit_claims import audit as audit_claims
from modules.drafting.cli import compile_draft_json
from modules.drafting.source_reader import read_source
from modules.drafting.validator import (
    validate_five_books,
    validate_specification_chapters,
    validate_submission_text,
)


def _claim_findings(claim_text: str):
    return audit_claims(claim_text)


def test_multiple_dependent_claim_may_not_reference_multiple_dependent_claim():
    findings = _claim_findings(
        "1. 一种材料制备方法，其特征在于，包括混合步骤和处理步骤。\n"
        "2. 根据权利要求1所述的方法，其特征在于，所述处理步骤包括热处理。\n"
        "3. 根据权利要求1或2所述的方法，其特征在于，进一步包括冷却步骤。\n"
        "4. 根据权利要求2或3所述的方法，其特征在于，进一步包括筛分步骤。"
    )
    violation = [item for item in findings if item.code == "MULTIPLE_MULTIPLE_DEPENDENCY"]
    assert violation
    assert violation[0].claim == 4
    assert "第22条第2款" in violation[0].message


def test_method_claim_rejects_ratio_without_units():
    findings = _claim_findings(
        "1. 一种材料制备方法，其特征在于，包括按固液比1:1混合原料并进行处理的步骤。"
    )
    assert any(item.code == "UNITLESS_RATIO" and item.level == "ERROR" for item in findings)


def test_method_claim_rejects_vague_exclusion_without_temperature_threshold():
    findings = _claim_findings(
        "1. 一种材料制备方法，其特征在于，处理步骤不包括高温焙烧。"
    )
    assert any(item.code == "VAGUE_EXCLUSION" and item.level == "ERROR" for item in findings)


def test_method_claim_warns_on_precise_single_point_characterization():
    findings = _claim_findings(
        "1. 一种材料制备方法，其特征在于，包括处理步骤，所得材料的比表面积为123.456 m2/g。"
    )
    assert any(item.code == "METHOD_SINGLE_POINT_RESULT" and item.level == "WARNING" for item in findings)


@pytest.mark.parametrize(
    "text,code",
    [
        ("本申请公开一种方法。[TO CONFIRM]", "DRAFT_MARKER"),
        ("本申请公开一种方法。[待补充技术方案]", "DRAFT_MARKER"),
        ("本申请公开一种方法。\n内部审阅清单：请代理师检查", "INTERNAL_REVIEW_RESIDUE"),
        ("本申请公开一种方法，参见Manuscipt.docx。", "SOURCE_FILE_RESIDUE"),
        ("本申请使用2 gal溶剂。", "ILLEGAL_UNIT"),
        ("本申请使用1 inch宽的基底。", "ILLEGAL_UNIT"),
    ],
)
def test_formal_text_gates_fail_closed(text, code):
    issues = validate_submission_text(text)
    assert any(issue.code == code and issue.level == "ERROR" for issue in issues)


def test_allow_draft_markers_only_downgrades_markers_not_source_or_units():
    issues = validate_submission_text(
        "本申请公开一种方法。[TO CONFIRM] 使用2 gal溶剂，详见Manuscript.pdf。",
        allow_draft_markers=True,
    )
    by_code = {issue.code: issue.level for issue in issues}
    assert by_code["DRAFT_MARKER"] == "WARNING"
    assert by_code["ILLEGAL_UNIT"] == "ERROR"
    assert by_code["SOURCE_FILE_RESIDUE"] == "ERROR"


def test_specification_requires_all_five_chapters_in_order():
    assert validate_specification_chapters(
        ["技术领域", "背景技术", "发明内容", "附图说明", "具体实施方式"]
    ) == []
    issues = validate_specification_chapters(["技术领域", "背景技术", "发明内容", "具体实施方式"])
    assert any(issue.code == "SPEC_SECTION_MISSING" for issue in issues)
    issues = validate_specification_chapters(
        ["技术领域", "背景技术", "发明内容", "具体实施方式", "附图说明"]
    )
    assert any(issue.code == "SPEC_SECTION_ORDER" for issue in issues)


def test_docx_source_reader_extracts_tables_headers_footers_and_captions(tmp_path):
    path = tmp_path / "source.docx"
    doc = Document()
    doc.sections[0].header.paragraphs[0].text = "Header experimental conditions"
    doc.sections[0].footer.paragraphs[0].text = "Footer SI notes"
    doc.add_paragraph("Figure 2. XRD pattern caption")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "固液比"
    table.cell(0, 1).text = "1 g/mL"
    table.cell(1, 0).text = "BET area"
    table.cell(1, 1).text = "123.456 m2/g"
    nested = table.cell(1, 1).add_table(rows=1, cols=1)
    nested.cell(0, 0).text = "Experimental Section nested table"
    doc.save(path)

    text = read_source(path).text
    for expected in (
        "Header experimental conditions", "Footer SI notes",
        "Figure 2. XRD pattern caption", "固液比", "1 g/mL",
        "BET area", "123.456 m2/g", "Experimental Section nested table",
    ):
        assert expected in text


def _compliant_draft(path: Path) -> Path:
    payload = {
        "title": "一种合规材料制备方法",
        "claims": [
            "一种材料制备方法，其特征在于，包括混合前驱体和热处理步骤。",
            "根据权利要求1所述的方法，其特征在于，所述热处理在惰性气氛下进行。"
        ],
        "description_paragraphs": [
            "本申请涉及材料制备技术领域。",
            "现有技术存在工艺稳定性不足的问题。",
            "本申请提出混合前驱体并进行热处理的技术方案。"
        ],
        "specification": {
            "technical_field": ["本申请涉及材料制备技术领域。"],
            "background": ["现有技术存在工艺稳定性不足的问题。"],
            "invention_content": {
                "problem": ["本申请要解决工艺稳定性不足的问题。"],
                "solution": ["通过混合前驱体并进行热处理实现，相关能量关系如下：{{EQ:eq1}}"],
                "beneficial_effects": ["有助于提高批次一致性。"]
            },
            "figure_descriptions": ["图1为材料制备流程示意图。"],
            "embodiments": ["实施例1：将原料混合后进行热处理。"]
        },
        "abstract": "本申请公开一种材料制备方法，包括混合前驱体和热处理步骤。",
        "formulas": [{"id": "eq1", "latex": "E = h\\nu"}],
        "drawings": [{
            "number": 1, "caption": "制备流程示意图",
            "nodes": [{"id": "N1", "label": "混合"}, {"id": "N2", "label": "热处理"}],
            "edges": [{"from": "N1", "to": "N2"}]
        }],
        "evidence_ledger": [{"id": "E001", "source_file": "paper.pdf", "source_locator": "Methods, p. 2"}]
    }
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def test_compliant_draft_json_compiles_and_claim_book_starts_with_claim_one(tmp_path):
    source = _compliant_draft(tmp_path / "draft.json")
    report = compile_draft_json(source, tmp_path / "out")
    assert report["status"] == "COMPILED"

    claims_path = tmp_path / "out" / "五书" / "权利要求书.docx"
    claims = Document(claims_path)
    assert claims.paragraphs[0].text.startswith("1.")
    assert "一种合规材料制备方法" not in "\n".join(p.text for p in claims.paragraphs[:1])

    claims_html = (tmp_path / "out" / "ckeditor" / "claims.html").read_text(encoding="utf-8")
    assert claims_html.startswith("<p>1.")
    assert "一种合规材料制备方法" not in claims_html

    desc = Document(tmp_path / "out" / "五书" / "说明书.docx")
    headings = [p.text for p in desc.paragraphs if p.text in {"技术领域", "背景技术", "发明内容", "附图说明", "具体实施方式"}]
    assert headings == ["技术领域", "背景技术", "发明内容", "附图说明", "具体实施方式"]

    # The marker is emitted in the middle of its source paragraph as native OMML.
    with ZipFile(tmp_path / "out" / "五书" / "说明书.docx") as archive:
        from lxml import etree
        root = etree.fromstring(archive.read("word/document.xml"))
        ns = {
            "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
            "m": "http://schemas.openxmlformats.org/officeDocument/2006/math",
        }
        inline = root.xpath(".//w:p[.//w:t[contains(., '能量关系')]]//m:oMath", namespaces=ns)
        assert inline, "OMML must be embedded in the paragraph containing its placeholder"


def test_rendered_specification_rejects_missing_or_reordered_five_chapters(tmp_path):
    issues = validate_specification_chapters(["技术领域", "背景技术", "发明内容", "具体实施方式"])
    assert not any(item.code == "SPEC_SECTION_ORDER" for item in issues)
    assert any(item.code == "SPEC_SECTION_MISSING" for item in issues)



def test_five_book_validator_rejects_claims_title_before_claim_one(tmp_path):
    def save_doc(name: str, paragraphs: list[str]) -> Path:
        path = tmp_path / name
        doc = Document()
        for paragraph in paragraphs:
            doc.add_paragraph(paragraph)
        doc.save(path)
        return path

    claims = save_doc("claims.docx", ["发明名称：一种材料制备方法", "1. 一种材料制备方法，其特征在于，包括混合步骤。"])
    description = save_doc("description.docx", [
        "说明书", "技术领域", "[0001] 材料制备技术领域。",
        "背景技术", "[0002] 现有技术存在问题。",
        "发明内容", "[0003] 提供混合处理方案。",
        "附图说明", "[0004] 图1为流程示意图。",
        "具体实施方式", "[0005] 实施例1。",
    ])
    abstract = save_doc("abstract.docx", ["说明书摘要", "一种材料制备方法。"])
    drawings = save_doc("drawings.docx", ["说明书附图"])
    abstract_drawing = save_doc("abstract-drawing.docx", ["摘要附图"])

    report = validate_five_books(
        files={
            "claims": claims,
            "description": description,
            "abstract": abstract,
            "drawings": drawings,
            "abstract_drawing": abstract_drawing,
        },
        abstract_text="一种材料制备方法。",
        description_docx=description,
        figure_references=[],
        figure_labels=[],
        figure_paths=[],
    )
    assert not report.valid
    assert any(issue.code == "CLAIMS_LEADING_TITLE" for issue in report.issues)


def test_pdf_reader_preserves_methods_and_caption_text(tmp_path):
    fitz = pytest.importorskip("fitz")
    path = tmp_path / "paper.pdf"
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), "Methods: slurry ratio 1 g/mL")
    page.insert_text((72, 100), "Experimental Section: heat treatment at 600 C")
    page.insert_text((72, 128), "Figure S1. XRD pattern and peak assignment")
    document.save(path)
    document.close()

    text = read_source(path).text
    assert "Methods: slurry ratio 1 g/mL" in text
    assert "Experimental Section: heat treatment at 600 C" in text
    assert "Figure S1. XRD pattern and peak assignment" in text


@pytest.mark.parametrize(
    "text",
    [
        "See Fig. S for the supplementary pattern.",
        "See Figure S for the supplementary pattern.",
        "See Table S for the supplementary data.",
        "See P012 for the source paragraph.",
        "See §2 for the discussion.",
        "The original data are in SI.docx.",
        "The manuscript was submitted.",
    ],
)
def test_source_residue_patterns_are_rejected(text):
    issues = validate_submission_text(text)
    assert any(item.code == "SOURCE_FILE_RESIDUE" for item in issues)


def test_structured_specification_does_not_require_legacy_description_paragraphs(tmp_path):
    source = _compliant_draft(tmp_path / "structured-only.json")
    payload = json.loads(source.read_text(encoding="utf-8"))
    payload.pop("description_paragraphs")
    source.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    report = compile_draft_json(source, tmp_path / "structured-out")
    assert report["status"] == "COMPILED"


def test_build_draft_fails_closed_without_claimable_source_features():
    from modules.drafting.models import InventionPlan
    from modules.drafting.writer import build_draft

    plan = InventionPlan(
        title="无可保护特征的主题",
        source_documents=[],
        scientific_mechanisms=[],
        technical_features=[],
        protection_candidates=[],
    )
    with pytest.raises(ValueError, match="未识别到来源直接披露"):
        build_draft(plan)


def test_specification_chapters_reject_duplicate_required_headings():
    issues = validate_specification_chapters(
        ["技术领域", "背景技术", "发明内容", "附图说明", "具体实施方式", "背景技术"]
    )
    assert any(item.code == "SPEC_SECTION_ORDER" for item in issues)


def test_compile_marker_is_error_by_default_and_warning_only_with_explicit_flag(tmp_path):
    source = _compliant_draft(tmp_path / "marked.json")
    payload = json.loads(source.read_text(encoding="utf-8"))
    payload["specification"]["technical_field"] = ["本申请涉及材料制备技术领域。[TO CONFIRM]"]
    source.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ValueError, match="DRAFT_MARKER"):
        compile_draft_json(source, tmp_path / "formal")

    report = compile_draft_json(source, tmp_path / "review", allow_draft_markers=True)
    validation = json.loads(Path(report["five_books"]["validation_report"]).read_text(encoding="utf-8"))
    marker_issues = [item for item in validation["issues"] if item["code"] == "DRAFT_MARKER"]
    assert marker_issues and all(item["level"] == "WARNING" for item in marker_issues)
    assert validation["valid"] is True


def test_draft_flag_never_downgrades_source_residue_or_illegal_units():
    issues = validate_submission_text(
        "本申请公开一种方法。[TO CONFIRM] 参见Manuscript.pdf，使用2 gal溶剂。",
        allow_draft_markers=True,
    )
    levels = {item.code: item.level for item in issues}
    assert levels["DRAFT_MARKER"] == "WARNING"
    assert levels["SOURCE_FILE_RESIDUE"] == "ERROR"
    assert levels["ILLEGAL_UNIT"] == "ERROR"


def test_exclusion_with_explicit_temperature_is_not_reported_as_vague():
    findings = audit_claims(
        "1. 一种材料制备方法，其特征在于，处理步骤不包括温度高于600℃的高温焙烧。"
    )
    assert not any(item.code == "VAGUE_EXCLUSION" for item in findings)


def test_legacy_docx_renderer_is_title_free_and_embeds_inline_omml():
    from docx import Document
    from modules.drafting import render_patent_docx

    document = Document()
    render_patent_docx.add_claims(
        document,
        [{"number": 1, "text": "一种材料制备方法，其特征在于，包括混合步骤。"}],
    )
    assert document.paragraphs[0].text.startswith("1.")
    assert "权利要求书" not in document.paragraphs[0].text

    data = {
        "title": "一种材料制备方法",
        "specification": {
            "technical_field": ["本申请涉及材料制备技术领域。"],
            "background": ["现有技术存在工艺稳定性不足的问题。"],
            "invention_content": {
                "problem": ["本申请要解决工艺稳定性不足的问题。"],
                "solution": ["通过混合步骤实现，能量关系如下：{{EQ:eq1}}"],
                "beneficial_effects": ["有助于提高工艺一致性。"],
            },
            "figure_descriptions": ["图1为制备流程示意图。"],
            "embodiments": ["实施例1：将原料混合。"],
            "equations": [{"id": "eq1", "latex": "E = mc^2"}],
        },
        "figures": [],
    }
    render_patent_docx.add_specification(document, data)
    headings = [
        paragraph.text for paragraph in document.paragraphs
        if paragraph.text in {"技术领域", "背景技术", "发明内容", "附图说明", "具体实施方式"}
    ]
    assert headings == ["技术领域", "背景技术", "发明内容", "附图说明", "具体实施方式"]

    equation_paragraph = next(p for p in document.paragraphs if "能量关系" in p.text)
    math_ns = "http://schemas.openxmlformats.org/officeDocument/2006/math"
    assert any(element.tag == f"{{{math_ns}}}oMath" for element in equation_paragraph._p.iter())


def test_legacy_docx_renderer_rejects_missing_specification_chapter():
    from modules.drafting.render_patent_docx import validate

    data = {
        "title": "一种材料制备方法",
        "claims": [{"number": 1, "text": "一种方法，其特征在于，包括混合步骤。"}],
        "specification": {
            "technical_field": ["材料制备领域"],
            "invention_content": {},
            "figure_descriptions": ["图1"],
            "embodiments": ["实施例1"],
        },
        "abstract": "一种方法。",
    }
    with pytest.raises(ValueError, match="background"):
        validate(data)


def test_legacy_docx_renderer_rejects_empty_claims():
    from modules.drafting.render_patent_docx import validate

    with pytest.raises(ValueError, match="at least one claim"):
        validate({
            "title": "一种材料制备方法",
            "claims": [],
            "specification": {
                "technical_field": [],
                "background": [],
                "invention_content": {},
                "figure_descriptions": [],
                "embodiments": [],
            },
            "abstract": "一种材料制备方法。",
        })


def test_generic_technical_field_background_placeholder_is_blocked():
    issues = validate_submission_text(
        "本申请涉及的技术领域和背景技术以原始披露及检索结果为准。"
    )
    assert any(item.code == "INTERNAL_REVIEW_RESIDUE" for item in issues)


def test_formal_text_scan_includes_native_omml_text_nodes(tmp_path):
    from docx import Document
    from modules.drafting.validator import _paragraph_records, _read_document_xml

    path = tmp_path / "omml-unit.docx"
    document = Document()
    paragraph = document.add_paragraph("[0001] 反应体系体积为 ")
    from docx.oxml import OxmlElement
    math = OxmlElement("m:oMath")
    run = OxmlElement("m:r")
    node = OxmlElement("m:t")
    node.text = "2 gal"
    run.append(node)
    math.append(run)
    paragraph._p.append(math)
    document.save(path)

    records = _paragraph_records(_read_document_xml(path))
    assert "2 gal" in records[0][0]
    assert any(item.code == "ILLEGAL_UNIT" for item in validate_submission_text(records[0][0]))


def test_legacy_docx_renderer_enforces_formal_source_residue_and_draft_markers():
    from modules.drafting.render_patent_docx import validate

    data = {
        "title": "一种材料制备方法",
        "claims": [{"number": 1, "text": "一种材料制备方法，其特征在于，包括混合步骤。"}],
        "specification": {
            "technical_field": ["本申请涉及材料制备技术领域。"],
            "background": ["现有技术存在工艺稳定性不足的问题。"],
            "invention_content": {
                "problem": ["本申请要解决工艺稳定性不足的问题。"],
                "solution": ["将原料混合并处理。"],
                "beneficial_effects": ["提高批次稳定性。"],
            },
            "figure_descriptions": ["图1为流程示意图。"],
            "embodiments": ["实施例1：将原料混合。"],
        },
        "abstract": "一种材料制备方法。",
    }
    marked = json.loads(json.dumps(data, ensure_ascii=False))
    marked["specification"]["background"] = ["参见Manuscript.pdf。[TO CONFIRM]"]

    with pytest.raises(ValueError, match="SOURCE_FILE_RESIDUE"):
        render_data = marked
        from modules.drafting.render_patent_docx import validate as render_validate
        render_validate(render_data)

    with pytest.raises(ValueError, match="DRAFT_MARKER"):
        from modules.drafting.render_patent_docx import validate as render_validate
        render_validate(marked)
