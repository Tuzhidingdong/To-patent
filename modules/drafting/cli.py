"""Paper-to-patent planning and deterministic structured-draft compilation."""
from __future__ import annotations

import argparse
import hashlib
import json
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


def _drawings(value: Any) -> list[DrawingSpec]:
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
        if not isinstance(labels, list) or not labels or any(not str(label).strip() for label in labels):
            raise ValueError(
                f"drawings[{index - 1}] must provide non-empty node_labels or structured nodes with labels."
            )
        orientation = str(item.get("orientation", "horizontal")).lower()
        if orientation not in {"horizontal", "vertical"}:
            raise ValueError(f"drawings[{index - 1}].orientation must be horizontal or vertical.")
        result.append(DrawingSpec(
            number, caption, tuple(str(label) for label in labels),
            tuple(dict(node) for node in raw_nodes), tuple(dict(edge) for edge in raw_edges), orientation
        ))
    numbers = [item.number for item in result]
    if numbers != list(range(1, len(result) + 1)):
        raise ValueError(f"Drawing numbers must be consecutive starting at 1: {numbers}")
    return result


def compile_draft_json(draft_json: str | Path, output_dir: str | Path) -> dict[str, Any]:
    """Compile an Agent-authored draft without source parsing or network calls."""
    source = Path(draft_json).expanduser().resolve()
    raw = source.read_bytes()
    payload = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(payload, dict):
        raise ValueError("draft JSON root must be an object.")
    required = ("title", "claims", "description_paragraphs", "abstract", "drawings", "evidence_ledger")
    missing = [key for key in required if key not in payload]
    if missing:
        raise ValueError(f"draft JSON is missing required fields: {', '.join(missing)}")

    title = str(payload.get("title") or "").strip()
    abstract = str(payload.get("abstract") or "").strip()
    if not title or not abstract:
        raise ValueError("title and abstract must not be empty.")
    claims = _items(payload["claims"], "claims")
    if not claims:
        raise ValueError("claims must contain at least one claim.")
    paragraphs = _items(payload["description_paragraphs"], "description_paragraphs")
    formulas = _items(payload.get("formulas", []), "formulas")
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
        drawings=_drawings(payload["drawings"]),
        limitations=[str(item) for item in payload.get("limitations", [])],
    )
    target = Path(output_dir).expanduser().resolve()
    target.mkdir(parents=True, exist_ok=True)
    (target / "draft.input.json").write_bytes(raw)
    ledger_path = target / "evidence-ledger.json"
    ledger_path.write_text(json.dumps(evidence_ledger, ensure_ascii=False, indent=2), encoding="utf-8")

    bundle = write_five_books(draft, target / "五书", validate=True)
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
        report = compile_draft_json(args.draft_json, args.output_dir)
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
