from __future__ import annotations
import zipfile
from pathlib import Path
from docx import Document
from PIL import Image

from modules.drafting.models import DrawingSpec, PatentDraft
from modules.drafting.writer import (
    build_cnipa_zip_placeholder, export_ckeditor_html_fragments, write_cnipa_export_package, write_five_books,
)
from modules.drafting.validator import MAX_DRAWING_HEIGHT, MAX_DRAWING_WIDTH, validate_drawing_batch


def make_draft():
    return PatentDraft(
        title="测试发明",
        claims=["一种测试装置，其特征在于，包括处理模块。", "根据权利要求1所述的装置，其中所述模块连接至输入端。"],
        description_paragraphs=["本发明涉及测试设备技术领域。", "该装置包括处理模块和输入端。"],
        abstract="一种测试装置，包括处理模块和输入端。",
        drawings=[DrawingSpec(1, "测试装置结构示意图", ("输入端", "处理模块", "输出端"))],
    )


def test_write_five_books_exports_300_dpi_jpg_tif_and_png_preview(tmp_path):
    bundle = write_five_books(make_draft(), tmp_path / "draft")
    assert len(bundle.figure_files) == 1
    preview = bundle.figure_files[0]
    jpg = preview.with_suffix(".jpg")
    tif = preview.with_suffix(".tif")
    assert preview.is_file() and jpg.is_file() and tif.is_file()
    assert bundle.submission_drawings == (jpg, tif)

    for path, expected_modes in ((preview, {"1", "L"}), (jpg, {"L"}), (tif, {"1", "L"})):
        with Image.open(path) as image:
            assert image.info["dpi"][0] >= 299
            assert image.info["dpi"][1] >= 299
            assert image.width <= MAX_DRAWING_WIDTH
            assert image.height <= MAX_DRAWING_HEIGHT
            assert image.mode in expected_modes
    assert validate_drawing_batch([preview, jpg, tif]) == []


def test_export_ckeditor_fragments_are_clean_and_escape_text(tmp_path):
    draft = make_draft()
    bundle = write_five_books(draft, tmp_path / "draft")
    fragments = export_ckeditor_html_fragments(draft, tmp_path / "html", list(bundle.figure_files))
    assert set(fragments) == {"claims", "description", "drawings", "abstract"}
    claims = fragments["claims"].read_text(encoding="utf-8")
    drawings = fragments["drawings"].read_text(encoding="utf-8")
    assert claims.startswith("<p>1.") and "<p>2." in claims
    assert "<script" not in claims and "<style" not in claims
    assert "<figure><img src=" in drawings
    assert "data:image/png;base64," in drawings


def test_five_book_zip_placeholder_contains_five_books_and_drawing_assets(tmp_path):
    draft = make_draft()
    bundle = write_five_books(draft, tmp_path / "draft")
    request_path = tmp_path / "请求书.docx"
    doc = Document()
    doc.add_paragraph("申请请求书占位")
    doc.save(request_path)
    package = write_cnipa_export_package(
        draft, bundle, tmp_path / "package", request_path, abstract_figure_number=1
    )
    assert package.zip_path.is_file()
    assert set(package.html_fragments) == {"claims", "description", "drawings", "abstract"}
    with zipfile.ZipFile(package.zip_path) as archive:
        names = set(archive.namelist())
        assert {
            "请求书.docx", "说明书.docx", "权利要求书.docx", "说明书摘要.docx",
            "说明书附图.docx", "manifest.json",
        }.issubset(names)
        assert any(name.endswith(".jpg") for name in names)
        assert any(name.endswith(".tif") for name in names)
        manifest = archive.read("manifest.json").decode("utf-8")
        assert '"abstract_figure_number": 1' in manifest
        assert '"official_schema_verified": false' in manifest
