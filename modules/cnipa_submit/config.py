"""Load and validate non-secret filing data from a local JSON file."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


FIVE_DOCUMENT_KEYS = ("request", "description", "claims", "abstract", "abstract_drawing")
DRAWING_EXTENSIONS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".pdf"}


def load_submission_config(path: str | Path) -> dict[str, Any]:
    config_path = Path(path).expanduser().resolve()
    config = json.loads(config_path.read_text(encoding="utf-8"))
    required = ("invention_title", "ipc_codes", "applicants", "inventors", "five_documents", "drawings")
    missing = [key for key in required if key not in config]
    if missing:
        raise ValueError(f"Submission config is missing required keys: {', '.join(missing)}")
    if not str(config["invention_title"]).strip():
        raise ValueError("invention_title must not be empty")
    if not config["applicants"]:
        raise ValueError("At least one applicant is required.")
    if not config["inventors"]:
        raise ValueError("At least one inventor is required.")

    documents = config["five_documents"]
    missing_docs = [key for key in FIVE_DOCUMENT_KEYS if key not in documents]
    if missing_docs:
        raise ValueError(f"five_documents is missing: {', '.join(missing_docs)}")

    for key, raw_path in documents.items():
        file_path = _resolve_path(config_path.parent, raw_path)
        if not file_path.is_file():
            raise FileNotFoundError(f"Five-document file does not exist ({key}): {file_path}")
        if file_path.suffix.lower() != ".docx":
            raise ValueError(f"Five-document file must be .docx ({key}): {file_path}")
        documents[key] = str(file_path)

    normalized_drawings = []
    for index, drawing in enumerate(config["drawings"]):
        if not isinstance(drawing, dict) or not drawing.get("path"):
            raise ValueError(f"drawings[{index}] must contain a path.")
        if drawing.get("black_and_white") is not True:
            raise ValueError(
                f"drawings[{index}] must explicitly declare black_and_white=true. "
                "Visual content is not converted or silently altered."
            )
        file_path = _resolve_path(config_path.parent, drawing["path"])
        if not file_path.is_file():
            raise FileNotFoundError(f"Drawing file does not exist: {file_path}")
        if file_path.suffix.lower() not in DRAWING_EXTENSIONS:
            raise ValueError(f"Unsupported drawing format: {file_path.suffix}")
        normalized_drawings.append(
            {"key": str(drawing.get("key") or f"drawing_{index + 1}"), "path": str(file_path)}
        )
    config["drawings"] = normalized_drawings
    config["_config_path"] = str(config_path)
    return config


def _resolve_path(base: Path, value: str | Path) -> Path:
    path = Path(value).expanduser()
    return path.resolve() if path.is_absolute() else (base / path).resolve()
