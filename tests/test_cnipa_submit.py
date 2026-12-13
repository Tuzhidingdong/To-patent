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
            archive.writestr("xml/claims.xml", "<claims/>")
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
        html = HTML.read_text(encoding="utf-8")
        current.route(
            "http://cnipa.test/**",
            lambda route: route.fulfill(status=200, content_type="text/html", body=html),
        )
        current.goto("http://cnipa.test/")
        yield current
        browser.close()


def make_workflow(page, config, tmp_path, selectors_path=SELECTORS):
    return CNIPASubmitWorkflow(
        page, config, selectors_path, tmp_path / "state.json", tmp_path / "screenshots", dry_run=True,
        hitl_handler=lambda *_: None,
    )


def test_list_entry_refuses_to_continue_without_allocated_application_number(page, tmp_path):
    _, config_path = make_case(tmp_path, fee_reduction=False)
    loaded = load_submission_config(config_path)
    page.locator("#new-application-from-list").click()
    page.locator("input[name='dianzisqajbh']").evaluate("(el) => { el.value = ''; }")
    workflow = make_workflow(page, loaded, tmp_path)
    workflow.timeout_ms = 300
    workflow.state.mark_step("application_opened", workflow.state_path)

    with pytest.raises(TimeoutError, match="dianzisqajbh.*stayed empty"):
        workflow._open_application()


def test_ckeditor_mode_fills_tabs_sets_abstract_figure_and_saves_without_refresh(page, tmp_path):
    config, config_path = make_case(tmp_path)
    loaded = load_submission_config(config_path)
    workflow = make_workflow(page, loaded, tmp_path)

    result = workflow.run()

    assert result["status"] == "draft_saved_dry_run"
    assert page.evaluate("window.dianzisqajbhBound") is True
    assert page.locator("input[name='dianzisqajbh']").input_value() == "SIMULATED-CASE-2026"
    action_events = page.evaluate("window.actionEvents")
    assert action_events.index("save-click") < action_events.index("preview-click")
    assert action_events.count("request-tab-click") >= 3
    assert page.locator("#tab-FaMingQQS").evaluate("(element) => element.classList.contains('active')")
    assert page.locator("footer.pt-footer").is_visible()
    assert page.locator("#invention-title").input_value() == "模拟发明名称"
    assert page.locator("#ipc-codes").input_value() == "G06F 16/00; G06Q 10/00"
    assert page.locator("input[name='applicant_name']").nth(1).input_value() == "第二申请人"
    assert page.locator("input[name='inventor_name']").nth(1).input_value() == "第二发明人"
    assert page.locator("#abstract-figure-number").input_value() == "1"
    assert page.locator("input[name='contact_name']").input_value() == "联系人甲"
    assert page.locator("input[name='contact_phone']").input_value() == "13800000000"
    assert page.locator("input[name='contact_email']").input_value() == "test@example.invalid"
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
    assert state["current_step"] == "preflight_completed"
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


def test_request_tab_falls_back_to_clickable_application_form_when_save_footer_is_hidden(
    page, tmp_path
):
    _, config_path = make_case(tmp_path, fee_reduction=False)
    loaded = load_submission_config(config_path)
    selectors = json.loads(SELECTORS.read_text(encoding="utf-8"))
    selectors["application"]["tabs"].pop("request")
    selectors["application"]["application_form"] = "#tab-FaMingQQS"
    selectors_path = tmp_path / "fallback-request-tab-selectors.json"
    selectors_path.write_text(json.dumps(selectors, ensure_ascii=False), encoding="utf-8")
    workflow = make_workflow(page, loaded, tmp_path, selectors_path=selectors_path)

    page.locator("#new-application-from-list").click()
    page.locator("#tab-Claims").click()
    assert page.locator("footer.pt-footer").is_hidden()

    workflow._ensure_request_tab("保 存")

    assert page.locator("#tab-FaMingQQS").evaluate(
        "(element) => element.classList.contains('active')"
    )
    assert page.locator("footer.pt-footer").is_visible()


