"""Resumable, human-supervised CNIPA browser workflow.

The workflow saves drafts only. It never clicks the formal-submit or payment controls.
"""
from __future__ import annotations

import base64
import json
import re
import time
from pathlib import Path
from typing import Any, Callable

from .config import DEFAULT_APPLICANT_FIELD_SPECS, DEFAULT_INVENTOR_FIELD_SPECS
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
        timeout_ms: int = 20_000,
    ):
        self.page = page
        self.config = config
        self.selectors_path = Path(selectors_path).expanduser()
        self.state_path = Path(state_path)
        self.work_dir = Path(work_dir)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.dry_run = dry_run
        self.hitl_handler = hitl_handler or self._terminal_hitl_handler
        self.timeout_ms = timeout_ms
        raw_selectors = json.loads(self.selectors_path.read_text(encoding="utf-8"))
        self.selectors = self._normalize_selector_profile(raw_selectors)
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
        preview_before_save = bool(
            self._profile_value(
                "application.preview_before_save",
                default=self.config.get("preview_before_save", False),
            )
        )
        if preview_before_save:
            self._run_preflight()
            self._handle_nonfinal_human_gates()
            self._save_draft()
        else:
            # CNIPA's preview route may replace the application SPA and detach its footer.
            # Saving first preserves the draft even when preview navigates to /gjsq/yulan.
            self._save_draft()
            self._handle_nonfinal_human_gates()
            self._run_preflight()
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

    @staticmethod
    def _normalize_selector_profile(profile: Any) -> dict[str, Any]:
        """Accept the flat runtime map and common wrapped Exec-Agent-B JSON exports."""
        if not isinstance(profile, dict):
            raise ValueError("CNIPA selector JSON must contain an object.")
        normalized = dict(profile)
        for wrapper in ("selectors", "selector_map", "cnipa_selectors", "data"):
            nested = normalized.get(wrapper)
            if isinstance(nested, dict):
                normalized = {**normalized, **nested}
        aliases = {
            "applicant_fields": ("applicantFields", "applicant", "applicantInfo"),
            "inventor_fields": ("inventorFields", "inventor", "inventorInfo"),
            "contact_fields": ("contactFields", "contact", "contactInfo"),
        }
        if "application" not in normalized and isinstance(normalized.get("apply"), dict):
            normalized["application"] = normalized["apply"]
        application = normalized.get("application")
        if isinstance(application, dict):
            application = dict(application)
            if "modal_forms" not in application and isinstance(application.get("modalForms"), dict):
                application["modal_forms"] = application["modalForms"]
            normalized["application"] = application
        for canonical, keys in aliases.items():
            if canonical in normalized:
                continue
            for alias in keys:
                candidate = normalized.get(alias)
                if isinstance(candidate, dict):
                    if isinstance(candidate.get("fields"), dict):
                        normalized[f"_{canonical.removesuffix('_fields')}_config"] = candidate
                        normalized[canonical] = candidate["fields"]
                    else:
                        normalized[canonical] = candidate
                    break
        return normalized

    def _profile_value(self, *paths: str, default: Any = None) -> Any:
        for path in paths:
            value: Any = self.selectors
            found = True
            for part in path.split("."):
                if not isinstance(value, dict) or part not in value:
                    found = False
                    break
                value = value[part]
            if found:
                return value
        return default

    def _selector(self, key: str) -> str:
        value: Any = self.selectors
        for part in key.split("."):
            if not isinstance(value, dict) or part not in value:
                raise KeyError(f"Missing selector key in CNIPA selector profile: {key}")
            value = value[part]
        if isinstance(value, dict):
            value = value.get("selector") or value.get("css") or value.get("locator")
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

    def _visible_save_action(self, action_text: str) -> Any | None:
        """Return the requested action when it is currently visible in the save container."""
        selector = self._optional_selector("application.save_container")
        if not selector:
            return None
        container = self.page.locator(selector).first
        if container.count() == 0 or not container.is_visible():
            return None
        action = container.get_by_text(action_text, exact=True)
        if action.count() == 0:
            action = container.locator("button").filter(has_text=action_text)
        for index in range(action.count()):
            candidate = action.nth(index)
            if candidate.is_visible():
                return candidate
        return None

    def _wait_for_save_container_action(self, action_text: str) -> None:
        container = self._locator("application.save_container").first
        container.wait_for(state="visible", timeout=self.timeout_ms)
        action = container.get_by_text(action_text, exact=True)
        if action.count() == 0:
            action = container.locator("button").filter(has_text=action_text)
        action.first.wait_for(state="visible", timeout=self.timeout_ms)

    def _ensure_request_tab(self, action_text: str) -> None:
        """Restore the request-form tab whenever the configured navigation allows it."""
        request_selector = self._optional_selector("application.tabs.request")
        if request_selector:
            request_tab = self.page.locator(request_selector).first
            request_tab.wait_for(state="visible", timeout=self.timeout_ms)
            request_tab.click()
            self._wait_for_save_container_action(action_text)
            return

        # Older selector profiles may not define tabs.request. Only use
        # application_form as a fallback when it is genuinely a clickable tab/control.
        if self._visible_save_action(action_text) is not None:
            return
        application_form_selector = self._optional_selector("application.application_form")
        if not application_form_selector:
            return
        application_form = self.page.locator(application_form_selector).first
        if application_form.count() == 0 or not application_form.is_visible():
            return
        clickable = application_form.evaluate(
            """el => {
                const style = window.getComputedStyle(el);
                return el.matches('a, button, input, select, textarea, [role="tab"], [role="button"]')
                    || typeof el.onclick === 'function'
                    || style.cursor === 'pointer'
                    || el.hasAttribute('tabindex');
            }"""
        )
        if clickable:
            application_form.click()
            self._wait_for_save_container_action(action_text)

    def _fill(self, key: str, value: Any, index: int = 0) -> None:
        if value is None:
            return
        locator = self._locator(key).nth(index)
        locator.wait_for(state="visible", timeout=self.timeout_ms)
        locator.fill(str(value))

    def _group_field_locator(self, selector: str, card_name: str | None = None) -> Any:
        """Prefer a field inside its configured collapse card when the selector is local."""
        if card_name:
            card_selector = self._optional_selector(f"application.groups.{card_name}")
            if card_selector:
                card = self.page.locator(card_selector).first
                if card.count():
                    scoped = card.locator(selector)
                    if scoped.count():
                        return scoped
        return self.page.locator(selector)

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

    def _modal_spec(self, group_name: str, card_name: str | None) -> dict[str, Any] | None:
        modal_name = "applicant" if group_name == "applicant_fields" else (
            "inventor" if group_name == "inventor_fields" else group_name.removesuffix("_fields")
        )
        candidates = (
            f"application.modal_forms.{modal_name}",
            f"application.modals.{modal_name}",
            f"application.{modal_name}_modal",
            f"{group_name}.modal",
        )
        spec = self._profile_value(*candidates)
        group_settings = self._profile_value(
            group_name, f"_{modal_name}_config", default={}
        )
        if not isinstance(spec, dict) and isinstance(group_settings, dict):
            nested_modal = group_settings.get("modal")
            if isinstance(nested_modal, dict):
                spec = nested_modal
        application = self.selectors.get("application", {})
        mode = None
        if isinstance(spec, dict):
            mode = spec.get("mode")
            if spec.get("enabled") is False:
                return None
            if spec.get("enabled") is True and not mode:
                mode = "modal"
        if not mode and isinstance(group_settings, dict):
            mode = (
                group_settings.get("mode")
                or group_settings.get("entry_mode")
                or group_settings.get("input_mode")
            )
        if not mode and isinstance(application, dict):
            modes = application.get("entry_modes", {})
            if isinstance(modes, dict):
                mode = modes.get(modal_name) or modes.get(f"{modal_name}s")
            mode = mode or application.get(f"{modal_name}_entry_mode")
        if str(mode or "").strip().lower() in {"modal", "dialog", "popup"}:
            merged = (
                {key: value for key, value in group_settings.items() if key != "fields"}
                if isinstance(group_settings, dict) else {}
            )
            merged.update(spec or {})
            return merged
        return None

    @staticmethod
    def _normalize_label(value: str) -> str:
        return re.sub(r"\s+", "", value or "").replace("：", ":").rstrip(":：")

    def _field_label_candidates(
        self, group_name: str, field_name: str, field_spec: Any
    ) -> list[str]:
        if isinstance(field_spec, dict):
            labels = (
                field_spec.get("labels")
                or field_spec.get("label")
                or field_spec.get("label_text")
                or field_spec.get("field_label")
            )
            if isinstance(labels, dict):
                labels = labels.get("text") or labels.get("value")
            if isinstance(labels, str):
                return [labels]
            if isinstance(labels, list):
                return [str(label) for label in labels]
        defaults = {
            "applicant_fields": DEFAULT_APPLICANT_FIELD_SPECS,
            "inventor_fields": DEFAULT_INVENTOR_FIELD_SPECS,
            "contact_fields": {
                "name": {"labels": ["联系人", "联系人姓名", "姓名"]},
                "phone": {"labels": ["联系电话", "手机号码", "电话"]},
                "email": {"labels": ["联系邮箱", "电子邮箱", "邮箱"]},
            },
        }
        default_spec = defaults.get(group_name, {}).get(field_name, {})
        labels = default_spec.get("labels", []) if isinstance(default_spec, dict) else []
        return [str(label) for label in labels]

    def _choose_dropdown_option(
        self, select_control: Any, value: Any, group_name: str, field_name: str
    ) -> None:
        select_control.first.click()
        options = self.page.locator(".el-select-dropdown__item")
        expected = self._normalize_label(str(value))
        deadline = time.monotonic() + self.timeout_ms / 1000
        while time.monotonic() < deadline:
            for index in range(options.count()):
                option = options.nth(index)
                if option.is_visible() and self._normalize_label(option.inner_text()) == expected:
                    option.click()
                    return
            remaining_ms = int((deadline - time.monotonic()) * 1000)
            if remaining_ms > 0:
                self.page.wait_for_timeout(min(100, remaining_ms))
        raise TimeoutError(
            f"ElementUI dropdown option {value!r} did not become visible for "
            f"{group_name}.{field_name} within {self.timeout_ms} ms."
        )

    def _fill_labeled_dialog_field(
        self, form: Any, group_name: str, field_name: str, field_spec: Any, value: Any
    ) -> None:
        labels = self._field_label_candidates(group_name, field_name, field_spec)
        wanted = {self._normalize_label(label) for label in labels}
        label_nodes = form.locator(".el-form-item__label")
        matched_row = None
        for index in range(label_nodes.count()):
            label_node = label_nodes.nth(index)
            actual = self._normalize_label(label_node.inner_text())
            if actual in wanted:
                matched_row = label_node.locator("xpath=..")
                break

        # Label anchoring is preferred. A CSS selector remains available for JSON profiles
        # whose observed DOM contains a field without a visible ElementUI label.
        css = None
        if isinstance(field_spec, str):
            css = field_spec
        elif isinstance(field_spec, dict):
            css = field_spec.get("selector") or field_spec.get("css") or field_spec.get("locator")
        if matched_row is None and css:
            control = form.locator(css).first
            if isinstance(field_spec, dict) and field_spec.get("type") == "select":
                select_control = form.locator(css).first
                if not select_control.evaluate("(el) => el.matches('.el-select, .el-select.cs-select')"):
                    select_control = control.locator(
                        "xpath=ancestor-or-self::*[contains(concat(' ', normalize-space(@class), ' '), ' el-select ')][1]"
                    )
                self._choose_dropdown_option(select_control, value, group_name, field_name)
            else:
                control.wait_for(state="visible", timeout=self.timeout_ms)
                select_root = control.evaluate(
                    "(el) => el.closest('.el-select.cs-select') || el.closest('.el-select')"
                )
                if select_root:
                    select_control = control.locator(
                        "xpath=ancestor-or-self::*[contains(concat(' ', normalize-space(@class), ' '), ' el-select ')][1]"
                    )
                    self._choose_dropdown_option(select_control, value, group_name, field_name)
                else:
                    control.fill(str(value))
            return
        if matched_row is None:
            raise KeyError(
                f"No .el-form-item__label anchor found for {group_name}.{field_name}; "
                f"configured labels: {', '.join(labels) or '(none)'}"
            )

        select_control = matched_row.locator("div.el-select.cs-select")
        field_type = field_spec.get("type") if isinstance(field_spec, dict) else None
        if select_control.count() or field_type == "select":
            if select_control.count() == 0:
                select_control = matched_row.locator(".el-select")
            if select_control.count() == 0:
                raise RuntimeError(f"Expected ElementUI select for {group_name}.{field_name}.")
            self._choose_dropdown_option(select_control, value, group_name, field_name)
            return

        control = matched_row.locator(
            "input.el-input__inner, textarea.el-textarea__inner, input:not([type='hidden']), textarea"
        )
        if control.count() == 0:
            raise RuntimeError(f"No input control found beside label for {group_name}.{field_name}.")
        control.first.wait_for(state="visible", timeout=self.timeout_ms)
        control.first.fill(str(value))

    def _wait_for_visible_dialog(self, selector: str, *, title: str | None = None) -> Any:
        """Wait for a visible dialog, optionally disambiguating overlapping site dialogs by title."""
        dialogs = self.page.locator(selector)
        attempts = max(1, self.timeout_ms // 100)
        title_selector = self._profile_value(
            "application.save_dialog_title_selector",
            default=".el-dialog__title, .gs-dialog-title, .dialog-title, "
            ".el-message-box__title, h1, h2, h3, h4",
        )
        expected_title = self._normalize_label(title) if title else None

        for _ in range(attempts):
            for index in range(dialogs.count()):
                candidate = dialogs.nth(index)
                if not candidate.is_visible():
                    continue
                if expected_title:
                    title_nodes = candidate.locator(str(title_selector))
                    observed_titles = [
                        title_nodes.nth(i).inner_text().strip()
                        for i in range(title_nodes.count())
                        if title_nodes.nth(i).inner_text().strip()
                    ]
                    if not observed_titles:
                        header = candidate.locator(".el-dialog__header, .gs-dialog-header")
                        if header.count():
                            header_text = header.first.inner_text().strip()
                            if header_text:
                                observed_titles.append(header_text.splitlines()[0])
                    if not observed_titles:
                        body_lines = [
                            line.strip() for line in candidate.inner_text().splitlines()
                            if line.strip()
                        ]
                        if body_lines:
                            observed_titles.append(body_lines[0])
                    if not any(
                        self._normalize_label(value) == expected_title
                        for value in observed_titles
                    ):
                        continue
                return candidate
            self.page.wait_for_timeout(100)
        suffix = f" with title {title!r}" if title else ""
        raise TimeoutError(f"No visible dialog matched selector: {selector}{suffix}")

    def _open_modal_record(
        self, card_name: str, modal_name: str, spec: dict[str, Any]
    ) -> tuple[Any, Any]:
        card = self._locator(f"application.groups.{card_name}").first
        card.wait_for(state="visible", timeout=self.timeout_ms)
        add_selector = spec.get("add_button_selector")
        if add_selector:
            add_button = card.locator(str(add_selector)).first
        else:
            add_text = str(spec.get("add_button_text") or "新增")
            add_button = None
            buttons = card.locator("button")
            for index in range(buttons.count()):
                candidate = buttons.nth(index)
                if (
                    candidate.is_visible()
                    and self._normalize_label(candidate.inner_text()) == self._normalize_label(add_text)
                ):
                    add_button = candidate
                    break
            if add_button is None:
                alternate = "新增申请人" if modal_name == "applicant" else "新增发明人"
                add_button = card.get_by_text(alternate, exact=True).first
            if add_button.count() == 0:
                add_button = card.locator("button").filter(has_text=add_text).first
        if add_button.count() == 0:
            raise RuntimeError(f"Could not find the {modal_name} add button in .collapse-card.{card_name}.")
        add_button.wait_for(state="visible", timeout=self.timeout_ms)
        add_button.click()

        dialog_selector = str(
            spec.get("dialog_selector") or ".el-dialog__wrapper.dw-80.gs-dialog"
        )
        dialog = self._wait_for_visible_dialog(dialog_selector)
        expected_title = str(spec.get("title") or ("新增申请人" if modal_name == "applicant" else "新增发明人"))
        title_selector = str(spec.get("title_selector") or ".el-dialog__title, h3, h4")
        title_nodes = dialog.locator(title_selector)
        title_text = " ".join(
            title_nodes.nth(i).inner_text().strip()
            for i in range(title_nodes.count())
        )
        if expected_title not in title_text and expected_title not in dialog.inner_text():
            raise RuntimeError(
                f"Visible dialog does not have the expected {modal_name} title {expected_title!r}."
            )

        form_selector = str(spec.get("form_selector") or (
            "form.el-form.demo-inline-form" if modal_name == "applicant"
            else "form.el-form.dialog-form"
        ))
        form = dialog.locator(form_selector)
        form.wait_for(state="visible", timeout=self.timeout_ms)
        return dialog, form

    def _save_modal_record(self, dialog: Any, spec: dict[str, Any], modal_name: str) -> None:
        save_text = str(spec.get("save_button_text") or "保 存")
        save_button = dialog.get_by_text(save_text, exact=True)
        if save_button.count() == 0:
            save_button = dialog.locator("button").filter(has_text=save_text)
        if save_button.count() == 0:
            raise RuntimeError(f"{modal_name} dialog has no {save_text!r} button.")
        save_button.first.click()
        dialog.wait_for(state="hidden", timeout=self.timeout_ms)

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

        modal_spec = self._modal_spec(group_name, card_name)
        if modal_spec is not None:
            if card_name is None:
                raise ValueError(f"Modal entry for {group_name} requires a collapse-card name.")
            modal_name = "applicant" if group_name == "applicant_fields" else (
                "inventor" if group_name == "inventor_fields" else group_name.removesuffix("_fields")
            )
            for record in records:
                dialog, form = self._open_modal_record(card_name, modal_name, modal_spec)
                for field_name, value in record.items():
                    if value is None or value == "":
                        continue
                    field_spec = field_selectors.get(field_name)
                    if field_spec is None:
                        defaults = (
                            DEFAULT_APPLICANT_FIELD_SPECS
                            if group_name == "applicant_fields"
                            else DEFAULT_INVENTOR_FIELD_SPECS
                            if group_name == "inventor_fields"
                            else {}
                        )
                        field_spec = defaults.get(field_name)
                    self._fill_labeled_dialog_field(
                        form, group_name, field_name, field_spec, value
                    )
                self._save_modal_record(dialog, modal_spec, modal_name)
            return

        for index, record in enumerate(records):
            for field_name, value in record.items():
                if value is None or value == "":
                    continue
                field_spec = field_selectors.get(field_name)
                selector = field_spec if isinstance(field_spec, str) else (
                    field_spec.get("selector") or field_spec.get("css") or field_spec.get("locator")
                    if isinstance(field_spec, dict) else None
                )
                if not isinstance(selector, str) or not selector.strip():
                    raise KeyError(
                        f"Missing selector for {group_name}.{field_name}; "
                        "refusing to silently omit applicant/inventor data."
                    )
                locator = self._group_field_locator(selector, card_name)
                while locator.count() <= index:
                    if fallback_add_container and fallback_add_text:
                        self._click_add_record(add_button_key, fallback_add_container, fallback_add_text)
                    elif self._optional_selector(add_button_key):
                        self._click(add_button_key)
                    else:
                        raise RuntimeError(
                            f"{group_name}.{field_name} is not pre-rendered and no add-record "
                            f"selector is configured ({add_button_key})."
                        )
                item = locator.nth(index)
                item.wait_for(state="visible", timeout=self.timeout_ms)
                item.fill(str(value))

    def _apply_fee_reduction(self) -> None:
        if not self.config.get("fee_reduction", False):
            return
        if not self.state.has_step("applicants_filled"):
            raise RuntimeError("Fee-reduction selection is blocked until all applicants have been added.")
        checkbox = self._locator("application.fee_reduction_checkbox").first
        checkbox.wait_for(state="attached", timeout=self.timeout_ms)
        if not checkbox.is_checked():
            try:
                checkbox.check(force=True)
            except Exception:
                pass
        if not checkbox.is_checked():
            label = checkbox.locator("xpath=ancestor::label[1]")
            if label.count() == 0:
                label = checkbox.locator("xpath=..")
            label.click()
        if not checkbox.is_checked():
            raise RuntimeError("Fee-reduction checkbox did not become checked.")
        self.state.mark_step("fee_reduction_selected", self.state_path)

    def _fill_application_fields(self) -> None:
        if self.state.has_step("fields_filled"):
            return
        self._ensure_card_open("fmmc")
        self._fill("application.fields.invention_title", self.config["invention_title"])
        ipc_codes = self.config.get("ipc_codes")
        ipc_selector = self._optional_selector("application.fields.ipc_codes")
        if ipc_codes and ipc_selector:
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
            # The editor itself is the target: `:visible` on a descendant locator
            # can never match an empty contenteditable element.
            deadline = time.monotonic() + self.timeout_ms / 1000
            visible_editor = None
            while time.monotonic() < deadline:
                for index in range(editor.count()):
                    candidate = editor.nth(index)
                    if candidate.is_visible():
                        visible_editor = candidate
                        break
                if visible_editor is not None:
                    break
                remaining_ms = int((deadline - time.monotonic()) * 1000)
                if remaining_ms > 0:
                    self.page.wait_for_timeout(min(100, remaining_ms))
            if visible_editor is None:
                raise RuntimeError(
                    f"CKEditor tab {tab_name!r} did not expose a visible .ck-content.editor1 "
                    f"within {self.timeout_ms} ms."
                )
            html_content = self._ckeditor_html(tab_name)
            visible_editor.evaluate(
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
        self._ensure_request_tab(
            str(self._profile_value("application.save_text", default="保 存"))
        )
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

    def _find_visible_dialog(self, selector: str, title: str | None = None) -> Any | None:
        dialogs = self.page.locator(selector)
        expected_title = self._normalize_label(title) if title else None
        title_selector = self._profile_value(
            "application.save_dialog_title_selector",
            default=".el-dialog__title, .gs-dialog-title, .dialog-title, "
            ".el-message-box__title, h1, h2, h3, h4",
        )
        for index in range(dialogs.count()):
            candidate = dialogs.nth(index)
            if not candidate.is_visible():
                continue
            if expected_title:
                title_nodes = candidate.locator(str(title_selector))
                observed = [
                    title_nodes.nth(i).inner_text().strip()
                    for i in range(title_nodes.count())
                    if title_nodes.nth(i).inner_text().strip()
                ]
                if not observed:
                    body_lines = [
                        line.strip() for line in candidate.inner_text().splitlines()
                        if line.strip()
                    ]
                    observed = body_lines[:1]
                if not any(
                    self._normalize_label(value) == expected_title for value in observed
                ):
                    continue
            return candidate
        return None

    def _is_preview_route(self) -> bool:
        pattern = self._profile_value(
            "application.preview_url_pattern",
            default=r"/gjsq/yulan(?:[/?#]|$)",
        )
        try:
            return bool(re.search(str(pattern), str(self.page.url), flags=re.IGNORECASE))
        except re.error:
            return str(pattern) in str(self.page.url)

    def _return_from_preview(self) -> None:
        return_selector = self._optional_selector("application.preview_return")
        if return_selector:
            back = self.page.locator(return_selector).first
        else:
            back = None
        if back is not None and back.count() and back.is_visible():
            back.click()
        else:
            try:
                self.page.go_back(wait_until="domcontentloaded", timeout=self.timeout_ms)
            except Exception as exc:
                raise RuntimeError(
                    "CNIPA preview page was opened, but neither a configured return action "
                    "nor browser history could restore the application."
                ) from exc
        self._wait_visible("application.save_container")
        deadline = time.monotonic() + min(max(self.timeout_ms / 1000, 1.0), 5.0)
        while self._is_preview_route() and time.monotonic() < deadline:
            self.page.wait_for_timeout(100)
        if self._is_preview_route():
            raise TimeoutError("CNIPA preview return action did not leave the preview route.")

    def _run_preflight(self) -> None:
        if self.state.has_step("preflight_completed"):
            return
        # A failed preview is retryable after the operator corrects the form. Keep
        # preflight_failed in the checkpoint as history, but do not make it a hard lock.
        preview_text = str(self._profile_value("application.preview_text", default="预 览"))
        self._ensure_request_tab(preview_text)
        self._click_text("application.save_container", preview_text)
        original_url = str(self.page.url)
        route_deadline = time.monotonic() + min(max(self.timeout_ms / 1000, 0.5), 2.0)
        while not self._is_preview_route() and str(self.page.url) == original_url:
            if time.monotonic() >= route_deadline:
                break
            self.page.wait_for_timeout(100)
        self.page.wait_for_timeout(200)
        errors = self._read_preview_errors()
        if self._is_preview_route():
            # Capture the preview route before navigating back; its DOM may replace the
            # application SPA and detach footer.pt-footer completely.
            self._screenshot("preview-validation")
            self._return_from_preview()
        elif errors:
            self._screenshot("preview-validation")
        if errors:
            self.state.preflight_result = "；".join(errors)
            self.state.mark_step("preflight_failed", self.state_path, errors=errors)
            raise CNIPAValidationError(
                "CNIPA preview validation failed: " + "；".join(errors)
            )
        self.state.preflight_result = "已点击预览；未发现 .el-message--error 或 .el-form-item__error。"
        self.state.mark_step("preflight_completed", self.state_path)

    def _save_success_visible(self) -> bool:
        success_selector = (
            self._optional_selector("application.save_success")
            or ".el-message.el-message--success, .el-message--success"
        )
        notices = self.page.locator(success_selector)
        for index in range(notices.count()):
            notice = notices.nth(index)
            if notice.is_visible() and "成功" in notice.inner_text():
                return True
        return self._is_visible("application.draft_saved")

    def _save_draft(self) -> None:
        if self.state.has_step("draft_saved"):
            return
        application_selectors = self.selectors.get("application", {})
        save_text = str(self._profile_value("application.save_text", default="保 存"))
        save_dialog_selector = self._optional_selector("application.save_dialog") or (
            ".el-dialog__wrapper.new-gs-message-box.gs-dialog.gs-dialog-confirm, "
            ".el-dialog__wrapper.gs-dialog"
        )
        save_dialog_title = str(application_selectors.get("save_dialog_title") or "提示")
        baseline_errors = set(self._read_preview_errors())
        self._ensure_request_tab(save_text)
        self._click_text("application.save_container", save_text)

        # CNIPA deployments differ: some show the titled "提示" modal, others save
        # immediately and emit a success toast, while a few provide no toast at all.
        probe_ms = min(max(self.timeout_ms, 500), 2000)
        deadline = time.monotonic() + probe_ms / 1000
        dialog = None
        toast_success = False
        while time.monotonic() < deadline:
            dialog = self._find_visible_dialog(save_dialog_selector, save_dialog_title)
            if dialog is not None:
                break
            if self._save_success_visible():
                toast_success = True
                break
            new_errors = [value for value in self._read_preview_errors() if value not in baseline_errors]
            if new_errors:
                raise RuntimeError("CNIPA draft save reported an error: " + "；".join(new_errors))
            self.page.wait_for_timeout(100)

        save_mode = "success_toast" if toast_success else "no_error_after_save"
        if dialog is not None:
            no_refresh_text = str(application_selectors.get("save_no_refresh_text") or "保存不刷新")
            no_refresh = dialog.get_by_text(no_refresh_text, exact=True)
            if no_refresh.count() == 0:
                no_refresh = dialog.locator("button").filter(has_text=no_refresh_text)
            if no_refresh.count() == 0:
                raise RuntimeError("CNIPA save prompt titled '提示' has no '保存不刷新' action.")
            no_refresh.first.click()
            save_mode = no_refresh_text

            confirm_text = application_selectors.get("save_dialog_confirm_text")
            if isinstance(confirm_text, str) and confirm_text.strip():
                confirm = dialog.get_by_text(confirm_text, exact=True)
                if confirm.count() == 0:
                    confirm = dialog.locator("button").filter(has_text=confirm_text)
                for index in range(confirm.count()):
                    candidate = confirm.nth(index)
                    if candidate.is_visible():
                        candidate.click()
                        break
            try:
                dialog.wait_for(state="hidden", timeout=min(max(self.timeout_ms, 1000), 3000))
            except Exception:
                if not self._save_success_visible():
                    raise TimeoutError(
                        "CNIPA save prompt remained visible after selecting '保存不刷新'."
                    )
        else:
            # The portal may intentionally close without a toast. The polling window
            # above is the bounded opportunity to observe a modal, toast, or error.
            save_mode = "success_toast" if toast_success else "no_error_after_save"

        new_errors = [value for value in self._read_preview_errors() if value not in baseline_errors]
        if new_errors:
            raise RuntimeError("CNIPA draft save reported an error: " + "；".join(new_errors))
        self.state.mark_step("draft_saved", self.state_path, save_mode=save_mode)

    def _screenshot(self, label: str) -> str:
        safe_label = "".join(char if char.isalnum() or char in "-_" else "_" for char in label)
        path = self.work_dir / f"{self.state.submission_id}-{safe_label}.png"
        try:
            self.page.screenshot(path=str(path), full_page=False, timeout=5000)
        except Exception as playwright_error:
            session = None
            try:
                context = self.page.context
                session = context.new_cdp_session(self.page)
                session.send("Page.enable")
                session.send("Page.bringToFront")
                capture = session.send(
                    "Page.captureScreenshot",
                    {"format": "png", "captureBeyondViewport": False},
                )
                path.write_bytes(base64.b64decode(capture["data"]))
            except Exception as cdp_error:
                raise RuntimeError(
                    f"Could not capture a CNIPA screenshot with Playwright or CDP: "
                    f"{playwright_error}; {cdp_error}"
                ) from cdp_error
            finally:
                if session is not None:
                    try:
                        session.detach()
                    except Exception:
                        pass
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

    def _wait_for_application_number(self) -> None:
        application_number_selector = self._optional_selector("application.application_number")
        if not application_number_selector:
            return
        application_number = self.page.locator(application_number_selector).first
        application_number.wait_for(state="attached", timeout=self.timeout_ms)
        deadline = time.monotonic() + self.timeout_ms / 1000
        assigned_number = ""
        while time.monotonic() < deadline:
            assigned_number = str(application_number.evaluate(
                "(el) => el.value || el.getAttribute('value') || "
                "el.getAttribute('data-value') || el.textContent || ''"
            )).strip()
            if assigned_number:
                break
            self.page.wait_for_timeout(100)
        if not assigned_number:
            raise TimeoutError(
                "The application form opened from the list, but configured "
                "application.application_number (dianzisqajbh) stayed empty; "
                "refusing to fill an unbound application."
            )

    def _open_application(self) -> None:
        if self.state.has_step("application_opened"):
            if self._is_visible("application.application_form"):
                self._wait_for_application_number()
                return
            if self._is_visible("application.resume_draft"):
                self._click("application.resume_draft")
                self._wait_visible("application.application_form")
                self._wait_for_application_number()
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
        list_entry_selector = self._optional_selector("application.list_entry")
        list_action_selector = self._optional_selector("application.new_application_from_list")
        if list_entry_selector and list_action_selector:
            entry = self.page.locator(list_entry_selector).first
            entry.wait_for(state="visible", timeout=self.timeout_ms)
            action = entry.locator(list_action_selector)
            if action.count() == 0:
                action = self.page.locator(list_action_selector)
            action.first.wait_for(state="visible", timeout=self.timeout_ms)
            action.first.click()
        else:
            self._click("application.new_application")
        self._wait_visible("application.application_form")
        self._wait_for_application_number()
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
