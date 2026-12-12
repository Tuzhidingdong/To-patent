"""Command line entry point for paper/SI to patent five-book drafting."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from collections.abc import Sequence

from .planner import create_plan_from_files
from .writer import build_draft, write_five_books


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Convert a scientific paper and SI into patent five books.")
    parser.add_argument("--paper", required=True)
    parser.add_argument("--si", action="append", default=[], help="Supporting Information file; repeatable.")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--allow-offline-audit", action="store_true")
    parser.add_argument(
        "--browser-search", action="store_true", default=None,
        help="Use Playwright browser portals during prior-art search.",
    )
    parser.add_argument("--browser-cdp-url", help="Attach to a logged-in Chromium/Edge CDP endpoint.")
    parser.add_argument("--browser-user-data-dir", help="Launch Chromium with this persistent profile.")
    parser.add_argument(
        "--browser-headed", action="store_true", default=None,
        help="Launch a visible browser instead of headless Chromium.",
    )
    args = parser.parse_args(argv)

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    plan = create_plan_from_files(
        args.paper,
        supporting_paths=args.si,
        output_path=output_dir / "专利撰写规划与避重方案.docx",
        allow_offline=args.allow_offline_audit,
        browser_search=args.browser_search,
        browser_cdp_url=args.browser_cdp_url,
        browser_user_data_dir=args.browser_user_data_dir,
        browser_headed=args.browser_headed,
    )
    (output_dir / "invention-plan.json").write_text(
        json.dumps(plan.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    draft = build_draft(plan)
    bundle = write_five_books(draft, output_dir / "五书")
    print(json.dumps({
        "audit_status": plan.audit_status,
        "five_books": bundle.as_dict(),
        "limitations": draft.limitations,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
