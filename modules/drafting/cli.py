"""Paper-to-patent planning and deterministic structured-draft compilation."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from collections.abc import Sequence
from typing import Any

from .models import DrawingSpec, PatentDraft
from .planner import create_plan_from_files
from .writer import build_draft, export_ckeditor_html_fragments, write_five_books


def _items(value: Any, field: str) -> list[str]:
    if not isinstance(value, list):
        raise ValueError(f"{field} must be a JSON array.")
    result = []
    for index, item in enumerate(value):
        if isinstance(item, dict):
            item = item.get("text") or item.get("latex") or item.get("content")
        text = str(item or "").strip()
        if not text:
            raise ValueError(f"{field}[{index}] must contain non-empty text.")
        result.append(text)
    return result


def _drawings(value: Any, base_dir: Path | None = None) -> list[DrawingSpec]:
    if not isinstance(value, list) or not value:
        raise ValueError("drawings must be a non-empty JSON array.")
    result = []
    for index, item in enumerate(value, start=1):
        if isinstance(item, str):
            item = {"caption": item}
        if not isinstance(item, dict):
            raise ValueError(f"drawings[{index - 1}] must be an object or caption string.")
        number = item.get("number", index)
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            raise ValueError(f"drawings[{index - 1}].number must be a positive integer.")
        caption = str(item.get("caption") or item.get("title") or item.get("description") or "").strip()
        if not caption:
            raise ValueError(f"drawings[{index - 1}] is missing caption/title.")
        figure_type = str(item.get("type") or item.get("figure_type") or "flowchart").lower()
        if figure_type not in {"flowchart", "source_image"}:
            raise ValueError(f"drawings[{index - 1}].type must be 'flowchart' or 'source_image'.")
        source_image = item.get("source_image")
        if figure_type == "source_image":
            if not str(source_image or "").strip():
                raise ValueError(f"drawings[{index - 1}] of type source_image requires source_image.")
            image_path = Path(str(source_image)).expanduser()
            if not image_path.is_absolute() and base_dir is not None:
                image_path = base_dir / image_path
            source_image = str(image_path.resolve())
            if not image_path.is_file():
                raise ValueError(f"drawings[{index - 1}].source_image does not exist: {image_path}")
        raw_nodes = item.get("nodes") or []
        raw_edges = item.get("edges") or []
        if not isinstance(raw_nodes, list) or not isinstance(raw_edges, list):
            raise ValueError(f"drawings[{index - 1}].nodes and edges must be arrays.")
        if any(not isinstance(node, dict) for node in raw_nodes):
            raise ValueError(f"drawings[{index - 1}].nodes entries must be objects.")
        if any(not isinstance(edge, dict) for edge in raw_edges):
            raise ValueError(f"drawings[{index - 1}].edges entries must be objects.")
        if raw_nodes:
            node_ids = []
            for node_index, node in enumerate(raw_nodes, start=1):
                node_id = str(node.get("id") or "").strip()
                node_label = str(node.get("label") or "").strip()
                if not node_id or not node_label:
                    raise ValueError(
                        f"drawings[{index - 1}].nodes[{node_index - 1}] must provide non-empty id and label."
                    )
                node_ids.append(node_id)
            if len(node_ids) != len(set(node_ids)):
                raise ValueError(f"drawings[{index - 1}].nodes contains duplicate ids.")
            known_ids = set(node_ids)
            for edge_index, edge in enumerate(raw_edges):
                source_id = str(edge.get("from") or "").strip()
                target_id = str(edge.get("to") or "").strip()
                if source_id not in known_ids or target_id not in known_ids or source_id == target_id:
                    raise ValueError(
                        f"drawings[{index - 1}].edges[{edge_index}] must connect two distinct existing node ids."
                    )
        labels = item.get("node_labels")
        if labels is None:
            labels = [node.get("label", "") for node in raw_nodes]
        if figure_type == "flowchart" and (
            not isinstance(labels, list) or not labels or any(not str(label).strip() for label in labels)
        ):
            raise ValueError(
                f"drawings[{index - 1}] must provide non-empty node_labels or structured nodes with labels."
            )
        if figure_type == "source_image" and (raw_nodes or raw_edges):
            raise ValueError(f"drawings[{index - 1}] source_image entries must not include flowchart nodes or edges.")
        orientation = str(item.get("orientation", "horizontal")).lower()
        if orientation not in {"horizontal", "vertical"}:
            raise ValueError(f"drawings[{index - 1}].orientation must be horizontal or vertical.")
        result.append(DrawingSpec(
            number, caption, tuple(str(label) for label in (labels or [])),
            tuple(dict(node) for node in raw_nodes), tuple(dict(edge) for edge in raw_edges), orientation,
            figure_type, str(source_image) if source_image else None,
        ))
    numbers = [item.number for item in result]
    if numbers != list(range(1, len(result) + 1)):
        raise ValueError(f"Drawing numbers must be consecutive starting at 1: {numbers}")
    return result


def _formula_items(value: Any) -> tuple[list[str], list[str]]:
    if not isinstance(value, list):
        raise ValueError("formulas must be a JSON array.")
    latex_values: list[str] = []
    formula_ids: list[str] = []
    for index, item in enumerate(value, start=1):
        if isinstance(item, dict):
            latex = str(item.get("latex") or item.get("text") or "").strip()
            formula_id = str(item.get("id") or f"eq{index}").strip()
        else:
            latex = str(item or "").strip()
            formula_id = f"eq{index}"
        if not latex:
            raise ValueError(f"formulas[{index - 1}] must contain non-empty latex/text.")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", formula_id):
            raise ValueError(f"formulas[{index - 1}].id must be a simple identifier.")
        if formula_id in formula_ids:
            raise ValueError(f"Duplicate formula id: {formula_id}")
        latex_values.append(latex)
        formula_ids.append(formula_id)
    return latex_values, formula_ids


def _specification_sections(value: Any) -> dict[str, list[str]]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("specification must be a JSON object.")
    aliases = {
        "technical_field": ("technical_field", "技术领域"),
        "background": ("background", "背景技术"),
        "invention_content": ("invention_content", "发明内容"),
        "figure_descriptions": ("figure_descriptions", "附图说明"),
        "embodiments": ("embodiments", "具体实施方式"),
    }
    result: dict[str, list[str]] = {}
    for key, names in aliases.items():
        raw = next((value[name] for name in names if name in value), [])
        if isinstance(raw, dict):
            if key == "invention_content":
                values = []
                for subkey in ("problem", "solution", "beneficial_effects"):
                    values.extend(_items(raw.get(subkey, []), f"specification.{subkey}") if raw.get(subkey) else [])
            else:
                values = _items(raw.get("paragraphs", []), f"specification.{key}") if raw.get("paragraphs") else []
        elif isinstance(raw, str):
            values = [raw.strip()] if raw.strip() else []
        elif isinstance(raw, list):
            values = _items(raw, f"specification.{key}") if raw else []
        else:
            raise ValueError(f"specification.{key} must be text, an array, or an object.")
        result[key] = values
    return result


def compile_draft_json(draft_json: str | Path, output_dir: str | Path, *, allow_draft_markers: bool = False) -> dict[str, Any]:
    """Compile an Agent-authored draft without source parsing or network calls."""
    source = Path(draft_json).expanduser().resolve()
    raw = source.read_bytes()
    payload = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(payload, dict):
        raise ValueError("draft JSON root must be an object.")
    required = ("title", "claims", "abstract", "evidence_ledger")
    missing = [key for key in required if key not in payload]
    if "drawings" not in payload and "figures" not in payload:
        missing.append("figures or drawings")
    if "description_paragraphs" not in payload and "specification" not in payload:
        missing.append("description_paragraphs or specification")
    if missing:
        raise ValueError(f"draft JSON is missing required fields: {', '.join(missing)}")

    title = str(payload.get("title") or "").strip()
    abstract = str(payload.get("abstract") or "").strip()
    if not title or not abstract:
        raise ValueError("title and abstract must not be empty.")
    claims = _items(payload["claims"], "claims")
    if not claims:
        raise ValueError("claims must contain at least one claim.")
    paragraphs = _items(payload.get("description_paragraphs", []), "description_paragraphs")
    formulas, formula_ids = _formula_items(payload.get("formulas", []))
    specification_sections = _specification_sections(payload.get("specification"))
    evidence_ledger = payload["evidence_ledger"]
    if not isinstance(evidence_ledger, (list, dict)):
        raise ValueError("evidence_ledger must be a JSON array or object.")
    json.dumps(evidence_ledger, ensure_ascii=False)

    draft = PatentDraft(
        title=title,
        claims=claims,
        description_paragraphs=paragraphs,
        abstract=abstract,
        formulas=formulas,
        drawings=_drawings(
            payload.get("figures", payload.get("drawings")),
            base_dir=source.parent,
        ),
        limitations=[str(item) for item in payload.get("limitations", [])],
        specification_sections=specification_sections,
        formula_ids=formula_ids,
    )
    target = Path(output_dir).expanduser().resolve()
    target.mkdir(parents=True, exist_ok=True)
    (target / "draft.input.json").write_bytes(raw)
    ledger_path = target / "evidence-ledger.json"
    ledger_path.write_text(json.dumps(evidence_ledger, ensure_ascii=False, indent=2), encoding="utf-8")

    bundle = write_five_books(draft, target / "五书", validate=True, allow_draft_markers=allow_draft_markers)
    html_paths = export_ckeditor_html_fragments(draft, target / "ckeditor", list(bundle.figure_files))

    case_id = hashlib.sha256(raw).hexdigest()[:12]
    template = {
        "submission_id": f"draft-{case_id}",
        "urls": {"portal": ""},
        "invention_title": title,
        "ipc_codes": [],
        "applicants": [{
            "name": "TODO_REQUIRED：请填写申请人名称",
            "unified_social_credit_code": "TODO_REQUIRED：请填写统一社会信用代码或证件信息",
            "address": "TODO_REQUIRED：请填写申请人地址",
            "postal_code": "TODO_REQUIRED：请填写邮政编码"
        }],
        "inventors": [{
            "name": "TODO_REQUIRED：请填写发明人姓名",
            "id_number": "TODO_REQUIRED：请填写发明人证件号码"
        }],
        "contact": {
            "name": "TODO_REQUIRED：请填写联系人姓名",
            "phone": "TODO_REQUIRED：请填写联系人电话",
            "email": "TODO_REQUIRED：请填写联系人邮箱"
        },
        "fee_reduction": False,
        "five_doc_mode": "ckeditor",
        "ckeditor_content": {
            key: path.relative_to(target).as_posix() for key, path in html_paths.items()
        },
        "abstract_figure_number": draft.drawings[0].number,
        "drawings": [{
            "key": f"figure_{spec.number}",
            "path": (Path("五书") / "figures" / f"figure_{spec.number}.jpg").as_posix(),
            "black_and_white": True
        } for spec in draft.drawings],
        "evidence_ledger_path": "evidence-ledger.json",
        "human_review_required": True,
        "template_warnings": [
            "提交前必须替换所有 TODO_REQUIRED 申请人、发明人和联系人字段。",
            "请由专利代理师/申请人复核权利要求、说明书支持关系、IPC 分类及附图。"
        ]
    }
    template_path = target / "cnipa_submission.template.json"
    template_path.write_text(json.dumps(template, ensure_ascii=False, indent=2), encoding="utf-8")

    report = {
        "status": "COMPILED",
        "draft_json": str(source),
        "input_sha256": hashlib.sha256(raw).hexdigest(),
        "five_books": bundle.as_dict(),
        "ckeditor_html": {key: str(path) for key, path in html_paths.items()},
        "evidence_ledger": str(ledger_path),
        "cnipa_submission_template": str(template_path),
        "submission_id": template["submission_id"],
        "human_review_required": True
    }
    report_path = target / "compiler-report.json"
    report["compiler_report"] = str(report_path)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Convert a paper/SI plan or compile an Agent-authored structured patent draft.")
    parser.add_argument("--paper", help="Source paper; required unless --draft-json is supplied.")
    parser.add_argument("--si", action="append", default=[], help="Supporting Information file; repeatable.")
    parser.add_argument("--draft-json", help="Deterministic compiler input JSON (title, claims, description, formulas, drawings, evidence_ledger).")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument(
        "--allow-draft-markers", action="store_true",
        help="Downgrade [TO CONFIRM]/internal review markers to warnings; legal-unit and source-residue gates remain hard failures.",
    )
    parser.add_argument("--allow-offline-audit", action="store_true")
    parser.add_argument("--browser-search", action="store_true", default=None,
                        help="Use Playwright browser portals during prior-art search.")
    parser.add_argument("--browser-cdp-url", help="Attach to a logged-in Chromium/Edge CDP endpoint.")
    parser.add_argument("--browser-user-data-dir", help="Launch Chromium with this persistent profile.")
    parser.add_argument("--browser-headed", action="store_true", default=None,
                        help="Launch a visible browser instead of headless Chromium.")
    args = parser.parse_args(argv)

    if args.draft_json:
        if args.paper or args.si:
            parser.error("--draft-json cannot be combined with --paper or --si.")
        report = compile_draft_json(args.draft_json, args.output_dir, allow_draft_markers=args.allow_draft_markers)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    if not args.paper:
        parser.error("--paper is required unless --draft-json is supplied.")

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    plan = create_plan_from_files(
        args.paper, supporting_paths=args.si,
        output_path=output_dir / "专利撰写规划与避重方案.docx",
        allow_offline=args.allow_offline_audit, browser_search=args.browser_search,
        browser_cdp_url=args.browser_cdp_url, browser_user_data_dir=args.browser_user_data_dir,
        browser_headed=args.browser_headed,
    )
    (output_dir / "invention-plan.json").write_text(
        json.dumps(plan.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    draft = build_draft(plan)
    bundle = write_five_books(draft, output_dir / "五书")
    print(json.dumps({
        "audit_status": plan.audit_status,
        "five_books": bundle.as_dict(),
        "limitations": draft.limitations
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
