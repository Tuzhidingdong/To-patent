"""Command-line entry point for CNIPA draft submission automation."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from uuid import uuid4

from .browser import BrowserSession, BrowserSettings
from .config import load_submission_config
from .submit_workflow import CNIPASubmitWorkflow

MODULE_DIR = Path(__file__).resolve().parent


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cnipa-submit",
        description="Fill CNIPA's application form and save a draft with mandatory human handoff gates.",
    )
    parser.add_argument("--config", required=True, help="Local JSON filing data; contains no login credentials.")
    parser.add_argument(
        "--selectors",
        default=str(MODULE_DIR / "selectors" / "cnipa_real_selectors.json"),
        help="Production DOM selector profile. Use cnipa_selectors.json only for local CI simulation.",
    )
    parser.add_argument("--state", help="Checkpoint JSON path.")
    parser.add_argument(
        "--timeout-ms",
        type=int,
        default=int(os.environ.get("CNIPA_SUBMIT_TIMEOUT_MS", "20000")),
        help="Per-action portal wait timeout in milliseconds (env: CNIPA_SUBMIT_TIMEOUT_MS; default: 20000).",
    )
    parser.add_argument("--work-dir", default="artifacts/cnipa_submit", help="Screenshots and run artifacts directory.")
    parser.add_argument("--cdp-endpoint", help="Attach to an already logged-in Chrome/Edge via CDP.")
    parser.add_argument("--user-data-dir", help="Launch a persistent browser profile instead of CDP.")
    parser.add_argument("--browser-channel", choices=("msedge", "chrome", "chromium"), default="msedge")
    parser.add_argument("--headless", action="store_true", help="Headless persistent-profile launch; ignored for CDP.")
    parser.add_argument(
        "--live", action="store_true",
        help="Continue to manual finalization handoff after saving; never clicks formal submit or payment.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cdp_endpoint and args.user_data_dir:
        raise SystemExit("Use only one of --cdp-endpoint or --user-data-dir.")
    if args.timeout_ms <= 0:
        raise SystemExit("--timeout-ms must be a positive integer.")
    config = load_submission_config(args.config)
    config.setdefault("submission_id", uuid4().hex[:12])
    work_dir = Path(args.work_dir).expanduser().resolve()
    state_path = Path(args.state).expanduser().resolve() if args.state else (
        work_dir / f"{config['submission_id']}.state.json"
    )
    default_profile = Path.home() / ".cnipa_submit" / "browser-profile"
    settings = BrowserSettings(
        cdp_endpoint=args.cdp_endpoint,
        user_data_dir=args.user_data_dir or (None if args.cdp_endpoint else str(default_profile)),
        browser_channel=args.browser_channel,
        headless=args.headless,
    )
    with BrowserSession(settings) as browser:
        workflow = CNIPASubmitWorkflow(
            browser.page, config, args.selectors, state_path, work_dir,
            dry_run=not args.live, timeout_ms=args.timeout_ms,
        )
        result = workflow.run()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
