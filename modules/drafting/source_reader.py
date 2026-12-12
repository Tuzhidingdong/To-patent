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
        import fitz  # PyMuPDF

        with fitz.open(path) as document:
            return "\n".join(page.get_text("text") for page in document)
    except ImportError:
        pass
    except Exception as exc:
        raise SourceReadError(f"Could not parse PDF {path}: {exc}") from exc

    try:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    except ImportError as exc:
        raise SourceReadError(
            "PDF support requires PyMuPDF or pypdf; install the pdf extra."
        ) from exc
    except Exception as exc:
        raise SourceReadError(f"Could not parse PDF {path}: {exc}") from exc


def _read_docx(path: Path) -> str:
    try:
        from docx import Document
    except ImportError as exc:
        raise SourceReadError("DOCX support requires python-docx.") from exc

    document = Document(str(path))
    blocks: list[str] = []
    for paragraph in document.paragraphs:
        if paragraph.text.strip():
            blocks.append(paragraph.text)
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            if any(cells):
                blocks.append("\t".join(cells))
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
    return SourceDocument(
        path=str(source),
        name=source.name,
        kind=kind,
        text=normalized,
        sha256=digest,
    )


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
