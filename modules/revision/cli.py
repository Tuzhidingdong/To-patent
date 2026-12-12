"""Command line interface for auditable DOCX revisions."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from collections.abc import Sequence

from .engine import revise_docx
from .models import RevisionEdit


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Loss-preserving, audited patent DOCX revision.")
    parser.add_argument("--source", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--edits-json", required=True, help="JSON array of before/after/reason edits.")
    parser.add_argument(
        "--browser-search", action="store_true", default=None,
        help="Use Playwright browser portals during incremental patent search.",
    )
    parser.add_argument("--browser-cdp-url", help="Attach to a logged-in Chromium/Edge CDP endpoint.")
    parser.add_argument("--browser-user-data-dir", help="Launch Chromium with this persistent profile.")
    parser.add_argument(
        "--browser-headed", action="store_true", default=None,
        help="Launch a visible browser instead of headless Chromium.",
    )
    args = parser.parse_args(argv)

    payload = json.loads(Path(args.edits_json).read_text(encoding="utf-8"))
    edits = [RevisionEdit(**item) for item in payload]
    result = revise_docx(
        args.source,
        args.output,
        edits,
        browser_search=args.browser_search,
        browser_cdp_url=args.browser_cdp_url,
        browser_user_data_dir=args.browser_user_data_dir,
        browser_headed=args.browser_headed,
    )
    print(json.dumps({
        "output": str(result.output_path),
        "revision_log": str(result.log_path),
        "status": result.revision_log.status,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
