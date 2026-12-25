from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile
import json

import pytest
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from PIL import Image, ImageDraw

from modules.drafting.cli import _drawings
from modules.drafting.docx_visual import apply_docx_visual_defaults, add_scaled_picture
from modules.drafting.prepare_patent_figure import prepare_patent_figure
from modules.drafting.validator import (
    validate_docx_visuals,
    validate_experimental_figure_coverage,
)


def _image(path: Path, size=(420, 900)) -> Path:
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((20, 20, size[0] - 20, size[1] - 20), outline=(100, 100, 100), width=3)
    draw.line((35, size[1] - 40, size[0] - 35, 45), fill=(20, 40, 200), width=5)
    image.save(path)
    return path


def test_blue_heading_style_is_rejected_by_xml_color_gate(tmp_path):
    path = tmp_path / "blue-heading.docx"
    document = Document()
    heading = document.styles["Heading 1"]
    heading.font.color.rgb = RGBColor(0x00, 0x55, 0xCC)
    document.add_paragraph("彩色标题", style="Heading 1")
    document.save(path)

    issues = validate_docx_visuals(path)
    assert any(issue.code in {"DOCX_NONBLACK_TEXT", "DOCX_THEME_TEXT_COLOR"} for issue in issues)


def test_fixed_exact_line_spacing_on_picture_paragraph_is_rejected(tmp_path):
    image_path = _image(tmp_path / "plot.png")
    path = tmp_path / "fixed-spacing.docx"
    document = Document()
    paragraph = document.add_paragraph()
    paragraph.add_run().add_picture(str(image_path), width=Cm(5))
    paragraph.paragraph_format.line_spacing = Pt(18)
    document.save(path)

    issues = validate_docx_visuals(path)
    assert any(issue.code == "IMAGE_FIXED_LINE_SPACING" for issue in issues)


def test_oversized_portrait_image_is_rejected_even_when_width_is_small(tmp_path):
    image_path = _image(tmp_path / "tall.png", size=(120, 1600))
    path = tmp_path / "tall-image.docx"
    document = Document()
    paragraph = document.add_paragraph()
    paragraph.add_run().add_picture(str(image_path), height=Cm(21.0))
    document.save(path)

    issues = validate_docx_visuals(path)
    assert any(issue.code == "IMAGE_EXTENT_LIMIT" for issue in issues)


def test_scaled_picture_uses_single_centered_paragraph_and_safe_extent(tmp_path):
    image_path = _image(tmp_path / "portrait.png", size=(180, 2200))
    path = tmp_path / "safe-image.docx"
    document = Document()
    paragraph = document.add_paragraph()
    add_scaled_picture(paragraph, image_path)
    document.save(path)
    apply_docx_visual_defaults(path)

    issues = validate_docx_visuals(path)
    assert not any(issue.code.startswith(("IMAGE_", "DOCX_")) for issue in issues)


def test_source_image_preparation_exports_300dpi_l_jpg_and_bilevel_tiff(tmp_path):
    source = _image(tmp_path / "source-plot.png", size=(1200, 1800))
    outputs = prepare_patent_figure(source, tmp_path / "prepared", "figure-2")
    assert outputs["crop_check"].is_file()

    with Image.open(outputs["jpg"]) as jpg:
        assert jpg.mode == "L"
        assert jpg.info["dpi"][0] >= 299
        assert jpg.info["dpi"][1] >= 299
    with Image.open(outputs["tif"]) as tif:
        assert tif.mode == "1"
        assert tif.info["dpi"][0] >= 299
        assert tif.info["dpi"][1] >= 299
    with Image.open(outputs["png"]) as png:
        assert png.mode == "L"


def test_source_image_is_supported_by_structured_drawing_schema(tmp_path):
    source = _image(tmp_path / "raw-data-figure.png")
    drawings = _drawings(
        [{
            "number": 1,
            "type": "source_image",
            "caption": "实施例1的XRD图",
            "source_image": "raw-data-figure.png",
        }],
        base_dir=tmp_path,
    )
    assert drawings[0].figure_type == "source_image"
    assert Path(drawings[0].source_image) == source.resolve()
    assert drawings[0].node_labels == ()


