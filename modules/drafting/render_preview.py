#!/usr/bin/env python3
"""Render DOCX patent books to per-page PNG previews through Word or LibreOffice."""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Sequence


def _convert_with_word(source: Path, pdf_path: Path) -> bool:
    if sys.platform != "win32":
        return False
    try:
        import win32com.client
    except ImportError:
        return False
    word = document = None
    try:
        word = win32com.client.DispatchEx("Word.Application")
        word.Visible = False
        word.DisplayAlerts = 0
        document = word.Documents.Open(str(source.resolve()), ReadOnly=True, AddToRecentFiles=False)
        pdf_target = str(pdf_path.resolve())
        pdf_path.unlink(missing_ok=True)
        try:
            document.ExportAsFixedFormat(pdf_target, 17)
        except Exception:
            pass
        if pdf_path.is_file():
            return True
        document.SaveAs(pdf_target, FileFormat=17)
        return pdf_path.is_file()
    finally:
        if document is not None:
            document.Close(False)
        if word is not None:
            word.Quit()


def _convert_with_libreoffice(source: Path, pdf_path: Path) -> bool:
    binary = shutil.which("soffice") or shutil.which("libreoffice")
    if not binary:
        return False
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [binary, "--headless", "--convert-to", "pdf", "--outdir",
         str(pdf_path.parent), str(source.resolve())],
        capture_output=True, text=True, check=False,
    )
    generated = pdf_path.parent / f"{source.stem}.pdf"
    if result.returncode != 0 or not generated.is_file():
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"LibreOffice DOCX-to-PDF conversion failed: {detail}")
    if generated.resolve() != pdf_path.resolve():
        generated.replace(pdf_path)
    return True


def convert_docx_to_pdf(source: Path, pdf_path: Path) -> Path:
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    if _convert_with_word(source, pdf_path):
        return pdf_path
    if _convert_with_libreoffice(source, pdf_path):
        return pdf_path
    raise RuntimeError(
        "No supported DOCX renderer is available. Install Microsoft Word with pywin32 "
        "on Windows, or LibreOffice (soffice/libreoffice) on PATH."
    )


def render_preview_pages(docx_paths: Sequence[str | Path],
                         output_dir: str | Path = "compiled/preview_pages",
                         dpi: int = 150) -> list[Path]:
    try:
        import fitz
    except ImportError as exc:
        raise RuntimeError("PyMuPDF is required to render per-page previews.") from exc
    if dpi < 72 or dpi > 600:
        raise ValueError("dpi must be between 72 and 600.")
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    pdf_dir = output / "_pdf"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    rendered: list[Path] = []
    for value in docx_paths:
        source = Path(value)
        if not source.is_file() or source.suffix.lower() != ".docx":
            raise FileNotFoundError(f"Expected an existing DOCX file: {source}")
        pdf_path = pdf_dir / f"{source.stem}.pdf"
        convert_docx_to_pdf(source, pdf_path)
        with fitz.open(pdf_path) as document:
            matrix = fitz.Matrix(dpi/72.0, dpi/72.0)
            for number, page in enumerate(document, start=1):
                pixmap = page.get_pixmap(matrix=matrix, alpha=False)
                target = output / f"{source.stem}-page-{number:03d}.png"
                pixmap.save(target)
                rendered.append(target)
    return rendered


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("docx", nargs="+", type=Path)
    parser.add_argument("--output-dir", type=Path, default=Path("compiled/preview_pages"))
    parser.add_argument("--dpi", type=int, default=150)
    args = parser.parse_args(argv)
    pages = render_preview_pages(args.docx, args.output_dir, args.dpi)
    print(f"Rendered {len(pages)} page(s) into {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
