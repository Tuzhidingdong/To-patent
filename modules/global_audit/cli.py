"""Command-line entry point for a single independent global patent audit."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

from .models import TechnicalProposal
from .runner import run_global_audit
from .searchers import build_default_adapters
from .searchers.browser_search import BrowserSearchConfig


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="to-patent-global-audit",
        description="Search public patent sources and generate an independent AuditReport.",
    )
    parser.add_argument("--input", required=True, help="UTF-8 JSON technical disclosure")
    parser.add_argument("--output", default="audit-output", help="Directory for JSON and Markdown reports")
    parser.add_argument("--timeout", type=float, default=60.0, help="Global search deadline in seconds")
    parser.add_argument("--max-results", type=int, default=25, help="Maximum documents per provider")
    parser.add_argument(
        "--browser-search", action="store_true",
        help="Use Playwright for Google Patents, WIPO, USPTO PPUBS and CNIPA PSS",
    )
    parser.add_argument("--browser-cdp-url", help="Attach to an existing logged-in Chromium/Edge CDP endpoint")
    parser.add_argument("--browser-user-data-dir", help="Use a persistent Chromium user profile")
    parser.add_argument("--browser-headed", action="store_true", help="Launch visible Chromium")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    input_path = Path(args.input)
    try:
        payload = json.loads(input_path.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and "proposal" in payload:
            payload = payload["proposal"]
        if not isinstance(payload, dict):
            raise ValueError("input JSON must be an object representing TechnicalProposal")
        proposal = TechnicalProposal(**payload)

        adapters = None
        if args.browser_search:
            config = BrowserSearchConfig.from_environment()
            overrides = {}
            if args.browser_cdp_url:
                overrides["cdp_url"] = args.browser_cdp_url
            if args.browser_user_data_dir:
                overrides["user_data_dir"] = args.browser_user_data_dir
            if args.browser_headed:
                overrides["headless"] = False
            if overrides:
                config = replace(config, **overrides)
            adapters = build_default_adapters(browser_search=True, browser_config=config)

        report = run_global_audit(
            proposal,
            adapters=adapters,
            timeout_seconds=args.timeout,
            max_results_per_provider=args.max_results,
            output_dir=args.output,
        )
        print(report.to_json())
        print(f"\nReports written to: {Path(args.output).resolve()}")
        return 0
    except Exception as exc:
        print(f"global audit failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
