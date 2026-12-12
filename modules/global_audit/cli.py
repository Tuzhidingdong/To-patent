"""Command-line entry point for a single independent global patent audit."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .models import TechnicalProposal
from .runner import run_global_audit


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="to-patent-global-audit",
        description="Search public patent sources and generate an independent AuditReport.",
    )
    parser.add_argument("--input", required=True, help="UTF-8 JSON technical disclosure")
    parser.add_argument("--output", default="audit-output", help="Directory for JSON and Markdown reports")
    parser.add_argument("--timeout", type=float, default=60.0, help="Global search deadline in seconds")
    parser.add_argument("--max-results", type=int, default=25, help="Maximum documents per provider")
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
        report = run_global_audit(
            proposal,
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
