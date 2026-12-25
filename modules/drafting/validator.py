"""Hard validation rules for patent books and CNIPA drawing assets."""
from __future__ import annotations
import re
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Mapping, Sequence
from lxml import etree

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
NS = {"w": W_NS, "m": M_NS}
MAX_DRAWING_WIDTH = 1948
MAX_DRAWING_HEIGHT = 2893
MAX_DRAWING_BATCH_BYTES = 30 * 1024 * 1024
DRAWING_FORMATS = {".png", ".jpg", ".jpeg", ".tif", ".tiff"}

@dataclass(frozen=True)
class ValidationIssue:
    code: str
    message: str
    path: str = ""
    level: str = "ERROR"

@dataclass
class ValidationReport:
    valid: bool
    abstract_character_count: int
    issues: list[ValidationIssue]

    def to_dict(self) -> dict:
        return {
            "valid": self.valid,
            "abstract_character_count": self.abstract_character_count,
            "issues": [asdict(issue) for issue in self.issues],
        }

    def raise_for_errors(self) -> None:
        errors = [issue for issue in self.issues if issue.level == "ERROR"]
        if errors:
            details = "; ".join(f"{issue.code}: {issue.message}" for issue in errors)
            raise ValueError("Patent document validation failed: " + details)


def count_abstract_characters(text: str) -> int:
    return len(re.sub(r"\s+", "", text or ""))


REQUIRED_SPEC_CHAPTERS = ("技术领域", "背景技术", "发明内容", "附图说明", "具体实施方式")


def validate_specification_chapters(chapter_texts: Sequence[str]) -> list[ValidationIssue]:
    """Require the five CNIPA specification chapters in the mandated order."""
    normalized = [str(item).strip().strip("【】") for item in chapter_texts]
    issues: list[ValidationIssue] = []
    positions = []
    for chapter in REQUIRED_SPEC_CHAPTERS:
        hits = [index for index, value in enumerate(normalized) if value == chapter]
        if not hits:
            issues.append(ValidationIssue("SPEC_SECTION_MISSING", f"说明书缺少必需章节【{chapter}】。"))
        else:
            positions.append((chapter, hits[0]))
    if len(positions) == len(REQUIRED_SPEC_CHAPTERS):
        actual = [index for _, index in positions]
        if actual != sorted(actual):
            order = "、".join(normalized[index] for index in actual)
            issues.append(ValidationIssue(
                "SPEC_SECTION_ORDER",
                f"说明书章节顺序错误：{order}；必须为技术领域→背景技术→发明内容→附图说明→具体实施方式。",
            ))
    return issues


def validate_submission_text(text: str, *, allow_draft_markers: bool = False) -> list[ValidationIssue]:
    """Fail closed on internal markers, source residue and non-statutory units."""
    value = str(text or "")
    issues: list[ValidationIssue] = []
    marker_level = "WARNING" if allow_draft_markers else "ERROR"
    if re.search(r"\[\s*(?:TO\s+CONFIRM|待补充|待确认|TODO)[^\]]*\]", value, re.IGNORECASE):
        issues.append(ValidationIssue(
            "DRAFT_MARKER", "正文仍含[TO CONFIRM]待确认标记；正式稿必须完成确认或补齐披露。",
            level=marker_level,
        ))
    if re.search(r"(?:内部审阅(?:清单|事项|意见)?|起草审查(?:附录|清单)?|内部审查清单|前提假设|证据台账|发明人待确认问题|待核实清单|代理师审阅事项|支持性检查|一致性检查|发明构思|review\\s*checklist)", value):
        issues.append(ValidationIssue(
            "INTERNAL_REVIEW_RESIDUE", "正文包含内部审阅清单/起草附录内容，不能进入正式五书正文。",
            level=marker_level,
        ))
    source_residue = re.compile(
        r"(?:[A-Za-z0-9_一-龥. -]+\.(?:docx|pdf)\b|\bSI\.docx\b|"
        r"\bManusc(?:ript|ipt)\b|\bFig(?:ure)?\s*\.?\s*S\s*\d*|"
        r"\bTable\s*S\s*\d*|\bP0\d{2}\b|§\s*\d+)",
        re.IGNORECASE,
    )
    if source_residue.search(value):
        issues.append(ValidationIssue(
            "SOURCE_FILE_RESIDUE",
            "正文残留外部论文/草稿文件名、补充材料图表编号或内部段落编号；请改写为专利正文引用。",
        ))
    illegal_unit = re.compile(r"(?<![A-Za-z])(?:gal|psi|inch(?:es)?|ft|lb)(?![A-Za-z])|°\s?F\b", re.IGNORECASE)
    match = illegal_unit.search(value)
    if match:
        issues.append(ValidationIssue(
            "ILLEGAL_UNIT",
            f"正文使用非法定计量单位“{match.group(0)}”；请换算为中国法定计量单位并注明换算依据。",
        ))
    return issues


