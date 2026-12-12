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
        if not self.valid:
            details = "; ".join(f"{issue.code}: {issue.message}" for issue in self.issues)
            raise ValueError("Patent document validation failed: " + details)


def count_abstract_characters(text: str) -> int:
    return len(re.sub(r"\s+", "", text or ""))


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
) -> ValidationReport:
    required = {"claims", "description", "abstract", "drawings", "abstract_drawing"}
    issues: list[ValidationIssue] = []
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
        except (OSError, zipfile.BadZipFile):
            issues.append(ValidationIssue("INVALID_DOCX", f"{key} is not a valid DOCX package.", str(path)))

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
    return ValidationReport(valid=not issues, abstract_character_count=abstract_count, issues=issues)
