#!/usr/bin/env python3
"""Top-level CLI router for the To-patent workflow."""

from __future__ import annotations

import argparse
import importlib
import sys
from collections.abc import Sequence
from typing import Any

MODES = {
    "draft": "modules.drafting.cli",
    "revise": "modules.revision.cli",
    "audit": "modules.global_audit.cli",
    "submit": "modules.cnipa_submit.cli",
}


def build_parser() -> argparse.ArgumentParser:
    """Build the parent parser without consuming child-module help/options."""
    parser = argparse.ArgumentParser(
        prog="to_patent.py",
        description="Route paper drafting, patent revision, independent audit, or CNIPA draft submission.",
        add_help=False,
    )
    parser.add_argument("--mode", required=True, choices=tuple(MODES), help="Workflow mode")
    parser.add_argument("--version", action="version", version="to-patent 0.3.0")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    tokens = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()

    # Root help is shown only when no mode is selected. Child --help is forwarded.
    has_mode = "--mode" in tokens or any(token.startswith("--mode=") for token in tokens)
    if not has_mode and ("-h" in tokens or "--help" in tokens):
        parser.print_help()
        return 0

    args, forwarded = parser.parse_known_args(tokens)
    if forwarded and forwarded[0] == "--":
        forwarded = forwarded[1:]

    child = importlib.import_module(MODES[args.mode])
    child_main: Any = getattr(child, "main", None)
    if not callable(child_main):
        raise RuntimeError(f"CLI module {MODES[args.mode]} does not expose main().")
    result = child_main(forwarded)
    return int(result or 0)


if __name__ == "__main__":
    raise SystemExit(main())