def test_experimental_characterization_requires_data_plot_and_paired_references():
    # Generic process stability wording alone is not a disclosed experiment.
    non_experimental = validate_experimental_figure_coverage(
        "一种材料制备方法，现有工艺稳定性不足。",
        {1: "flowchart"}, ["图1为制备流程图"], ["实施例1按图1进行制备"],
    )
    assert non_experimental == []

    context = "一种材料制备方法，采用XRD表征并测试循环稳定性。"
    missing = validate_experimental_figure_coverage(
        context, {1: "flowchart"}, ["图1为制备流程图"], ["实施例1按图1进行制备"]
    )
    assert any(issue.code == "EXPERIMENTAL_DATA_FIGURE_MISSING" for issue in missing)

    unpaired = validate_experimental_figure_coverage(
        context, {1: "source_image"}, ["图1为XRD图"], ["实施例1制备材料"]
    )
    assert any(issue.code == "EXPERIMENTAL_FIGURE_EMBODIMENT_MISSING" for issue in unpaired)

    complete = validate_experimental_figure_coverage(
        context, {1: "source_image"}, ["图1为XRD图"], ["实施例1的XRD结果如图1所示"]
    )
    assert complete == []



def test_compile_draft_accepts_source_image_in_figures_array(tmp_path):
    from modules.drafting.cli import compile_draft_json

    source_image = _image(tmp_path / "experimental-plot.png")
    payload = {
        "title": "一种数据处理方法",
        "claims": ["一种数据处理方法，其特征在于，包括读取输入数据并生成处理结果。"],
        "abstract": "本申请公开一种数据处理方法。",
        "figures": [{
            "number": 1,
            "type": "source_image",
            "caption": "实施例1的数据结构示意图",
            "source_image": source_image.name,
        }],
        "evidence_ledger": [],
        "specification": {
            "technical_field": ["本申请涉及数据处理技术领域。"],
            "background": ["现有数据处理方法存在步骤衔接不便的问题。"],
            "invention_content": {
                "problem": ["本申请要解决步骤衔接不便的问题。"],
                "solution": ["通过读取输入数据并生成处理结果实现。"],
                "beneficial_effects": ["提高数据处理的一致性。"],
            },
            "figure_descriptions": ["图1为实施例1的数据结构示意图。"],
            "embodiments": ["实施例1中，处理结构如图1所示。"],
        },
    }
    draft_path = tmp_path / "draft.json"
    import json
    draft_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    report = compile_draft_json(draft_path, tmp_path / "compiled")
    assert report["status"] == "COMPILED"
    assert (tmp_path / "compiled" / "五书" / "figures" / "figure_1.tif").is_file()



def test_title_blue_border_is_rejected_then_repaired(tmp_path):
    path = tmp_path / "title-blue-border.docx"
    document = Document()
    title_style = document.styles["Title"]
    ppr = title_style._element.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "12")
    bottom.set(qn("w:color"), "0000FF")
    borders.append(bottom)
    ppr.append(borders)
    document.add_paragraph("说明书摘要", style="Title")
    document.save(path)

    issues = validate_docx_visuals(path)
    assert any(issue.code == "DOCX_NONBLACK_BORDER_OR_SHADING" for issue in issues)

    apply_docx_visual_defaults(path)
    repaired = validate_docx_visuals(path)
    assert not any(issue.code == "DOCX_NONBLACK_BORDER_OR_SHADING" for issue in repaired)