def test_preview_errors_are_captured_after_draft_save(page, tmp_path):
    config, config_path = make_case(tmp_path)
    loaded = load_submission_config(config_path)
    page.evaluate("window.forcePreviewError = true")
    workflow = make_workflow(page, loaded, tmp_path)

    with pytest.raises(CNIPAValidationError, match="说明书附图图号缺失"):
        workflow.run()

    assert page.locator("#preview-error").inner_text() == "说明书附图图号缺失"
    assert page.locator("#save-success").is_visible()
    assert workflow.state.has_step("draft_saved")
    assert workflow.state.has_step("preflight_failed")
    assert "说明书附图图号缺失" in workflow.state.preflight_result
    assert any("preview-validation" in path for path in workflow.state.screenshots)


def test_preview_validation_error_before_save_restores_application_and_blocks_save(
    page, tmp_path
):
    _, config_path = make_case(tmp_path, fee_reduction=False)
    loaded = load_submission_config(config_path)
    selectors = json.loads(SELECTORS.read_text(encoding="utf-8"))
    selectors["application"]["preview_before_save"] = True
    selectors_path = tmp_path / "preview-error-selectors.json"
    selectors_path.write_text(json.dumps(selectors, ensure_ascii=False), encoding="utf-8")
    page.evaluate("window.previewNavigates = true; window.forcePreviewError = true")
    workflow = make_workflow(page, loaded, tmp_path, selectors_path=selectors_path)

    with pytest.raises(CNIPAValidationError, match="说明书附图图号缺失"):
        workflow.run()

    assert "/gjsq/yulan" not in page.url
    assert page.locator("footer.pt-footer").is_visible()
    assert page.locator("#save-success").is_hidden()
    assert workflow.state.has_step("preflight_failed")
    assert not workflow.state.has_step("draft_saved")


def test_preview_validation_can_be_retried_after_operator_corrects_errors(page, tmp_path):
    _, config_path = make_case(tmp_path, fee_reduction=False)
    loaded = load_submission_config(config_path)
    page.evaluate("window.forcePreviewError = true")
    workflow = make_workflow(page, loaded, tmp_path)

    with pytest.raises(CNIPAValidationError, match="说明书附图图号缺失"):
        workflow.run()

    page.evaluate("window.forcePreviewError = false")
    result = workflow.run()

    assert result["status"] == "draft_saved_dry_run"
    assert workflow.state.has_step("draft_saved")
    assert workflow.state.has_step("preflight_failed")
    assert workflow.state.has_step("preflight_completed")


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


