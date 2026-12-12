"""Resumable, human-supervised CNIPA browser workflow.

The workflow saves drafts only. It never clicks the formal-submit or payment controls.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from .state import SubmissionState


class HumanInterventionRequired(RuntimeError):
    """Raised when a manual checkpoint cannot be completed in the current process."""


class CNIPAValidationError(RuntimeError):
    """Raised when the portal's preview reports one or more validation errors."""


HitlHandler = Callable[[str, str, str], None]
TAB_NAMES = ("claims", "description", "drawings", "abstract")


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
        if self.selectors.get("_production_ready") is False:
            missing = self.selectors.get("_missing_observed_values", [])
            raise ValueError(
                "Production CNIPA selector profile is incomplete; refusing to operate. "
                "Missing observed selectors: " + "; ".join(missing)
            )
        self.five_doc_mode = str(config.get("five_doc_mode", "ckeditor")).lower()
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
            "abstract_figure_number": self.config.get("abstract_figure_number"),
            "five_doc_mode": self.five_doc_mode,
            "state_file": str(self.state_path),
            "screenshots": list(self.state.screenshots),
            "dry_run": self.dry_run,
        }

    def _selector(self, key: str) -> str:
        value: Any = self.selectors
        for part in key.split("."):
            if not isinstance(value, dict) or part not in value:
                raise KeyError(f"Missing selector key in CNIPA selector profile: {key}")
            value = value[part]
        if isinstance(value, dict):
            value = value.get("selector")
        if not isinstance(value, str) or not value.strip():
            raise KeyError(
                f"Selector {key} is not configured. The production DOM profile deliberately "
                "fails closed rather than guessing a field/button selector."
            )
        return value

    def _optional_selector(self, key: str) -> str | None:
        try:
            return self._selector(key)
        except KeyError:
            return None

    def _locator(self, key: str) -> Any:
        return self.page.locator(self._selector(key))

    def _is_visible(self, key: str) -> bool:
        selector = self._optional_selector(key)
        if not selector:
            return False
        locator = self.page.locator(selector)
        return locator.count() > 0 and locator.first.is_visible()

    def _wait_visible(self, key: str) -> None:
        self._locator(key).first.wait_for(state="visible", timeout=self.timeout_ms)

    def _click(self, key: str) -> None:
        locator = self._locator(key).first
        locator.wait_for(state="visible", timeout=self.timeout_ms)
        locator.click()

    def _click_text(self, container_key: str, text: str) -> None:
        container = self._locator(container_key).first
        container.wait_for(state="visible", timeout=self.timeout_ms)
        target = container.get_by_text(text, exact=True)
        if target.count() == 0:
            target = container.locator("button").filter(has_text=text)
        if target.count() == 0:
            raise RuntimeError(f"Could not find exact action text {text!r} in {container_key}.")
        target.first.click()

    def _fill(self, key: str, value: Any, index: int = 0) -> None:
        if value is None:
            return
        locator = self._locator(key).nth(index)
        locator.wait_for(state="visible", timeout=self.timeout_ms)
        locator.fill(str(value))

    def _ensure_card_open(self, group_name: str) -> None:
        selector = self._optional_selector(f"application.groups.{group_name}")
        if not selector:
            return
        card = self.page.locator(selector).first
        if card.count() == 0:
            raise RuntimeError(f"Expected ElementUI collapse card {group_name!r} was not found.")
        header = card.locator(".el-collapse-item__header, .collapse-card__header, [data-card-header]")
        if header.count():
            expanded = header.first.get_attribute("aria-expanded")
            if expanded == "false":
                header.first.click()

    def _click_add_record(self, add_button_key: str, fallback_container: str, fallback_text: str) -> None:
        selector = self._optional_selector(add_button_key)
        if selector:
            self._click(add_button_key)
            return
        self._click_text(fallback_container, fallback_text)

    def _fill_group(
        self,
        group_name: str,
        records: list[dict[str, Any]],
        add_button_key: str,
        *,
        card_name: str | None = None,
        fallback_add_container: str | None = None,
        fallback_add_text: str | None = None,
    ) -> None:
        if card_name:
            self._ensure_card_open(card_name)
        field_selectors = self.selectors.get(group_name, {})
        if not isinstance(field_selectors, dict):
            raise ValueError(f"Selector group {group_name!r} must be a mapping.")
        for index, record in enumerate(records):
            for field_name, value in record.items():
                if value is None or value == "":
                    continue
                selector = field_selectors.get(field_name)
                if not isinstance(selector, str) or not selector.strip():
                    raise KeyError(
                        f"Missing selector for {group_name}.{field_name}; "
                        "refusing to silently omit applicant/inventor data."
                    )
                locator = self.page.locator(selector)
                while locator.count() <= index:
                    if fallback_add_container and fallback_add_text:
                        self._click_add_record(add_button_key, fallback_add_container, fallback_add_text)
                    else:
                        self._click(add_button_key)
                item = locator.nth(index)
                item.wait_for(state="visible", timeout=self.timeout_ms)
                item.fill(str(value))

    def _apply_fee_reduction(self) -> None:
        if not self.config.get("fee_reduction", False):
            return
        if not self.state.has_step("applicants_filled"):
            raise RuntimeError("Fee-reduction selection is blocked until all applicants have been added.")
        checkbox = self._locator("application.fee_reduction_checkbox").first
        checkbox.wait_for(state="visible", timeout=self.timeout_ms)
        if not checkbox.is_checked():
            checkbox.check()
        if not checkbox.is_checked():
            raise RuntimeError("Fee-reduction checkbox did not become checked.")
        self.state.mark_step("fee_reduction_selected", self.state_path)

    def _fill_application_fields(self) -> None:
        if self.state.has_step("fields_filled"):
            return
        self._ensure_card_open("fmmc")
        self._fill("application.fields.invention_title", self.config["invention_title"])
        ipc_codes = self.config["ipc_codes"]
        if isinstance(ipc_codes, list):
            ipc_codes = "; ".join(str(code) for code in ipc_codes)
        self._fill("application.fields.ipc_codes", ipc_codes)

        # Mandatory ordering: finish all applicant rows before fee-reduction checkbox selection.
        if not self.state.has_step("applicants_filled"):
            self._fill_group(
                "applicant_fields",
                self.config["applicants"],
                "application.add_applicant",
                card_name="sqr",
                fallback_add_container="application.groups.sqr",
                fallback_add_text="新增申请人",
            )
            self.state.mark_step("applicants_filled", self.state_path)
        self._apply_fee_reduction()

        self._fill_group(
            "inventor_fields",
            self.config["inventors"],
            "application.add_inventor",
            card_name="fmr",
        )
        contact = self.config.get("contact")
        if contact:
            self._fill_group(
                "contact_fields",
                [contact],
                "application.add_contact",
                card_name="lxr",
            )
        self._ensure_card_open("zyfy")
        abstract_number = self.config.get("abstract_figure_number")
        if abstract_number is not None:
            self._fill("application.abstract_figure_number", abstract_number)
        self.state.mark_step("fields_filled", self.state_path)

    def _ckeditor_html(self, tab_name: str) -> str:
        content = self.config.get("ckeditor_content", {})
        value = content.get(tab_name) if isinstance(content, dict) else None
        if isinstance(value, dict):
            value = value.get("html")
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"ckeditor_content.{tab_name} is required in ckeditor mode.")
        return value

    def _fill_ckeditor_mode(self) -> None:
        for tab_name in TAB_NAMES:
            state_key = f"ckeditor_{tab_name}"
            if self.state.has_step(state_key):
                continue
            self._click(f"application.tabs.{tab_name}")
            editor = self._locator("application.ckeditor_editor")
            visible = [editor.nth(i) for i in range(editor.count()) if editor.nth(i).is_visible()]
            if not visible:
                raise RuntimeError(
                    f"CKEditor tab {tab_name!r} opened but no visible .ck-content.editor1 element exists."
                )
            html_content = self._ckeditor_html(tab_name)
            visible[0].evaluate(
                """(element, html) => {
                    element.innerHTML = html;
                    element.dispatchEvent(new InputEvent('input', {
                        bubbles: true, inputType: 'insertText', data: null
                    }));
                    element.dispatchEvent(new Event('change', { bubbles: true }));
                }""",
                html_content,
            )
            self.state.mark_uploaded("uploaded_documents", tab_name, self.state_path)
            self.state.mark_step(state_key, self.state_path)
        self.state.mark_step("five_documents_uploaded", self.state_path, mode="ckeditor")

    def _upload_five_documents(self) -> None:
        if self.state.has_step("five_documents_uploaded"):
            return
        if self.five_doc_mode == "ckeditor":
            self._fill_ckeditor_mode()
            return
        if self.five_doc_mode == "zip_upload":
            zip_path = self.config["five_doc_zip"]
            self._locator("application.zip_upload").set_input_files(zip_path)
            self.state.mark_uploaded("uploaded_documents", "five_doc_zip", self.state_path)
            self.state.mark_step("five_documents_uploaded", self.state_path, mode="zip_upload")
            return
        raise ValueError(f"Unsupported five_doc_mode: {self.five_doc_mode}")

    def _upload_drawings(self) -> None:
        drawings = self.config.get("drawings", [])
        if not drawings:
            self.state.mark_step("drawings_uploaded", self.state_path)
            return
        if self.five_doc_mode == "zip_upload" and not self.config.get("upload_drawings_separately", False):
            for drawing in drawings:
                self.state.mark_uploaded("uploaded_drawings", drawing["key"], self.state_path)
            self.state.mark_step("drawings_uploaded", self.state_path, included_in_zip=True)
            return
        selector = self._optional_selector("application.drawings_upload")
        if not selector:
            # In CKEditor mode the Drawings tab may carry embedded image data URIs.
            if self.five_doc_mode == "ckeditor":
                for drawing in drawings:
                    self.state.mark_uploaded("uploaded_drawings", drawing["key"], self.state_path)
                self.state.mark_step("drawings_uploaded", self.state_path, embedded_or_ckeditor=True)
                return
            raise KeyError("Missing application.drawings_upload selector.")
        pending = [d for d in drawings if d["key"] not in self.state.uploaded_drawings]
        if pending:
            self.page.locator(selector).set_input_files([d["path"] for d in pending])
            for drawing in pending:
                self.state.mark_uploaded("uploaded_drawings", drawing["key"], self.state_path)
        self.state.mark_step("drawings_uploaded", self.state_path)

    def _read_preview_errors(self) -> list[str]:
        messages: list[str] = []
        for key in ("application.error_message", "application.form_item_error"):
            selector = self._optional_selector(key)
            if not selector:
                continue
            locator = self.page.locator(selector)
            for index in range(locator.count()):
                item = locator.nth(index)
                if item.is_visible():
                    value = item.inner_text().strip()
                    if value and value not in messages:
                        messages.append(value)
        return messages

    def _run_preflight(self) -> None:
        if self.state.has_step("preflight_completed"):
            return
        self._click_text("application.save_container", "预 览")
        self.page.wait_for_timeout(250)
        errors = self._read_preview_errors()
        if errors:
            self.state.preflight_result = "；".join(errors)
            self.state.mark_step("preflight_failed", self.state_path, errors=errors)
            raise CNIPAValidationError("CNIPA preview validation failed: " + "；".join(errors))
        self.state.preflight_result = "已点击预览；未发现 .el-message--error 或 .el-form-item__error。"
        self.state.mark_step("preflight_completed", self.state_path)

    def _save_draft(self) -> None:
        if self.state.has_step("draft_saved"):
            return
        self._click_text("application.save_container", "保 存")
        dialog = self._locator("application.save_dialog").first
        dialog.wait_for(state="visible", timeout=self.timeout_ms)
        no_refresh_text = self.selectors.get("application", {}).get("save_no_refresh_text", "保存不刷新")
        no_refresh = dialog.get_by_text(no_refresh_text, exact=True)
        if no_refresh.count() == 0:
            raise RuntimeError("Save dialog does not expose the expected '保存不刷新' option.")
        no_refresh.first.click()
        confirm_text = self.selectors.get("application", {}).get("save_dialog_confirm_text", "确定")
        confirm = dialog.get_by_text(confirm_text, exact=True)
        if confirm.count() == 0:
            confirm = dialog.locator("button").filter(has_text=confirm_text)
        if confirm.count() == 0:
            raise RuntimeError("Save confirmation dialog has no configured confirmation action.")
        confirm.first.click()
        dialog.wait_for(state="hidden", timeout=self.timeout_ms)
        saved_selector = self._optional_selector("application.draft_saved")
        if saved_selector:
            self._wait_visible("application.draft_saved")
        self.state.mark_step("draft_saved", self.state_path, save_mode=no_refresh_text)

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
