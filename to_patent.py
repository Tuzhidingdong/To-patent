#!/usr/bin/env python3
"""Minimal command-line router for the To-patent workflow."""

from __future__ import annotations

import argparse

MODES = {
    "draft": ("modules.drafting", "专利材料起草模块已就绪"),
    "revise": ("modules.revision", "专利稿修订模块已就绪"),
    "audit": ("modules.global_audit", "独立审查模块已就绪"),
    "submit": ("modules.cnipa_submit", "国知局提交状态模块已就绪；电子提交仍须人工确认"),
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", required=True, choices=tuple(MODES), help="Workflow mode")
    parser.add_argument("--version", action="version", version="to-patent 0.1.0")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    module, message = MODES[args.mode]
    print(f"[{args.mode}] {message}（入口：{module}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