def test_modal_entry_saves_each_applicant_and_inventor_and_selects_dropdown(page, tmp_path):
    config, config_path = make_case(tmp_path)
    config["applicants"][0]["applicant_type"] = "企业"
    config["applicants"][1]["applicant_type"] = "个人"
    config_path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    loaded = load_submission_config(config_path)

    selectors = json.loads(SELECTORS.read_text(encoding="utf-8"))
    selectors["application"]["fee_reduction_checkbox"] = (
        ".collapse-card.sqr .common-br-cell label.el-checkbox.gs-checkbox "
        "input.el-checkbox__original"
    )
    selectors["application"]["abstract_figure_number"] = (
        ".collapse-card.zyfy .gs-input.zyft-input input.el-input__inner"
    )
    selectors["application"]["modal_forms"] = {
        "applicant": {
            "mode": "modal",
            "dialog_selector": ".el-dialog__wrapper.dw-80.gs-dialog",
            "title": "新增申请人",
            "form_selector": "form.el-form.demo-inline-form",
            "add_button_text": "新增",
            "save_button_text": "保 存",
        },
        "inventor": {
            "mode": "modal",
            "dialog_selector": ".el-dialog__wrapper.dw-80.gs-dialog",
            "title": "新增发明人",
            "form_selector": "form.el-form.dialog-form",
            "add_button_text": "新增",
            "save_button_text": "保 存",
        },
    }
    selectors["applicant_fields"] = {
        "name": {"label": "申请人名称"},
        "unified_social_credit_code": {"label": "统一社会信用代码"},
        "address": {"label": "申请人地址"},
        "postal_code": {"label": "邮政编码"},
        "applicant_type": {"label": "申请人类型", "type": "select"},
    }
    selectors["inventor_fields"] = {
        "name": {"label": "发明人姓名"},
        "id_number": {"label": "身份证号码"},
    }
    # Exec-Agent-B exports may wrap the selector map in a selector_map object.
    selector_path = tmp_path / "exec-agent-b-selectors.json"
    selector_path.write_text(
        json.dumps({"selector_map": selectors}, ensure_ascii=False), encoding="utf-8"
    )
    workflow = CNIPASubmitWorkflow(
        page, loaded, selector_path, tmp_path / "state.json", tmp_path / "screenshots",
        dry_run=True, hitl_handler=lambda *_: None,
    )
    page.evaluate("window.dropdownRenderDelayMs = 300")

    result = workflow.run()

    assert result["status"] == "draft_saved_dry_run"
    assert page.evaluate("window.dropdownRenderEvents.length") >= 2
    assert page.evaluate("window.savedApplicants") == [
        {
            "name": "测试申请人",
            "unified_social_credit_code": "TEST-CODE",
            "address": "测试地址",
            "postal_code": "100000",
            "applicant_type": "企业",
        },
        {
            "name": "第二申请人",
            "unified_social_credit_code": "TEST-CODE-2",
            "address": "第二地址",
            "postal_code": "200000",
            "applicant_type": "个人",
        },
    ]
    assert page.evaluate("window.savedInventors") == [
        {"name": "测试发明人", "id_number": "ID-1"},
        {"name": "第二发明人", "id_number": "ID-2"},
    ]
    assert page.locator("#applicant-dialog").is_hidden()
    assert page.locator("#inventor-dialog").is_hidden()
    events = page.evaluate("window.actionEvents")
    assert events.index("applicant-added") < events.index("fee-checked")
    assert events.index("fee-checked") < events.index("inventor-added")
    assert page.locator("#fee-reduction").is_checked()


def test_five_document_zip_requires_xml_and_rejects_docx_only(tmp_path, monkeypatch):
    from modules.cnipa_submit import config as config_module

    _, config_path = make_case(tmp_path, mode="zip_upload", fee_reduction=False)
    config = json.loads(config_path.read_text(encoding="utf-8"))
    docx_only = tmp_path / "docx-only.zip"
    with zipfile.ZipFile(docx_only, "w") as archive:
        archive.writestr("claims.docx", "not an XML export")
    config["five_doc_zip"] = str(docx_only)
    config_path.write_text(json.dumps(config), encoding="utf-8")

    with pytest.raises(ValueError, match="国知局 ZIP 仅接受官方 Word 转 XML 工具生成的 XML 压缩包"):
        load_submission_config(config_path)

    xml_archive = tmp_path / "valid-xml.zip"
    with zipfile.ZipFile(xml_archive, "w") as archive:
        archive.writestr("claims.xml", "<claims/>")
    config["five_doc_zip"] = str(xml_archive)
    config_path.write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setattr(config_module, "MAX_FIVE_DOC_ZIP_BYTES", 1)
    with pytest.raises(ValueError, match="200 MB five-document ZIP limit"):
        load_submission_config(config_path)

    assert config_module.MAX_FIVE_DOC_ZIP_BYTES == 1
    assert config_module.MAX_DRAWING_BATCH_BYTES == 30 * 1024 * 1024


def test_cli_selectors_argument_accepts_local_json_path():
    from modules.cnipa_submit.cli import build_parser

    parsed = build_parser().parse_args(["--config", "filing.json", "--selectors", "D:/cnipa/cnipa_selectors.json"])
    assert parsed.selectors == "D:/cnipa/cnipa_selectors.json"


