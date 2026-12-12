"""WordprocessingML text-node replacement with package/style integrity checks.

Only text values in word/document.xml are changed. The XML tree is not rebuilt
through python-docx, so original paragraph/run properties, drawings, hyperlinks,
OMML formula subtrees, numbering, headers, footers, styles and relationships are
not normalized as a side effect of saving.
"""
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from lxml import etree

from .models import AppliedEdit, RevisionEdit

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
XML_NS = "http://www.w3.org/XML/1998/namespace"
NS = {"w": W_NS, "m": M_NS}
DOCUMENT_PART = "word/document.xml"


class DocumentEditError(RuntimeError):
    pass


@dataclass(frozen=True)
class PackageIntegrity:
    part_names_unchanged: bool
    non_document_parts_unchanged: bool
    paragraph_count_unchanged: bool
    run_and_paragraph_properties_unchanged: bool
    formula_subtrees_unchanged: bool
    paragraph_numbers_unchanged: bool

    @property
    def valid(self) -> bool:
        return all((
            self.part_names_unchanged,
            self.non_document_parts_unchanged,
            self.paragraph_count_unchanged,
            self.run_and_paragraph_properties_unchanged,
            self.formula_subtrees_unchanged,
            self.paragraph_numbers_unchanged,
        ))

    def to_dict(self) -> dict[str, bool]:
        return {
            "part_names_unchanged": self.part_names_unchanged,
            "non_document_parts_unchanged": self.non_document_parts_unchanged,
            "paragraph_count_unchanged": self.paragraph_count_unchanged,
            "run_and_paragraph_properties_unchanged": self.run_and_paragraph_properties_unchanged,
            "formula_subtrees_unchanged": self.formula_subtrees_unchanged,
            "paragraph_numbers_unchanged": self.paragraph_numbers_unchanged,
            "valid": self.valid,
        }


def _body_paragraphs(root: etree._Element) -> list[etree._Element]:
    body = root.find(f".//{{{W_NS}}}body")
    if body is None:
        raise DocumentEditError("Invalid DOCX: word/document.xml has no w:body.")
    return body.xpath(".//w:p", namespaces=NS)


def _paragraph_text(paragraph: etree._Element) -> str:
    return "".join(paragraph.xpath(".//w:t/text()", namespaces=NS))


def _find_occurrences(text: str, needle: str) -> list[int]:
    positions: list[int] = []
    offset = 0
    while True:
        index = text.find(needle, offset)
        if index < 0:
            return positions
        positions.append(index)
        offset = index + max(1, len(needle))


def _set_text(node: etree._Element, value: str) -> None:
    node.text = value
    if value.startswith(" ") or value.endswith(" "):
        node.set(f"{{{XML_NS}}}space", "preserve")
    else:
        node.attrib.pop(f"{{{XML_NS}}}space", None)


def _replace_in_paragraph(
    paragraph: etree._Element,
    edit: RevisionEdit,
    paragraph_index: int,
) -> None:
    if not edit.before:
        raise DocumentEditError("An edit's before value cannot be empty.")
    if not edit.reason.strip():
        raise DocumentEditError("Every edit must include a non-empty reason.")

    text_nodes = paragraph.xpath(".//w:t", namespaces=NS)
    texts = [node.text or "" for node in text_nodes]
    flat_text = "".join(texts)
    positions = _find_occurrences(flat_text, edit.before)
    if not positions:
        raise DocumentEditError(
            f"Target text not found in paragraph {paragraph_index}: {edit.before!r}"
        )
    if edit.occurrence is None and len(positions) != 1:
        raise DocumentEditError(
            f"Target text occurs {len(positions)} times in paragraph {paragraph_index}; "
            "set occurrence (zero-based) to make the edit deterministic."
        )
    occurrence = 0 if edit.occurrence is None else edit.occurrence
    if occurrence < 0 or occurrence >= len(positions):
        raise DocumentEditError(
            f"Occurrence {occurrence} is outside the {len(positions)} available matches."
        )

    start = positions[occurrence]
    end = start + len(edit.before)
    prefix_before = re.match(r"^\s*\[\d{4}\]", flat_text)
    old_number = prefix_before.group(0) if prefix_before else None
    updated_flat = flat_text[:start] + edit.after + flat_text[end:]
    prefix_after = re.match(r"^\s*\[\d{4}\]", updated_flat)
    new_number = prefix_after.group(0) if prefix_after else None
    if old_number != new_number:
        raise DocumentEditError(
            f"Edit in paragraph {paragraph_index} would change its [0001] paragraph number."
        )

    offsets: list[tuple[int, int]] = []
    cursor = 0
    for text in texts:
        offsets.append((cursor, cursor + len(text)))
        cursor += len(text)

    touched = [
        index for index, (node_start, node_end) in enumerate(offsets)
        if node_end > start and node_start < end
    ]
    if not touched:
        raise DocumentEditError("Target text did not map to Word text nodes.")
    first_index, last_index = touched[0], touched[-1]
    first_start = start - offsets[first_index][0]
    last_end = end - offsets[last_index][0]

    first_value = texts[first_index]
    if first_index == last_index:
        replacement = first_value[:first_start] + edit.after + first_value[last_end:]
        _set_text(text_nodes[first_index], replacement)
    else:
        _set_text(text_nodes[first_index], first_value[:first_start] + edit.after)
        for index in touched[1:-1]:
            _set_text(text_nodes[index], "")
        last_value = texts[last_index]
        _set_text(text_nodes[last_index], last_value[last_end:])


