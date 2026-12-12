from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright

from modules.cnipa_submit.config import load_submission_config
from modules.cnipa_submit.submit_workflow import CNIPAValidationError, CNIPASubmitWorkflow

ROOT = Path(__file__).resolve().parents[1]
SELECTORS = ROOT / "modules" / "cnipa_submit" / "selectors" / "cnipa_selectors.json"
HTML = ROOT / "tests" / "fixtures" / "cnipa_simulated_form.html"


def make_case(tmp_path: Path, mode: str = "ckeditor", fee_reduction: bool = True):
    drawing = tmp_path / "figure.jpg"
    from PIL import Image
    Image.new("L", (600, 400), 255).save(drawing, format="JPEG", dpi=(300, 300))
    content = {
        "claims": "<ol><li>一种测试方法。</li></ol>",
        "description": "<p>本发明涉及测试技术领域。</p><p>[0001] 测试段落。</p>",
        "drawings": "<p>图1：流程示意图。</p>",
        "abstract": "<p>一种测试方法。</p>",
    }
    config = {
        "submission_id": "simulated-case",
        "invention_title": "模拟发明名称",
        "ipc_codes": ["G06F 16/00", "G06Q 10/00"],
        "applicants": [
            {"name": "测试申请人", "unified_social_credit_code": "TEST-CODE", "address": "测试地址", "postal_code": "100000"},
            {"name": "第二申请人", "unified_social_credit_code": "TEST-CODE-2", "address": "第二地址", "postal_code": "200000"},
        ],
        "inventors": [
            {"name": "测试发明人", "id_number": "ID-1"},
            {"name": "第二发明人", "id_number": "ID-2"},
        ],
        "contact": {"name": "联系人甲", "phone": "13800000000", "email": "test@example.invalid"},
        "fee_reduction": fee_reduction,
        "abstract_figure_number": 1,
        "drawings": [{"key": "fig-1", "path": str(drawing), "black_and_white": True}],
        "five_doc_mode": mode,
        "ckeditor_content": content,
    }
    if mode == "zip_upload":
        zip_path = tmp_path / "five-docs.zip"
        with zipfile.ZipFile(zip_path, "w") as archive:
            archive.writestr("manifest.json", '{"kind":"test"}')
            archive.writestr("readme.txt", "simulation only")
        config["five_doc_zip"] = str(zip_path)
    config_path = tmp_path / "submission.json"
    config_path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    return config, config_path


@pytest.fixture
def page():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        current = browser.new_page()
        current.set_content(HTML.read_text(encoding="utf-8"))
        yield current
        browser.close()


def make_workflow(page, config, tmp_path):
    return CNIPASubmitWorkflow(
        page, config, SELECTORS, tmp_path / "state.json", tmp_path / "screenshots", dry_run=True,
        hitl_handler=lambda *_: None,
    )


def test_ckeditor_mode_fills_tabs_sets_abstract_figure_and_saves_without_refresh(page, tmp_path):
    config, config_path = make_case(tmp_path)
    loaded = load_submission_config(config_path)
    workflow = make_workflow(page, loaded, tmp_path)

    result = workflow.run()

    assert result["status"] == "draft_saved_dry_run"
    assert page.locator("#invention-title").input_value() == "模拟发明名称"
    assert page.locator("#ipc-codes").input_value() == "G06F 16/00; G06Q 10/00"
    assert page.locator("input[name='applicant_name']").nth(1).input_value() == "第二申请人"
    assert page.locator("input[name='inventor_name']").nth(1).input_value() == "第二发明人"
    assert page.locator("#abstract-figure-number").input_value() == "1"
    assert page.locator(".tab-panel[data-tab='claims'] .ck-content").inner_html() == config["ckeditor_content"]["claims"]
    assert page.locator(".tab-panel[data-tab='description'] .ck-content").inner_html() == config["ckeditor_content"]["description"]
    assert page.locator(".tab-panel[data-tab='drawings'] .ck-content").inner_html() == config["ckeditor_content"]["drawings"]
    assert page.locator(".tab-panel[data-tab='abstract'] .ck-content").inner_html() == config["ckeditor_content"]["abstract"]
    assert page.locator("#save-success").is_visible()
    assert page.evaluate("window.saveMode") == "保存不刷新"
    assert page.evaluate("window.formalSubmitClicked") is False
    events = page.evaluate("window.actionEvents")
    assert events.index("applicant-added") < events.index("fee-checked")
    state = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert state["current_step"] == "draft_saved"
    assert set(state["uploaded_documents"]) == {"claims", "description", "drawings", "abstract"}
    assert state["uploaded_drawings"] == ["fig-1"]


