"""Load and validate local CNIPA filing configuration."""
from __future__ import annotations

import html
import json
import zipfile
from pathlib import Path
from typing import Any

FIVE_DOC_TABS = ("claims", "description", "drawings", "abstract")

# Label-first defaults for the CNIPA applicant/inventor modal forms. Profiles may
# override these with observed CSS selectors or alternate portal labels.
DEFAULT_APPLICANT_FIELD_SPECS = {
    "name": {"labels": ["名称", "申请人名称", "申请人姓名"]},
    "english_name": {"labels": ["英文名", "英文名称"]},
    "applicant_type": {"labels": ["申请人类型"], "type": "select"},
    "country_or_region": {
        "labels": ["国籍或注册国家(地区)", "国籍或注册国家（地区）", "国籍/注册国家(地区)"],
        "type": "select",
    },
    "id_type": {"labels": ["证件类型"], "type": "select"},
    "id_number": {"labels": ["证件号码", "证件号", "身份证号码", "身份证号"]},
    "residence": {"labels": ["经常居所地"], "type": "select"},
    "province_city": {"labels": ["省/市", "省市"], "type": "select"},
    "street_address": {"labels": ["街道门牌", "申请人地址", "地址"]},
    "postal_code": {"labels": ["邮政编码", "邮编"]},
    "email": {"labels": ["电子邮箱", "邮箱"]},
    "phone": {"labels": ["电话", "联系电话", "手机号码"]},
    # Backward-compatible fields used by earlier local configs.
    "unified_social_credit_code": {"labels": ["统一社会信用代码", "社会信用代码"]},
    "address": {"labels": ["申请人地址", "街道门牌", "地址"]},
}

DEFAULT_INVENTOR_FIELD_SPECS = {
    "name": {"labels": ["姓名", "发明人姓名", "发明人"]},
    "english_name": {"labels": ["英文名", "英文名称"]},
    "nationality_or_region": {
        "labels": ["国籍或地区", "国籍/地区", "国籍或地区（国家）"],
        "type": "select",
    },
    "id_type": {"labels": ["证件类型"], "type": "select"},
    "id_number": {"labels": ["证件号", "证件号码", "身份证号码", "身份证号"]},
}
DRAWING_EXTENSIONS = {".jpg", ".jpeg", ".tif", ".tiff"}
MAX_DRAWING_BATCH_BYTES = 30 * 1024 * 1024
MAX_FIVE_DOC_ZIP_BYTES = 200 * 1024 * 1024


def _resolve_path(base: Path, value: str | Path) -> Path:
    path = Path(value).expanduser()
    return path.resolve() if path.is_absolute() else (base / path).resolve()


def _content_value(base: Path, key: str, value: Any) -> str:
    if isinstance(value, dict):
        if "html" in value:
            return str(value["html"])
        value = value.get("path")
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"ckeditor_content.{key} must be non-empty HTML/text or a file path.")
    candidate = _resolve_path(base, value)
    if candidate.is_file():
        if candidate.suffix.lower() in {".html", ".htm"}:
            return candidate.read_text(encoding="utf-8")
        if candidate.suffix.lower() == ".docx":
            try:
                from docx import Document
            except ImportError as exc:
                raise RuntimeError("python-docx is required to convert a DOCX into CKEditor HTML.") from exc
            paragraphs = Document(candidate).paragraphs
            return "".join(f"<p>{html.escape(p.text)}</p>" for p in paragraphs if p.text.strip())
        text = candidate.read_text(encoding="utf-8")
        return "".join(f"<p>{html.escape(line)}</p>" for line in text.splitlines() if line.strip())
    # Literal markup is accepted; plain text is safely converted into paragraphs.
    if "<" in value and ">" in value:
        return value
    return "".join(f"<p>{html.escape(line)}</p>" for line in value.splitlines() if line.strip())