def _xml_bytes(root: etree._Element) -> bytes:
    return etree.tostring(
        root,
        encoding="UTF-8",
        xml_declaration=True,
        standalone=True,
    )


def _style_fingerprint(root: etree._Element) -> tuple[bytes, ...]:
    nodes = root.xpath(".//w:pPr | .//w:rPr", namespaces=NS)
    return tuple(etree.tostring(node, method="c14n") for node in nodes)


def _formula_fingerprint(root: etree._Element) -> tuple[bytes, ...]:
    formulas = root.xpath(".//m:oMath | .//m:oMathPara", namespaces=NS)
    return tuple(etree.tostring(node, method="c14n") for node in formulas)


def _paragraph_number_fingerprint(root: etree._Element) -> tuple[str | None, ...]:
    values: list[str | None] = []
    for paragraph in _body_paragraphs(root):
        match = re.match(r"^\s*(\[\d{4}\])", _paragraph_text(paragraph))
        values.append(match.group(1) if match else None)
    return tuple(values)


def _copy_package_with_document_xml(
    source_path: Path,
    output_path: Path,
    new_document_xml: bytes,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    with zipfile.ZipFile(source_path, "r") as source:
        infos = source.infolist()
        original_names = tuple(info.filename for info in infos)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(output_path, "w") as destination:
            for info in infos:
                data = new_document_xml if info.filename == DOCUMENT_PART else source.read(info.filename)
                destination.writestr(info, data)
    with zipfile.ZipFile(output_path, "r") as result:
        output_names = tuple(result.namelist())
    return original_names, output_names


def apply_docx_xml_edits(
    source_path: str | Path,
    output_path: str | Path,
    edits: Sequence[RevisionEdit],
) -> tuple[list[AppliedEdit], PackageIntegrity]:
    """Apply deterministic paragraph-scoped edits and verify preservation invariants."""
    source = Path(source_path)
    output = Path(output_path)
    if source.suffix.lower() != ".docx":
        raise DocumentEditError("Only .docx (not .docm or legacy .doc) files are supported.")
    if not source.is_file():
        raise FileNotFoundError(source)
    if not edits:
        raise DocumentEditError("At least one revision edit is required.")

    with zipfile.ZipFile(source, "r") as archive:
        if DOCUMENT_PART not in archive.namelist():
            raise DocumentEditError("The source file is not a valid DOCX package.")
        document_bytes = archive.read(DOCUMENT_PART)
    parser = etree.XMLParser(resolve_entities=False, no_network=True, remove_blank_text=False)
    original_root = etree.fromstring(document_bytes, parser)
    edited_root = etree.fromstring(document_bytes, parser)
    original_paragraphs = _body_paragraphs(original_root)
    paragraphs = _body_paragraphs(edited_root)
    applied: list[AppliedEdit] = []

    for edit in edits:
        if edit.paragraph_index is not None:
            indices = [edit.paragraph_index]
            if edit.paragraph_index < 0 or edit.paragraph_index >= len(paragraphs):
                raise DocumentEditError(f"Paragraph index {edit.paragraph_index} is out of range.")
        else:
            indices = [
                index for index, paragraph in enumerate(paragraphs)
                if edit.before in _paragraph_text(paragraph)
            ]
            if not indices:
                raise DocumentEditError(f"Target text not found: {edit.before!r}")
            if len(indices) > 1:
                raise DocumentEditError(
                    f"Target text occurs in {len(indices)} paragraphs; provide paragraph_index."
                )

        target_index = indices[0]
        _replace_in_paragraph(paragraphs[target_index], edit, target_index)
        applied.append(
            AppliedEdit(
                paragraph_index=target_index,
                before=edit.before,
                after=edit.after,
                reason=edit.reason,
            )
        )

    part_names_before, part_names_after = _copy_package_with_document_xml(
        source, output, _xml_bytes(edited_root)
    )
    with zipfile.ZipFile(source, "r") as original_zip, zipfile.ZipFile(output, "r") as edited_zip:
        names = set(original_zip.namelist()) | set(edited_zip.namelist())
        non_document_same = all(
            original_zip.read(name) == edited_zip.read(name)
            for name in names
            if name != DOCUMENT_PART
        )

    integrity = PackageIntegrity(
        part_names_unchanged=part_names_before == part_names_after,
        non_document_parts_unchanged=non_document_same,
        paragraph_count_unchanged=len(original_paragraphs) == len(paragraphs),
        run_and_paragraph_properties_unchanged=(
            _style_fingerprint(original_root) == _style_fingerprint(edited_root)
        ),
        formula_subtrees_unchanged=(
            _formula_fingerprint(original_root) == _formula_fingerprint(edited_root)
        ),
        paragraph_numbers_unchanged=(
            _paragraph_number_fingerprint(original_root)
            == _paragraph_number_fingerprint(edited_root)
        ),
    )
    if not integrity.valid:
        output.unlink(missing_ok=True)
        raise DocumentEditError(
            "DOCX preservation invariant failed: "
            + ", ".join(key for key, value in integrity.to_dict().items() if key != "valid" and not value)
        )
    return applied, integrity