def _read_document_xml(path: Path) -> etree._Element:
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("word/document.xml")
    return etree.fromstring(xml)


def _paragraph_records(root: etree._Element) -> list[tuple[str, str]]:
    body = root.find(f".//{{{W_NS}}}body")
    if body is None:
        return []
    records: list[tuple[str, str]] = []
    for paragraph in body.xpath(".//w:p", namespaces=NS):
        text = "".join(paragraph.xpath(".//w:t/text()", namespaces=NS))
        style_ids = paragraph.xpath("./w:pPr/w:pStyle/@w:val", namespaces=NS)
        records.append((text, str(style_ids[0]) if style_ids else ""))
    return records


def _is_heading_style(style_id: str) -> bool:
    value = (style_id or "").lower()
    return value.startswith(("heading", "title", "subtitle", "tocheading"))


def validate_paragraph_numbering(paragraphs: Sequence[str]) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    expected = 1
    for index, text in enumerate((item for item in paragraphs if item.strip()), start=1):
        match = re.match(r"^\s*\[(\d{4})\]", text)
        if not match:
            issues.append(ValidationIssue(
                "PARAGRAPH_NUMBER_MISSING",
                f"Non-empty description paragraph {index} has no [0001] style number.",
            ))
            continue
        actual = int(match.group(1))
        if actual != expected:
            issues.append(ValidationIssue(
                "PARAGRAPH_NUMBER_SEQUENCE",
                f"Expected [{expected:04d}] but found [{actual:04d}].",
            ))
        expected = actual + 1
    return issues


def count_omml_formulas(path: str | Path) -> int:
    return len(_read_document_xml(Path(path)).xpath(".//m:oMath", namespaces=NS))


def _check_drawing(path: Path) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    if path.suffix.lower() not in DRAWING_FORMATS:
        return [ValidationIssue("DRAWING_FORMAT", f"Unsupported drawing format {path.suffix!r}.", str(path))]
    if not path.is_file():
        return [ValidationIssue("DRAWING_MISSING", "Drawing file does not exist.", str(path))]
    try:
        from PIL import Image
        with Image.open(path) as image:
            dpi = image.info.get("dpi", (0, 0))
            x_dpi = float(dpi[0]) if dpi else 0.0
            y_dpi = float(dpi[1]) if dpi and len(dpi) > 1 else x_dpi
            if x_dpi < 299 or y_dpi < 299:
                issues.append(ValidationIssue("DRAWING_DPI", f"Expected 300 DPI; found {dpi}.", str(path)))
            width, height = image.size
            if width > MAX_DRAWING_WIDTH or height > MAX_DRAWING_HEIGHT:
                issues.append(ValidationIssue(
                    "DRAWING_DIMENSIONS",
                    f"Drawing is {width}x{height}px; maximum is {MAX_DRAWING_WIDTH}x{MAX_DRAWING_HEIGHT}px.",
                    str(path),
                ))
            if image.mode not in {"1", "L"}:
                issues.append(ValidationIssue(
                    "DRAWING_COLOR_MODE",
                    f"Expected monochrome/grayscale line art; found mode {image.mode}.",
                    str(path),
                ))
    except ImportError:
        issues.append(ValidationIssue("PILLOW_MISSING", "Pillow is required to validate drawing DPI.", str(path)))
    except Exception as exc:
        issues.append(ValidationIssue("DRAWING_READ_ERROR", str(exc), str(path)))
    return issues


def validate_drawing_batch(
    figure_paths: Sequence[str | Path],
    max_batch_bytes: int = MAX_DRAWING_BATCH_BYTES,
) -> list[ValidationIssue]:
    paths = [Path(path) for path in figure_paths]
    issues: list[ValidationIssue] = []
    total = 0
    for path in paths:
        if path.is_file() and path.suffix.lower() != ".png":
            # PNG is a review-only preview; only uploadable JPG/TIF assets count toward the portal batch cap.
            total += path.stat().st_size
        issues.extend(_check_drawing(path))
    if total > max_batch_bytes:
        issues.append(ValidationIssue(
            "DRAWING_BATCH_TOO_LARGE",
            f"Drawing batch is {total} bytes; maximum is {max_batch_bytes} bytes.",
        ))
    return issues