def load_submission_config(path: str | Path) -> dict[str, Any]:
    config_path = Path(path).expanduser().resolve()
    config = json.loads(config_path.read_text(encoding="utf-8"))
    required = ("invention_title", "applicants", "inventors")
    missing = [key for key in required if key not in config]
    if missing:
        raise ValueError(f"Submission config is missing required keys: {', '.join(missing)}")
    if not str(config["invention_title"]).strip():
        raise ValueError("invention_title must not be empty")
    if not isinstance(config["applicants"], list) or not config["applicants"]:
        raise ValueError("At least one applicant is required.")
    if not isinstance(config["inventors"], list) or not config["inventors"]:
        raise ValueError("At least one inventor is required.")

    mode = str(config.get("five_doc_mode", "ckeditor")).strip().lower()
    if mode not in {"ckeditor", "zip_upload"}:
        raise ValueError("five_doc_mode must be either 'ckeditor' or 'zip_upload'.")
    config["five_doc_mode"] = mode

    fee_reduction = config.get("fee_reduction", False)
    if not isinstance(fee_reduction, bool):
        raise ValueError("fee_reduction must be a boolean.")
    config["fee_reduction"] = fee_reduction

    figure_number = config.get("abstract_figure_number")
    if figure_number is not None:
        if isinstance(figure_number, bool) or not isinstance(figure_number, int) or figure_number < 1:
            raise ValueError("abstract_figure_number must be a positive integer.")
    config["drawings"] = config.get("drawings", [])
    if not isinstance(config["drawings"], list):
        raise ValueError("drawings must be a list.")

    normalized_drawings = []
    drawing_batch_size = 0
    for index, drawing in enumerate(config["drawings"]):
        if not isinstance(drawing, dict) or not drawing.get("path"):
            raise ValueError(f"drawings[{index}] must contain a path.")
        if drawing.get("black_and_white") is not True:
            raise ValueError(
                f"drawings[{index}] must explicitly declare black_and_white=true. "
                "The submission workflow will not silently alter drawing content."
            )
        file_path = _resolve_path(config_path.parent, drawing["path"])
        if not file_path.is_file():
            raise FileNotFoundError(f"Drawing file does not exist: {file_path}")
        if file_path.suffix.lower() not in DRAWING_EXTENSIONS:
            raise ValueError(f"Submission drawing must be JPG or TIF; got: {file_path.suffix}")
        try:
            from PIL import Image
            with Image.open(file_path) as image:
                dpi = image.info.get("dpi", (0, 0))
                x_dpi = float(dpi[0]) if dpi else 0.0
                y_dpi = float(dpi[1]) if dpi and len(dpi) > 1 else x_dpi
                if x_dpi < 299 or y_dpi < 299:
                    raise ValueError(f"Drawing must be 300 DPI; found {dpi}: {file_path}")
                width, height = image.size
                if width > 1948 or height > 2893:
                    raise ValueError(
                        f"Drawing dimensions {width}x{height}px exceed 1948x2893px: {file_path}"
                    )
                if image.mode not in {"1", "L"}:
                    raise ValueError(f"Drawing must be black-and-white/grayscale; found {image.mode}: {file_path}")
        except ImportError as exc:
            raise RuntimeError("Pillow is required to validate submission drawings.") from exc
        drawing_batch_size += file_path.stat().st_size
        normalized_drawings.append({
            "key": str(drawing.get("key") or f"drawing_{index + 1}"),
            "path": str(file_path),
            "black_and_white": True,
        })
    if drawing_batch_size > MAX_DRAWING_BATCH_BYTES:
        raise ValueError(
            f"Drawing batch is {drawing_batch_size} bytes; maximum is {MAX_DRAWING_BATCH_BYTES} bytes."
        )
    if normalized_drawings and figure_number is None:
        raise ValueError("abstract_figure_number is required when drawings are supplied.")
    config["drawings"] = normalized_drawings

    if mode == "ckeditor":
        content = config.get("ckeditor_content")
        if not isinstance(content, dict):
            raise ValueError("ckeditor_content must provide claims, description, drawings, and abstract.")
        missing_tabs = [key for key in FIVE_DOC_TABS if key not in content]
        if missing_tabs:
            raise ValueError(f"ckeditor_content is missing tabs: {', '.join(missing_tabs)}")
        config["ckeditor_content"] = {
            key: _content_value(config_path.parent, key, content[key])
            for key in FIVE_DOC_TABS
        }
    else:
        raw_zip = config.get("five_doc_zip")
        if not raw_zip:
            raise ValueError("five_doc_zip is required when five_doc_mode='zip_upload'.")
        zip_path = _resolve_path(config_path.parent, raw_zip)
        if not zip_path.is_file() or zip_path.suffix.lower() != ".zip":
            raise ValueError(f"five_doc_zip must point to an existing .zip file: {zip_path}")
        if not zipfile.is_zipfile(zip_path):
            raise ValueError(f"five_doc_zip is not a valid ZIP archive: {zip_path}")
        if zip_path.stat().st_size > MAX_FIVE_DOC_ZIP_BYTES:
            raise ValueError("five_doc_zip exceeds the 200 MB five-document ZIP limit.")
        with zipfile.ZipFile(zip_path, "r") as archive:
            xml_members = [
                name for name in archive.namelist()
                if not name.endswith("/") and Path(name).suffix.lower() == ".xml"
            ]
        if not xml_members:
            raise ValueError(
                "国知局 ZIP 仅接受官方 Word 转 XML 工具生成的 XML 压缩包，请改用 "
                "five_doc_mode=ckeditor 或先转换"
            )
        config["five_doc_zip"] = str(zip_path)

    if config.get("request_docx"):
        request_path = _resolve_path(config_path.parent, config["request_docx"])
        if not request_path.is_file() or request_path.suffix.lower() != ".docx":
            raise ValueError("request_docx must point to an existing .docx file.")
        config["request_docx"] = str(request_path)

    config["_config_path"] = str(config_path)
    return config
