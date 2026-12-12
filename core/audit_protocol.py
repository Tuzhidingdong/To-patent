"""Stable interface between feature modules and the independent patent audit module."""
from __future__ import annotations

from dataclasses import asdict, dataclass, is_dataclass
import os
from importlib import import_module
from typing import Any, Mapping, Protocol, Sequence, runtime_checkable


@dataclass(frozen=True)
class PatentRecord:
    jurisdiction: str = ""
    publication_number: str = ""
    title: str = ""
    abstract: str = ""
    url: str = ""
    applicant: str = ""
    publication_date: str = ""
    relevance_score: float | None = None


@dataclass(frozen=True)
class ClaimSupport:
    claim: str
    supported: bool
    evidence_ids: tuple[str, ...] = ()
    unsupported_features: tuple[str, ...] = ()
    rationale: str = ""


@runtime_checkable
class PatentAuditGateway(Protocol):
    def search(
        self,
        query: str,
        jurisdictions: Sequence[str],
        limit: int = 20,
    ) -> Sequence[PatentRecord | Mapping[str, Any]]:
        ...

    def incremental_search(
        self,
        query: str,
        jurisdictions: Sequence[str],
        limit: int = 20,
    ) -> Sequence[PatentRecord | Mapping[str, Any]]:
        ...

    def review_claim_support(
        self,
        claims: Sequence[str],
        evidence: Sequence[PatentRecord | Mapping[str, Any]],
    ) -> Sequence[ClaimSupport | Mapping[str, Any]]:
        ...


class AuditIntegrationError(RuntimeError):
    """Raised when the global audit service is missing, incomplete or unavailable."""


def to_mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    if is_dataclass(value):
        return asdict(value)
    if hasattr(value, "model_dump"):
        return dict(value.model_dump())
    if hasattr(value, "dict"):
        return dict(value.dict())
    if hasattr(value, "__dict__"):
        return dict(vars(value))
    return {"value": str(value)}


def normalize_patent_record(value: Any) -> PatentRecord:
    data = to_mapping(value)
    applicant = data.get("applicant") or data.get("assignee") or data.get("applicants") or []
    if isinstance(applicant, (list, tuple)):
        applicant = ", ".join(str(item) for item in applicant)
    return PatentRecord(
        jurisdiction=str(data.get("jurisdiction") or data.get("country") or ""),
        publication_number=str(
            data.get("publication_number")
            or data.get("publication_no")
            or data.get("patent_number")
            or data.get("id")
            or ""
        ),
        title=str(data.get("title") or data.get("invention_title") or ""),
        abstract=str(data.get("abstract") or data.get("summary") or ""),
        url=str(data.get("url") or data.get("source_url") or ""),
        applicant=str(applicant),
        publication_date=str(data.get("publication_date") or data.get("date") or ""),
        relevance_score=_optional_float(
            data.get("relevance_score", data.get("similarity_score", data.get("score")))
        ),
    )


def _optional_float(value: Any) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def _validate_gateway(gateway: Any, source: str) -> PatentAuditGateway:
    missing = [
        name
        for name in ("search", "incremental_search", "review_claim_support")
        if not callable(getattr(gateway, name, None))
    ]
    if missing:
        raise AuditIntegrationError(
            f"{source} returned an incompatible gateway; missing methods: {', '.join(missing)}"
        )
    return gateway


def load_global_audit_gateway(
    *,
    browser_search: bool | None = None,
    browser_cdp_url: str | None = None,
    browser_user_data_dir: str | None = None,
    browser_headed: bool | None = None,
) -> PatentAuditGateway:
    """Load a formal gateway or the GlobalAuditRunner adapter with browser settings."""
    errors: list[str] = []
    env_browser_search = os.getenv("PATENT_SEARCH_BROWSER_SEARCH", "").strip().lower() in {
        "1", "true", "yes", "on",
    }
    env_browser_headed = os.getenv("PATENT_SEARCH_BROWSER_HEADED", "").strip().lower() in {
        "1", "true", "yes", "on",
    }
    browser_options_requested = (
        browser_search is True
        or (browser_search is None and env_browser_search)
        or bool(browser_cdp_url or os.getenv("PATENT_SEARCH_CDP_URL"))
        or bool(browser_user_data_dir or os.getenv("PATENT_SEARCH_USER_DATA_DIR"))
        or browser_headed is not None
        or env_browser_headed
    )
    if not browser_options_requested:
        try:
            module = import_module("modules.global_audit.gateway")
            factory = getattr(module, "get_default_gateway")
            return _validate_gateway(factory(), "modules.global_audit.gateway")
        except (ImportError, AttributeError, TypeError) as exc:
            errors.append(f"gateway factory: {exc}")

    try:
        module = import_module("modules.global_audit")
    except ImportError as exc:
        raise AuditIntegrationError(
            "global_audit is not installed. Merge/install modules.global_audit "
            "before running online patent drafting or revision."
        ) from exc

    factory = getattr(module, "get_default_gateway", None)
    if callable(factory):
        return _validate_gateway(factory(), "modules.global_audit")

    if all(hasattr(module, name) for name in (
        "TechnicalProposal", "run_global_audit", "IndependentPatentExaminer"
    )):
        from .global_audit_adapter import GlobalAuditRunnerAdapter
        return _validate_gateway(
            GlobalAuditRunnerAdapter(
                module,
                browser_search=browser_search,
                browser_cdp_url=browser_cdp_url,
                browser_user_data_dir=browser_user_data_dir,
                browser_headed=browser_headed,
            ),
            "GlobalAuditRunnerAdapter",
        )

    raise AuditIntegrationError(
        "modules.global_audit is present but exposes neither get_default_gateway() "
        "nor the supported TechnicalProposal/run_global_audit/IndependentPatentExaminer API. "
        + "; ".join(errors)
    )