@pytest.mark.parametrize("confirm_text", [None, "确定"])
def test_optional_ipc_and_immediate_save_prompt_close_without_success_marker(
    page, tmp_path, confirm_text
):
    config, config_path = make_case(tmp_path, fee_reduction=False)
    config.pop("ipc_codes")
    config_path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    loaded = load_submission_config(config_path)

    selectors = json.loads(SELECTORS.read_text(encoding="utf-8"))
    selectors["application"]["fields"].pop("ipc_codes", None)
    selectors["application"].pop("draft_saved", None)
    selectors["application"].pop("add_contact", None)
    selectors["application"]["save_dialog_title"] = "提示"
    selectors["application"]["save_dialog_confirm_text"] = confirm_text
    # Only one HITL selector is present: the rest must be treated as optional.
    selectors["hitl"] = {"login_required": "#login-required"}
    selectors["contact_fields"] = {
        "name": "input[placeholder='请输入联系人姓名']",
        "phone": "input[placeholder='请输入联系人电话']",
        "email": "input[placeholder='请输入联系人邮箱']",
    }
    selectors_path = tmp_path / "selectors-without-optional-controls.json"
    selectors_path.write_text(json.dumps(selectors, ensure_ascii=False), encoding="utf-8")

    # Model the observed production form: no IPC field, no secondary confirm action,
    # and no post-save success marker.
    page.locator("#ipc-codes").evaluate("(element) => element.remove()")
    page.locator("#save-confirm").evaluate("(element) => element.remove()")
    page.locator("#save-success").evaluate("(element) => element.remove()")
    page.evaluate("window.closeOnNoRefreshClick = true")

    workflow = make_workflow(page, loaded, tmp_path, selectors_path=selectors_path)
    result = workflow.run()

    assert result["status"] == "draft_saved_dry_run"
    assert page.locator("#ipc-codes").count() == 0
    assert page.locator(".new-gs-message-box").is_hidden()
    assert page.locator("input[placeholder='请输入联系人姓名']").input_value() == "联系人甲"
    assert page.locator("input[placeholder='请输入联系人电话']").input_value() == "13800000000"
    assert page.locator("input[placeholder='请输入联系人邮箱']").input_value() == "test@example.invalid"
    state = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert state["current_step"] == "preflight_completed"


def test_ckeditor_waits_for_delayed_visible_editor(page, tmp_path):
    _, config_path = make_case(tmp_path, fee_reduction=False)
    loaded = load_submission_config(config_path)
    page.evaluate("window.delayEditorVisibility = true")
    workflow = make_workflow(page, loaded, tmp_path)

    result = workflow.run()

    assert result["status"] == "draft_saved_dry_run"
    for tab in ("claims", "description", "drawings", "abstract"):
        assert page.locator(f".tab-panel[data-tab='{tab}'] .ck-content.editor1").inner_html()


@pytest.mark.parametrize("suppress_toast", [False, True])
def test_save_without_dialog_accepts_success_toast_or_no_error(page, tmp_path, suppress_toast):
    _, config_path = make_case(tmp_path, fee_reduction=False)
    loaded = load_submission_config(config_path)
    page.evaluate(
        "(suppress) => { window.saveWithoutDialog = true; window.suppressSaveToast = suppress; }",
        suppress_toast,
    )
    workflow = make_workflow(page, loaded, tmp_path)

    result = workflow.run()

    assert result["status"] == "draft_saved_dry_run"
    assert workflow.state.has_step("draft_saved")
    assert page.locator(".new-gs-message-box").is_hidden()
    if suppress_toast:
        assert page.locator("#save-toast").is_hidden()
    else:
        assert page.locator("#save-toast").inner_text() == "保存成功"