def validate_five_books(
    files: Mapping[str, str | Path],
    abstract_text: str,
    description_docx: str | Path,
    figure_references: Sequence[str],
    figure_labels: Sequence[str],
    figure_paths: Sequence[str | Path],
    expected_formula_count: int = 0,
    max_drawing_batch_bytes: int = MAX_DRAWING_BATCH_BYTES,
    allow_draft_markers: bool = False,
) -> ValidationReport:
    required = {"claims", "description", "abstract", "drawings", "abstract_drawing"}
    issues: list[ValidationIssue] = []
    formal_text: list[str] = []
    claim_body: list[str] = []
    for key in sorted(required - set(files)):
        issues.append(ValidationIssue("FIVE_BOOK_MISSING", f"Missing deliverable: {key}."))
    for key in sorted(required & set(files)):
        path = Path(files[key])
        if not path.is_file():
            issues.append(ValidationIssue("FILE_MISSING", f"File does not exist: {key}.", str(path)))
            continue
        try:
            with zipfile.ZipFile(path) as archive:
                if "word/document.xml" not in archive.namelist():
                    issues.append(ValidationIssue("INVALID_DOCX", f"{key} is not a valid DOCX package.", str(path)))
                else:
                    records = _paragraph_records(_read_document_xml(path))
                    nonempty = [text for text, _ in records if text.strip()]
                    formal_text.extend(nonempty)
                    if key == "claims":
                        claim_body = nonempty
        except (OSError, zipfile.BadZipFile):
            issues.append(ValidationIssue("INVALID_DOCX", f"{key} is not a valid DOCX package.", str(path)))

    if not claim_body:
        issues.append(ValidationIssue("CLAIMS_EMPTY", "正式权利要求书必须至少包含一项完整权利要求。", str(files.get("claims", ""))))
    elif not re.match(r"^\s*1\s*[.、．]", claim_body[0]):
        issues.append(ValidationIssue(
            "CLAIMS_LEADING_TITLE",
            "权利要求书正文必须直接以“1.”开始；不得在权利要求1前渲染发明名称或权利要求书标题。",
            str(files.get("claims", "")),
        ))
    if claim_body:
        from .audit_claims import audit as audit_claims
        for finding in audit_claims("\n".join(claim_body)):
            finding_level = (
                "WARNING" if allow_draft_markers and finding.code == "PLACEHOLDER"
                else finding.level
            )
            issues.append(ValidationIssue(
                finding.code, finding.message, str(files.get("claims", "")), finding_level
            ))

    if "description" in files and Path(files["description"]).is_file():
        try:
            chapter_records = _paragraph_records(_read_document_xml(Path(files["description"])))
            issues.extend(validate_specification_chapters([text for text, _ in chapter_records]))
        except Exception as exc:
            issues.append(ValidationIssue("SPECIFICATION_READ_ERROR", str(exc), str(files["description"])))

    issues.extend(validate_submission_text("\n".join(formal_text), allow_draft_markers=allow_draft_markers))

    abstract_count = count_abstract_characters(abstract_text)
    if abstract_count > 300:
        issues.append(ValidationIssue(
            "ABSTRACT_TOO_LONG",
            f"Abstract has {abstract_count} non-whitespace characters; maximum is 300.",
        ))

    desc_path = Path(description_docx)
    if desc_path.is_file():
        try:
            records = _paragraph_records(_read_document_xml(desc_path))
            body_paragraphs = [
                text for text, style_id in records
                if text.strip() and not _is_heading_style(style_id)
            ]
            issues.extend(validate_paragraph_numbering(body_paragraphs))
            formula_count = count_omml_formulas(desc_path)
            if formula_count < expected_formula_count:
                issues.append(ValidationIssue(
                    "OMML_FORMULA_MISSING",
                    f"Expected at least {expected_formula_count} native OMML formulas; found {formula_count}.",
                    str(desc_path),
                ))
            actual_references = {
                f"图{number}"
                for number in re.findall(r"图\s*(\d+)", " ".join(text for text, _ in records))
            }
            labels = set(figure_labels)
            for reference in actual_references:
                if reference not in labels:
                    issues.append(ValidationIssue(
                        "FIGURE_REFERENCE_MISMATCH",
                        f"Description references {reference}, but no corresponding drawing is present.",
                    ))
            for expected_reference in figure_references:
                if expected_reference not in actual_references:
                    issues.append(ValidationIssue(
                        "FIGURE_REFERENCE_MISSING",
                        f"Expected description reference {expected_reference} was not found.",
                    ))
        except Exception as exc:
            issues.append(ValidationIssue("DESCRIPTION_READ_ERROR", str(exc), str(desc_path)))

    issues.extend(validate_drawing_batch(figure_paths, max_batch_bytes=max_drawing_batch_bytes))
    return ValidationReport(
        valid=not any(issue.level == "ERROR" for issue in issues),
        abstract_character_count=abstract_count,
        issues=issues,
    )
