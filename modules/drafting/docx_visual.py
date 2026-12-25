"""Shared patent DOCX visual defaults and safe image placement."""
from __future__ import annotations

import os
import tempfile
import zipfile
from pathlib import Path

from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.shared import Cm, Pt, RGBColor
from lxml import etree

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
FONT_NAME = "宋体"
_SAFE_BORDER_VALUES = {"000000", "ffffff", "auto", "none"}
_BORDER_SHADING_XPATH = (
    ".//w:pBdr/* | .//w:tblBorders/* | .//w:tcBorders/* | .//w:bdr | .//w:shd"
)
BLACK = RGBColor(0, 0, 0)


def set_run_black(run, font_name: str = FONT_NAME) -> None:
    run.font.name = font_name
    run.font.color.rgb = BLACK
    rpr = run._element.get_or_add_rPr()
    fonts = rpr.rFonts
    if fonts is None:
        fonts = etree.SubElement(rpr, f"{{{W_NS}}}rFonts")
    for key in ("ascii", "hAnsi", "eastAsia", "cs"):
        fonts.set(f"{{{W_NS}}}{key}", font_name)
    for key in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
        fonts.attrib.pop(f"{{{W_NS}}}{key}", None)


def _table_paragraphs(table):
    for row in table.rows:
        for cell in row.cells:
            yield from cell.paragraphs
            for nested in cell.tables:
                yield from _table_paragraphs(nested)


def set_document_runs_black(document) -> None:
    """Apply explicit RGBColor black and Song font to all generated document runs."""
    paragraphs = list(document.paragraphs)
    for table in document.tables:
        paragraphs.extend(_table_paragraphs(table))
    for section in document.sections:
        for story in (section.header, section.footer):
            paragraphs.extend(story.paragraphs)
            for table in story.tables:
                paragraphs.extend(_table_paragraphs(table))
    for paragraph in paragraphs:
        for run in paragraph.runs:
            set_run_black(run)


def format_picture_paragraph(paragraph) -> None:
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fmt = paragraph.paragraph_format
    fmt.line_spacing_rule = WD_LINE_SPACING.SINGLE
    fmt.space_before = Pt(0)
    fmt.space_after = Pt(3)
    fmt.first_line_indent = Cm(0)
    fmt.left_indent = Cm(0)
    fmt.right_indent = Cm(0)


def add_scaled_picture(paragraph, image_path: str | Path, *,
                       max_width_cm: float = 15.0, max_height_cm: float = 20.5):
    from PIL import Image

    path = Path(image_path)
    if not path.is_file():
        raise FileNotFoundError(f"Patent drawing image does not exist: {path}")
    with Image.open(path) as image:
        width_px, height_px = image.size
    if width_px <= 0 or height_px <= 0:
        raise ValueError(f"Patent drawing has invalid dimensions: {path}")
    max_width_px = max_width_cm * 300.0 / 2.54
    max_height_px = max_height_cm * 300.0 / 2.54
    scale = min(max_width_px / width_px, max_height_px / height_px)
    width_cm = width_px * scale * 2.54 / 300.0
    height_cm = height_px * scale * 2.54 / 300.0
    format_picture_paragraph(paragraph)
    run = paragraph.add_run()
    set_run_black(run)
    return run.add_picture(str(path), width=Cm(width_cm), height=Cm(height_cm))


def _ensure_child(parent, tag: str):
    child = parent.find(tag)
    if child is None:
        child = etree.SubElement(parent, tag)
    return child


_RPR_ORDER = (
    "rStyle", "rFonts", "b", "bCs", "i", "iCs", "caps", "smallCaps",
    "strike", "dstrike", "outline", "shadow", "emboss", "imprint", "noProof",
    "snapToGrid", "vanish", "webHidden", "color", "spacing", "w", "kern",
    "position", "sz", "szCs", "highlight", "u", "effect", "bdr", "shd",
    "fitText", "vertAlign", "rtl", "cs", "em", "lang", "eastAsianLayout",
    "specVanish", "oMath", "rPrChange",
)


def _insert_rpr_child(rpr, child) -> None:
    child_order = _RPR_ORDER.index(etree.QName(child).localname)
    for sibling in rpr:
        try:
            sibling_order = _RPR_ORDER.index(etree.QName(sibling).localname)
        except ValueError:
            continue
        if sibling_order > child_order:
            sibling.addprevious(child)
            return
    rpr.append(child)


def _normalize_rpr(rpr) -> None:
    color_tag = f"{{{W_NS}}}color"
    color = rpr.find(color_tag)
    if color is None:
        color = etree.Element(color_tag)
        _insert_rpr_child(rpr, color)
    color.set(f"{{{W_NS}}}val", "000000")
    for attr in ("themeColor", "themeTint", "themeShade"):
        color.attrib.pop(f"{{{W_NS}}}{attr}", None)
    fonts_tag = f"{{{W_NS}}}rFonts"
    fonts = rpr.find(fonts_tag)
    if fonts is None:
        fonts = etree.Element(fonts_tag)
        _insert_rpr_child(rpr, fonts)
    for key in ("ascii", "hAnsi", "eastAsia", "cs"):
        fonts.set(f"{{{W_NS}}}{key}", FONT_NAME)
    for key in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
        fonts.attrib.pop(f"{{{W_NS}}}{key}", None)


