"""Resumable, human-supervised CNIPA patent application draft workflow.

This module intentionally has no code path that clicks the formal-submit or payment
controls. Those actions remain in the applicant's hands.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from .state import SubmissionState


class HumanInterventionRequired(RuntimeError):
    """Raised when a human gate cannot be completed in the current process."""


HitlHandler = Callable[[str, str, str], None]


class CNIPASubmitWorkflow:
    def __init__(
        self,
        page: Any,
        config: dict[str, Any],
        selectors_path: str | Path,
        state_path: str | Path,
        work_dir: str | Path,
        *,
        dry_run: bool = True,
        hitl_handler: HitlHandler | None = None,
        timeout_ms: int = 8000,
    ):
        self.page = page
        self.config = config
        self.selectors_path = Path(selectors_path)
        self.state_path = Path(state_path)
        self.work_dir = Path(work_dir)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.dry_run = dry_run
        self.hitl_handler = hitl_handler or self._terminal_hitl_handler
        self.timeout_ms = timeout_ms
        self.selectors = json.loads(self.selectors_path.read_text(encoding="utf-8"))
        submission_id = str(config.get("submission_id") or "default")
        self.state = SubmissionState.load_or_create(self.state_path, submission_id)

    def run(self) -> dict[str, Any]:
        if self.state.pending_hitl:
            self._pause_for_human(
                self.state.pending_hitl,
                "上次运行中断在人工接管点，请先完成页面上的人工操作。",
            )
        if self.state.has_step("awaiting_human_finalization"):
            return self._result("awaiting_human_finalization")

        self._handle_login_gate()
        self._open_application()
        self._handle_nonfinal_human_gates()
        self._fill_application_fields()
        self._handle_nonfinal_human_gates()
        self._upload_five_documents()
        self._handle_nonfinal_human_gates()
        self._upload_drawings()
        self._handle_nonfinal_human_gates()
        self._run_preflight()
        self._handle_nonfinal_human_gates()
        self._save_draft()
        self._handle_nonfinal_human_gates()
        self._screenshot("draft-saved")

        if self.dry_run:
            return self._result("draft_saved_dry_run")

        self._handle_optional_human_gates()
        if self._is_visible("hitl.final_submit"):
            self._pause_for_human(
                "final_submission",
                "最终正式提交/缴费确认：请本人核对全部内容并自行决定是否操作。程序不会点击正式提交或缴费。",
            )
            self.state.mark_step("awaiting_human_finalization", self.state_path)
            return self._result("awaiting_human_finalization")

        return self._result("draft_saved_manual_review_required")

    def _result(self, status: str) -> dict[str, Any]:
        return {
            "submission_id": self.state.submission_id,
            "status": status,
            "current_step": self.state.current_step,
            "preflight_result": self.state.preflight_result,
            "state_file": str(self.state_path),
            "screenshots": list(self.state.screenshots),
            "dry_run": self.dry_run,
        }

    def _selector(self, key: str) -> str:
        value: Any = self.selectors
        for part in key.split("."):
            if not isinstance(value, dict) or part not in value:
                raise KeyError(f"Missing selector key in cnipa_selectors.json: {key}")
            value = value[part]
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Selector {key} must be a non-empty CSS selector string.")
        return value

    def _locator(self, key: str) -> Any:
        return self.page.locator(self._selector(key))

    def _is_visible(self, key: str) -> bool:
        locator = self._locator(key)
        return locator.count() > 0 and locator.first.is_visible()

    def _wait_visible(self, key: str) -> None:
        self._locator(key).first.wait_for(state="visible", timeout=self.timeout_ms)

    def _click(self, key: str) -> None:
        locator = self._locator(key).first
        locator.wait_for(state="visible", timeout=self.timeout_ms)
        locator.click()

    def _fill(self, key: str, value: Any, index: int = 0) -> None:
        if value is None:
            return
        locator = self._locator(key).nth(index)
        locator.wait_for(state="visible", timeout=self.timeout_ms)
        locator.fill(str(value))

    def _screenshot(self, label: str) -> str:
        safe_label = "".join(char if char.isalnum() or char in "-_" else "_" for char in label)
        path = self.work_dir / f"{self.state.submission_id}-{safe_label}.png"
        self.page.screenshot(path=str(path), full_page=True)
        self.state.add_screenshot(str(path.resolve()), self.state_path)
        return str(path.resolve())

    @staticmethod
    def _terminal_hitl_handler(checkpoint: str, message: str, screenshot: str) -> None:
        print(f"\n[需要人工接管] {checkpoint}\n{message}\n截图：{screenshot}")
        try:
            input("请在浏览器中完成操作；完成后按回车继续（Ctrl+C 可中止并保留断点）...")
        except EOFError as exc:
            raise HumanInterventionRequired(
                f"Human checkpoint {checkpoint!r} is pending. Re-run interactively to resume."
            ) from exc

    def _pause_for_human(self, checkpoint: str, message: str) -> None:
        self.state.begin_hitl(checkpoint, self.state_path)
        screenshot = self._screenshot(f"hitl-{checkpoint}")
        print(f"[HITL] {checkpoint}: {message}")
        self.hitl_handler(checkpoint, message, screenshot)
        self.state.finish_hitl(checkpoint, self.state_path)

    def _handle_login_gate(self) -> None:
        if self._is_visible("hitl.login_required"):
            self._pause_for_human(
                "login_identity_verification",
                "请本人完成登录、实名认证、人脸识别及短信/滑块验证；程序不会尝试识别或绕过验证。",
            )
            if self._is_visible("hitl.login_required"):
                raise HumanInterventionRequired(
                    "Login gate is still visible after manual handoff; state was saved for resume."
                )
        if not self.state.has_step("authenticated"):
            self.state.mark_step("authenticated", self.state_path)

    def _open_application(self) -> None:
        if self.state.has_step("application_opened"):
            if self._is_visible("application.application_form"):
                return
            if self._is_visible("application.resume_draft"):
                self._click("application.resume_draft")
                self._wait_visible("application.application_form")
                return
            raise HumanInterventionRequired(
                "Checkpoint says the application form was opened, but the current tab is not on it. "
                "Open the saved application draft in the portal and rerun to resume."
            )

        portal_url = self.config.get("urls", {}).get("portal")
        if portal_url and self.page.url in {"about:blank", ""}:
            self.page.goto(portal_url, wait_until="domcontentloaded")
        if self._is_visible("hitl.login_required"):
            self._handle_login_gate()
        self._click("application.new_application")
        self._wait_visible("application.application_form")
        self.state.mark_step("application_opened", self.state_path)

    def _fill_group(
        self,
        group_name: str,
        records: list[dict[str, Any]],
        add_button_key: str,
    ) -> None:
        field_selectors = self.selectors[group_name]
        for index, record in enumerate(records):
            for field_name, value in record.items():
                if value is None:
                    continue
                selector = field_selectors.get(field_name)
                if selector is None:
                    raise KeyError(
                        f"Missing external selector for {group_name}.{field_name}; "
                        "refusing to silently omit applicant/inventor data."
                    )
                locator = self.page.locator(selector)
                while locator.count() <= index:
                    self._click(add_button_key)
                item = locator.nth(index)
                item.wait_for(state="visible", timeout=self.timeout_ms)
                item.fill(str(value))

    def _fill_application_fields(self) -> None:
        if self.state.has_step("fields_filled"):
            return
        title = self.config["invention_title"]
        ipc_codes = self.config["ipc_codes"]
        if isinstance(ipc_codes, list):
            ipc_codes = "; ".join(str(code) for code in ipc_codes)
        self._fill("application.fields.invention_title", title)
        self._fill("application.fields.ipc_codes", ipc_codes)
        self._fill_group("applicant_fields", self.config["applicants"], "application.add_applicant")
        self._fill_group("inventor_fields", self.config["inventors"], "application.add_inventor")
        self.state.mark_step("fields_filled", self.state_path)

    def _upload_five_documents(self) -> None:
        mapping = self.selectors["uploads"]["five_documents"]
        for key, path in self.config["five_documents"].items():
            if key in self.state.uploaded_documents:
                continue
            if key not in mapping:
                raise KeyError(f"No external upload selector configured for five_documents.{key}")
            self.page.locator(mapping[key]).set_input_files(path)
            self.state.mark_uploaded("uploaded_documents", key, self.state_path)
        required = {"request", "description", "claims", "abstract", "abstract_drawing"}
        if not required.issubset(set(self.state.uploaded_documents)):
            raise RuntimeError("Five-document upload is incomplete; checkpoint retained.")
        self.state.mark_step("five_documents_uploaded", self.state_path)

    def _upload_drawings(self) -> None:
        for drawing in self.config.get("drawings", []):
            key = drawing["key"]
            if key in self.state.uploaded_drawings:
                continue
            selector = self.selectors["uploads"]["drawings"]
            self.page.locator(selector).set_input_files(drawing["path"])
            self.state.mark_uploaded("uploaded_drawings", key, self.state_path)
        self.state.mark_step("drawings_uploaded", self.state_path)

    def _run_preflight(self) -> None:
        if self.state.has_step("preflight_completed"):
            return
        self._click("application.preflight_button")
        result_locator = self._locator("application.preflight_results").first
        result_locator.wait_for(state="visible", timeout=self.timeout_ms)
        self.state.preflight_result = result_locator.inner_text().strip()
        self.state.mark_step("preflight_completed", self.state_path)

    def _save_draft(self) -> None:
        if self.state.has_step("draft_saved"):
            return
        self._click("application.save_draft")
        self._wait_visible("application.draft_saved")
        self.state.mark_step("draft_saved", self.state_path)

    def _handle_nonfinal_human_gates(self) -> None:
        self._handle_login_gate()
        self._handle_optional_human_gates()

    def _handle_optional_human_gates(self) -> None:
        for key, checkpoint, message in (
            (
                "hitl.fee_reduction",
                "fee_reduction_and_seal_review",
                "请人工确认费减资格，并核对需要提交的签章/证明文件。",
            ),
            (
                "hitl.electronic_signature",
                "electronic_signature_or_ukey",
                "请本人完成电子签名或数字证书/UKey确认；程序不会操作证书。",
            ),
        ):
            if self._is_visible(key) and checkpoint not in self.state.hitl_acknowledgements:
                self._pause_for_human(checkpoint, message)
