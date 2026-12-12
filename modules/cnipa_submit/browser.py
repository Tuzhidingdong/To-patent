"""Playwright browser attachment and persistent-profile helpers."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class BrowserSettings:
    cdp_endpoint: str | None = None
    user_data_dir: str | None = None
    browser_channel: str = "msedge"
    headless: bool = False


class BrowserSession:
    """Own a Playwright session while preserving externally managed CDP browsers."""

    def __init__(self, settings: BrowserSettings):
        if settings.cdp_endpoint and settings.user_data_dir:
            raise ValueError("Choose either --cdp-endpoint or --user-data-dir, not both.")
        self.settings = settings
        self.playwright: Any = None
        self.browser: Any = None
        self.context: Any = None
        self.page: Any = None
        self._owns_context = False

    def __enter__(self) -> "BrowserSession":
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError(
                "Playwright is not installed. Run: pip install -r requirements-cnipa-submit.txt "
                "and python -m playwright install chromium"
            ) from exc

        self.playwright = sync_playwright().start()
        chromium = self.playwright.chromium

        if self.settings.cdp_endpoint:
            self.browser = chromium.connect_over_cdp(self.settings.cdp_endpoint)
            if self.browser.contexts:
                self.context = self.browser.contexts[0]
            else:
                self.context = self.browser.new_context()
                self._owns_context = True
        else:
            if not self.settings.user_data_dir:
                raise ValueError("A persistent user_data_dir is required when CDP is not used.")
            profile = Path(self.settings.user_data_dir).expanduser().resolve()
            profile.mkdir(parents=True, exist_ok=True)
            launch_args: dict[str, Any] = {
                "user_data_dir": str(profile),
                "headless": self.settings.headless,
            }
            if self.settings.browser_channel != "chromium":
                launch_args["channel"] = self.settings.browser_channel
            self.context = chromium.launch_persistent_context(**launch_args)
            self._owns_context = True

        self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        try:
            if self._owns_context and self.context is not None:
                self.context.close()
        finally:
            if self.playwright is not None:
                self.playwright.stop()