def _normalize_border_and_shading(root) -> None:
    """Delete decorative borders and clear non-white shading instead of blackening them."""
    for p_border in list(root.xpath(".//w:pBdr", namespaces={"w": W_NS})):
        for edge in list(p_border):
            val = str(edge.get(f"{{{W_NS}}}val", "")).lower()
            if val not in {"none", "nil"}:
                p_border.remove(edge)
        if len(p_border) == 0:
            parent = p_border.getparent()
            if parent is not None:
                parent.remove(p_border)
    for element in root.xpath(_BORDER_SHADING_XPATH, namespaces={"w": W_NS}):
        tag = etree.QName(element).localname
        if tag == "shd":
            fill = str(element.get(f"{{{W_NS}}}fill", "")).lower()
            if fill and fill not in {"auto", "ffffff", "clear", "none"}:
                parent = element.getparent()
                if parent is not None:
                    parent.remove(element)
                continue
        elif tag not in {"shd"}:
            val = str(element.get(f"{{{W_NS}}}val", "")).lower()
            color = str(element.get(f"{{{W_NS}}}color", "")).lower()
            if color and color not in _SAFE_BORDER_VALUES and val not in {"none", "nil"}:
                parent = element.getparent()
                if parent is not None:
                    parent.remove(element)
                continue
        for attribute in ("themeColor", "themeFill"):
            element.attrib.pop(f"{{{W_NS}}}{attribute}", None)


def _normalize_xml_part(name: str, payload: bytes) -> bytes:
    root = etree.fromstring(payload)
    if name == "word/styles.xml":
        for style in root.xpath(".//w:style", namespaces={"w": W_NS}):
            style_id = str(style.get(f"{{{W_NS}}}styleId", "")).lower()
            if style_id == "title" or style_id.startswith("heading"):
                ppr = style.find(f"{{{W_NS}}}pPr")
                if ppr is not None:
                    paragraph_border = ppr.find(f"{{{W_NS}}}pBdr")
                    if paragraph_border is not None:
                        ppr.remove(paragraph_border)
            rpr = style.find(f"{{{W_NS}}}rPr")
            if rpr is not None:
                _normalize_rpr(rpr)
        for rpr in root.xpath(".//w:rPr", namespaces={"w": W_NS}):
            _normalize_rpr(rpr)
    if name.startswith(("word/document", "word/header", "word/footer",
                        "word/footnotes", "word/endnotes")):
        for run in root.xpath(".//w:r", namespaces={"w": W_NS}):
            rpr = run.find(f"{{{W_NS}}}rPr")
            if rpr is None:
                rpr = etree.Element(f"{{{W_NS}}}rPr")
                run.insert(0, rpr)
            _normalize_rpr(rpr)
        # Also normalize paragraph-mark and embedded Office Math control run properties.
        for rpr in root.xpath(".//w:rPr", namespaces={"w": W_NS}):
            _normalize_rpr(rpr)
        for paragraph in root.xpath(".//w:p[.//w:drawing]", namespaces={"w": W_NS}):
            ppr = paragraph.find(f"{{{W_NS}}}pPr")
            if ppr is None:
                ppr = etree.Element(f"{{{W_NS}}}pPr")
                paragraph.insert(0, ppr)
            spacing = _ensure_child(ppr, f"{{{W_NS}}}spacing")
            spacing.set(f"{{{W_NS}}}line", "240")
            spacing.set(f"{{{W_NS}}}lineRule", "auto")
            spacing.set(f"{{{W_NS}}}before", "0")
            spacing.set(f"{{{W_NS}}}after", "60")
            indent = _ensure_child(ppr, f"{{{W_NS}}}ind")
            indent.set(f"{{{W_NS}}}firstLine", "0")
            indent.set(f"{{{W_NS}}}left", "0")
            indent.set(f"{{{W_NS}}}right", "0")
            _ensure_child(ppr, f"{{{W_NS}}}jc").set(f"{{{W_NS}}}val", "center")
    if (
        name == "word/styles.xml"
        or name.startswith(("word/document", "word/header", "word/footer"))
    ):
        _normalize_border_and_shading(root)
    for element in root.iter():
        for attr in list(element.attrib):
            if etree.QName(attr).localname in {
                "themeColor", "themeFill", "themeTint", "themeShade", "asciiTheme",
                "hAnsiTheme", "eastAsiaTheme", "cstheme",
            }:
                element.attrib.pop(attr, None)
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def apply_docx_visual_defaults(path: str | Path) -> Path:
    """Normalize all DOCX run/style colors, Chinese fonts and drawing paragraphs."""
    docx_path = Path(path)
    if not docx_path.is_file():
        raise FileNotFoundError(docx_path)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{docx_path.stem}-",
                                          suffix=".docx", dir=str(docx_path.parent))
    os.close(fd)
    temporary = Path(temporary_name)
    try:
        with zipfile.ZipFile(docx_path, "r") as source, zipfile.ZipFile(
            temporary, "w", compression=zipfile.ZIP_DEFLATED
        ) as target:
            for item in source.infolist():
                payload = source.read(item.filename)
                if item.filename.endswith(".xml") and item.filename.startswith("word/"):
                    payload = _normalize_xml_part(item.filename, payload)
                target.writestr(item, payload)
        temporary.replace(docx_path)
    finally:
        temporary.unlink(missing_ok=True)
    return docx_path
