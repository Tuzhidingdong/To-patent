"""Loss-preserving patent DOCX revision engine."""

from .engine import revise_docx
from .models import RevisionEdit, RevisionResult

__all__ = ["revise_docx", "RevisionEdit", "RevisionResult"]
