"""Read scientific papers and Supporting Information from common source formats."""
from __future__ import annotations

import csv
import hashlib
from pathlib import Path
from typing import Iterable

from .models import SourceDocument


class SourceReadError(RuntimeError):
    pass


def _read_pdf(path: Path) -> str:
    try:
        import fitz
        with fitz.open(path) as document:
            pages = []
            for page_number, page in enumerate(document, start=1):
                try:
                    text = page.get_text("text", sort=True)
                except TypeError:
                    text = page.get_text("text")
                if not text.strip():
                    blocks = page.get_text("blocks")
                    text = "\n".join(str(block[4]) for block in blocks if len(block) > 4 and str(block[4]).strip())
                if text.strip():
                    pages.append(f"[PDF page {page_number}]\n{text}")
                elif page.get_images(full=True):
                    raise SourceReadError(
                        f"PDF page {page_number} in {path.name} contains image content but no extractable text; "
                        "OCR/manual source verification is required before drafting."
                    )
            return "\n".join(pages)
    except ImportError:
        pass
    except Exception as exc:
        raise SourceReadError(f"Could not parse PDF {path}: {exc}") from exc

    try:
        from pypdf import PdfReader
        reader = PdfReader(str(path))
        return "\n".join(
            f"[PDF page {number}]\n{page.extract_text() or ''}"
            for number, page in enumerate(reader.pages, start=1)
        )
    except ImportError as exc:
        raise SourceReadError("PDF support requires PyMuPDF or pypdf; install the pdf extra.") from exc
    except Exception as exc:
        raise SourceReadError(f"Could not parse PDF {path}: {exc}") from exc


def _read_docx(path: Path) -> str:
    try:
        from docx import Document
        from docx.oxml.ns import qn
        from docx.text.paragraph import Paragraph
        from docx.table import Table
    except ImportError as exc:
        raise SourceReadError("DOCX support requires python-docx.") from exc

    document = Document(str(path))
    blocks: list[str] = []
    seen_cells: set[object] = set()

    def walk_container(element, parent) -> None:
        for child in element.iterchildren():
            if child.tag == qn("w:p"):
                text = Paragraph(child, parent).text
                if text.strip():
                    blocks.append(text)
            elif child.tag == qn("w:tbl"):
                table = Table(child, parent)
                for row in table.rows:
                    for cell in row.cells:
                        cell_key = cell._tc
                        if cell_key in seen_cells:
                            continue
                        seen_cells.add(cell_key)
                        walk_container(cell._tc, cell)

    walk_container(document._element.body, document)
    for section_index, section in enumerate(document.sections, start=1):
        containers = (
            ("首页页眉", section.first_page_header),
            ("偶数页页眉", section.even_page_header),
            ("常规页眉", section.header),
            ("首页页脚", section.first_page_footer),
            ("偶数页页脚", section.even_page_footer),
            ("常规页脚", section.footer),
        )
        for label, container in containers:
            before = len(blocks)
            walk_container(container._element, container)
            if len(blocks) > before:
                blocks.insert(before, f"[第{section_index}节{label}]")
    if not blocks:
        raise SourceReadError(f"No extractable text found in {path.name}.")
    return "\n".join(blocks)


def read_source(path: str | Path) -> SourceDocument:
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise SourceReadError(f"Source file does not exist: {source}")
    suffix = source.suffix.lower()
    raw = source.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()

    if suffix == ".pdf":
        text = _read_pdf(source)
        kind = "pdf"
    elif suffix == ".docx":
        text = _read_docx(source)
        kind = "docx"
    elif suffix in {".txt", ".md", ".rst"}:
        text = raw.decode("utf-8-sig", errors="replace")
        kind = "text"
    elif suffix in {".csv", ".tsv"}:
        delimiter = "\t" if suffix == ".tsv" else ","
        rows = csv.reader(raw.decode("utf-8-sig", errors="replace").splitlines(), delimiter=delimiter)
        text = "\n".join("\t".join(row) for row in rows)
        kind = "table"
    else:
        raise SourceReadError(
            f"Unsupported source format {suffix!r}; supported: PDF, DOCX, TXT, MD, CSV, TSV."
        )

    normalized = "\n".join(line.strip() for line in text.replace("\x00", "").splitlines())
    normalized = "\n".join(line for line in normalized.splitlines() if line)
    if not normalized.strip():
        raise SourceReadError(f"No extractable text found in {source.name}.")
    return SourceDocument(path=str(source), name=source.name, kind=kind, text=normalized, sha256=digest)


def read_source_bundle(
    paper_path: str | Path,
    supporting_paths: Iterable[str | Path] = (),
) -> list[SourceDocument]:
    documents = [read_source(paper_path)]
    seen = {documents[0].sha256}
    for path in supporting_paths:
        document = read_source(path)
        if document.sha256 not in seen:
            documents.append(document)
            seen.add(document.sha256)
    return documents