@pytest.mark.parametrize("preview_before_save", [False, True])
def test_preview_navigation_returns_to_footer_before_saving(page, tmp_path, preview_before_save):
    _, config_path = make_case(tmp_path, fee_reduction=False)
    loaded = load_submission_config(config_path)
    selectors = json.loads(SELECTORS.read_text(encoding="utf-8"))
    selectors["application"]["preview_before_save"] = preview_before_save
    selectors_path = tmp_path / "preview-selectors.json"
    selectors_path.write_text(json.dumps(selectors, ensure_ascii=False), encoding="utf-8")
    page.evaluate("window.previewNavigates = true")
    workflow = make_workflow(page, loaded, tmp_path, selectors_path=selectors_path)

    result = workflow.run()

    assert result["status"] == "draft_saved_dry_run"
    assert "/gjsq/yulan" not in page.url
    assert page.locator("footer.pt-footer").is_visible()
    assert workflow.state.has_step("draft_saved")
    assert any("preview-validation" in path for path in workflow.state.screenshots)
    events = page.evaluate("window.actionEvents")
    if preview_before_save:
        assert events.index("preview-click") < events.index("save-click")
    else:
        assert events.index("save-click") < events.index("preview-click")


def test_default_modal_mapping_fills_extended_applicant_and_inventor_fields(page, tmp_path):
    config, config_path = make_case(tmp_path, fee_reduction=False)
    config["applicants"] = [{
        "name": "示例申请人",
        "english_name": "Example Applicant Ltd.",
        "applicant_type": "企业",
        "country_or_region": "中国",
        "id_type": "统一社会信用代码",
        "id_number": "91310000TEST000001",
        "residence": "中国大陆",
        "province_city": "北京市",
        "street_address": "海淀区学院路1号",
        "postal_code": "100000",
        "email": "filing@example.invalid",
        "phone": "010-12345678",
    }]
    config["inventors"] = [{
        "name": "示例发明人",
        "english_name": "Example Inventor",
        "nationality_or_region": "中国",
        "id_type": "居民身份证",
        "id_number": "110101199001010011",
    }]
    config_path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    loaded = load_submission_config(config_path)

    selectors = json.loads(SELECTORS.read_text(encoding="utf-8"))
    selectors["application"]["modal_forms"] = {
        "applicant": {
            "mode": "modal",
            "dialog_selector": ".el-dialog__wrapper.dw-80.gs-dialog",
            "title": "新增申请人",
            "form_selector": "form.el-form.demo-inline-form",
            "add_button_text": "新增",
            "save_button_text": "保 存",
        },
        "inventor": {
            "mode": "modal",
            "dialog_selector": ".el-dialog__wrapper.dw-80.gs-dialog",
            "title": "新增发明人",
            "form_selector": "form.el-form.dialog-form",
            "add_button_text": "新增",
            "save_button_text": "保 存",
        },
    }
    selectors_path = tmp_path / "default-label-selectors.json"
    selectors_path.write_text(json.dumps(selectors, ensure_ascii=False), encoding="utf-8")
    workflow = make_workflow(page, loaded, tmp_path, selectors_path=selectors_path)

    result = workflow.run()

    assert result["status"] == "draft_saved_dry_run"
    assert page.evaluate("window.savedApplicants")[0]["postal_code"] == "100000"
    assert page.evaluate("window.savedApplicantsExtended") == [{
        "english_name": "Example Applicant Ltd.",
        "country_or_region": "中国",
        "id_type": "统一社会信用代码",
        "id_number": "91310000TEST000001",
        "residence": "中国大陆",
        "province_city": "北京市",
        "street_address": "海淀区学院路1号",
        "email": "filing@example.invalid",
        "phone": "010-12345678",
    }]
    assert page.evaluate("window.savedInventorsExtended") == [{
        "english_name": "Example Inventor",
        "nationality_or_region": "中国",
        "id_type": "居民身份证",
    }]


def test_cli_timeout_can_be_set_by_flag_or_environment(monkeypatch):
    from modules.cnipa_submit.cli import build_parser

    monkeypatch.setenv("CNIPA_SUBMIT_TIMEOUT_MS", "31000")
    parser = build_parser()
    assert parser.parse_args(["--config", "filing.json"]).timeout_ms == 31000
    assert parser.parse_args(["--config", "filing.json", "--timeout-ms", "5000"]).timeout_ms == 5000