def test_zip_upload_mode_does_not_require_abstract_drawing_docx(page, tmp_path):
    _, config_path = make_case(tmp_path, mode="zip_upload", fee_reduction=False)
    loaded = load_submission_config(config_path)
    workflow = make_workflow(page, loaded, tmp_path)

    result = workflow.run()

    assert result["status"] == "draft_saved_dry_run"
    assert page.locator("input.el-upload__input[accept='.zip']").input_value().endswith("five-docs.zip")
    assert page.locator("#fee-reduction").is_checked() is False
    state = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert state["uploaded_documents"] == ["five_doc_zip"]
    assert "abstract_drawing" not in state["uploaded_documents"]


def test_preview_errors_are_captured_and_block_draft_save(page, tmp_path):
    config, config_path = make_case(tmp_path)
    loaded = load_submission_config(config_path)
    page.evaluate("window.forcePreviewError = true")
    workflow = make_workflow(page, loaded, tmp_path)

    with pytest.raises(CNIPAValidationError, match="说明书附图图号缺失"):
        workflow.run()

    assert page.locator("#preview-error").inner_text() == "说明书附图图号缺失"
    assert page.locator("#save-success").is_hidden()
    assert workflow.state.has_step("preflight_failed")


def test_login_and_manual_handoff_resume_are_preserved(page, tmp_path):
    config, config_path = make_case(tmp_path, fee_reduction=False)
    loaded = load_submission_config(config_path)
    page.locator("#login-required").evaluate("(node) => node.style.display='block'")
    calls = []

    def manual_login(checkpoint, message, screenshot):
        calls.append(checkpoint)
        page.locator("#manual-login").click()

    workflow = CNIPASubmitWorkflow(
        page, loaded, SELECTORS, tmp_path / "state.json", tmp_path / "screenshots",
        dry_run=True, hitl_handler=manual_login,
    )
    result = workflow.run()

    assert calls == ["login_identity_verification"]
    assert result["status"] == "draft_saved_dry_run"
    state = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert "login_identity_verification" in state["hitl_acknowledgements"]
    assert page.evaluate("window.formalSubmitClicked") is False


def test_fee_reduction_is_not_checked_before_applicant_creation(page, tmp_path):
    config, config_path = make_case(tmp_path)
    loaded = load_submission_config(config_path)
    workflow = make_workflow(page, loaded, tmp_path)
    workflow._handle_login_gate()
    workflow._open_application()
    workflow._fill_application_fields()

    events = page.evaluate("window.actionEvents")
    assert events.index("applicant-added") < events.index("fee-checked")
    assert page.locator("#fee-reduction").is_checked()


def test_config_requires_abstract_figure_number_when_drawings_exist(tmp_path):
    config, path = make_case(tmp_path)
    config.pop("abstract_figure_number")
    path.write_text(json.dumps(config), encoding="utf-8")
    with pytest.raises(ValueError, match="abstract_figure_number"):
        load_submission_config(path)


def test_config_rejects_unknown_five_doc_mode(tmp_path):
    config, path = make_case(tmp_path)
    config["five_doc_mode"] = "legacy_upload"
    path.write_text(json.dumps(config), encoding="utf-8")
    with pytest.raises(ValueError, match="five_doc_mode"):
        load_submission_config(path)