def test_crop_review_and_chinese_labels_export_300dpi_assets(tmp_path):
    from modules.drafting.prepare_patent_figure import _find_chinese_font

    if _find_chinese_font() is None:
        pytest.skip("No installed Chinese font is available in this environment.")

    source = Image.new("RGB", (520, 420), "white")
    draw = ImageDraw.Draw(source)
    draw.text((110, 28), "X Axis", fill="black")
    draw.text((15, 135), "Y Axis", fill="black")
    draw.line((80, 95, 470, 95), fill="black", width=3)
    draw.line((80, 95, 80, 370), fill="black", width=3)
    source_path = tmp_path / "english-plot.png"
    source.save(source_path)

    labels_path = tmp_path / "labels.json"
    labels_path.write_text(json.dumps([
        {"box": [100, 20, 250, 65], "text": "横坐标", "rotate": 0,
         "font_size": 26, "align": "center"},
        {"box": [12, 125, 65, 320], "text": "纵坐标", "rotate": 90,
         "font_size": 26, "align": "center"},
    ], ensure_ascii=False), encoding="utf-8")

    outputs = prepare_patent_figure(
        source_path, tmp_path / "prepared", "figure-zh",
        crop="0,0,1,1", labels_json=labels_path,
    )
    assert outputs["crop_check"].name == "figure-zh_crop_check.png"
    assert outputs["crop_check"].is_file()
    with Image.open(outputs["crop_check"]) as preview:
        assert preview.size == (520, 420)
        assert any(r > 200 and g < 80 and b < 80 for r, g, b in preview.getdata())

    with Image.open(outputs["jpg"]) as jpg:
        assert jpg.mode == "L"
        assert jpg.info["dpi"][0] >= 299
        assert jpg.info["dpi"][1] >= 299
        assert jpg.getbbox() is not None
    with Image.open(outputs["tif"]) as tif:
        assert tif.mode == "1"
        assert tif.info["dpi"][0] >= 299
        assert tif.info["dpi"][1] >= 299


def test_crop_edge_truncation_warning_is_emitted(tmp_path):
    source = _image(tmp_path / "edge-plot.png", size=(420, 900))
    with pytest.warns(RuntimeWarning, match="CROP_EDGE_TRUNCATION"):
        outputs = prepare_patent_figure(
            source, tmp_path / "edge-prepared", "edge",
            crop="20,20,400,850",
        )
    assert outputs["crop_check"].is_file()
    assert outputs["jpg"].is_file()
    assert outputs["tif"].is_file()


def test_visual_defaults_strip_decorative_borders_and_shading(tmp_path):
    """Decorative Title/IntenseQuote borders and tinted shading are deleted, not blackened."""
    from docx import Document
    from lxml import etree
    from zipfile import ZipFile

    from modules.drafting.docx_visual import apply_docx_visual_defaults

    W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    path = tmp_path / "sample.docx"
    doc = Document()
    doc.add_paragraph("正文")
    doc.save(path)
    with ZipFile(path, "r") as archive:
        styles = etree.fromstring(archive.read("word/styles.xml"))
    title = styles.xpath(".//w:style[@w:styleId='Title']", namespaces={"w": W_NS})[0]
    ppr = title.find(f"{{{W_NS}}}pPr")
    pbdr = etree.SubElement(ppr, f"{{{W_NS}}}pBdr")
    etree.SubElement(pbdr, f"{{{W_NS}}}bottom", {
        f"{{{W_NS}}}val": "single", f"{{{W_NS}}}color": "4F81BD", f"{{{W_NS}}}sz": "8",
    })
    quote = styles.xpath(".//w:style[@w:styleId='IntenseQuote']", namespaces={"w": W_NS})
    if quote:
        qppr = quote[0].find(f"{{{W_NS}}}pPr")
        if qppr is not None:
            qpbdr = qppr.find(f"{{{W_NS}}}pBdr")
            if qpbdr is not None:
                qppr.remove(qpbdr)
        etree.SubElement(quote[0].find(f"{{{W_NS}}}pPr"), f"{{{W_NS}}}pBdr")
    for shd in styles.xpath(".//w:shd", namespaces={"w": W_NS}):
        shd.set(f"{{{W_NS}}}fill", "EEECE1")
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("word/styles.xml", etree.tostring(styles, xml_declaration=True, encoding="UTF-8"))

    apply_docx_visual_defaults(path)
    with ZipFile(path, "r") as archive:
        normalized = etree.fromstring(archive.read("word/styles.xml"))
    assert not normalized.xpath(".//w:pBdr", namespaces={"w": W_NS})
    assert not normalized.xpath(".//w:shd", namespaces={"w": W_NS})
