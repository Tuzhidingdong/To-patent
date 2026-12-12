from __future__ import annotations

import json
from pathlib import Path

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright

from modules.cnipa_submit.submit_workflow import CNIPASubmitWorkflow


ROOT = Path(__file__).resolve().parents[1]
SELECTORS = ROOT / "modules" / "cnipa_submit" / "selectors" / "cnipa_selectors.json"
HTML = ROOT / "tests" / "fixtures" / "cnipa_simulated_form.html"


def make_case(tmp_path: Path) -> tuple[dict, Path]:
    docs = {}
    for key in ("request", "description", "claims", "abstract", "abstract_drawing"):
        path = tmp_path / f"{key}.docx"
        path.write_bytes(b"simulated docx placeholder")
        docs[key] = str(path)
    drawing = tmp_path / "figure.png"
    drawing.write_bytes(b"simulated png placeholder")
    config = {
        "submission_id": "test-case",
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
        "five_documents": docs,
        "drawings": [{"key": "fig-1", "path": str(drawing), "black_and_white": True}],
    }
    config_path = tmp_path / "submission.json"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    return config, config_path


@pytest.fixture
def page():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        current = browser.new_page()
        current.set_content(HTML.read_text(encoding="utf-8"))
        yield current
        browser.close()


def test_local_simulated_form_fills_uploads_preflights_and_saves_draft(page, tmp_path):
    config, _ = make_case(tmp_path)
    state_path = tmp_path / "state.json"
    workflow = CNIPASubmitWorkflow(
        page, config, SELECTORS, state_path, tmp_path / "screenshots", dry_run=True
    )

    result = workflow.run()

    assert result["status"] == "draft_saved_dry_run"
    assert page.locator("#invention-title").input_value() == "模拟发明名称"
    assert page.locator("#ipc-codes").input_value() == "G06F 16/00; G06Q 10/00"
    assert page.locator("input[name='applicant_name']").nth(1).input_value() == "第二申请人"
    assert page.locator("input[name='inventor_name']").nth(1).input_value() == "第二发明人"
    assert page.locator("input[data-document='request']").input_value().endswith("request.docx")
    assert "模拟预检通过" in page.locator("#preflight-results").inner_text()
    assert page.locator("#draft-saved").is_visible()
    assert page.evaluate("window.formalSubmitClicked") is False
    state = json.loads(state_path.read_text(encoding="utf-8"))
    assert state["current_step"] == "draft_saved"
    assert set(state["uploaded_documents"]) == {
        "request", "description", "claims", "abstract", "abstract_drawing"
    }
    assert state["uploaded_drawings"] == ["fig-1"]
    assert result["screenshots"]


def test_interrupted_login_hitl_is_resumed_from_persisted_checkpoint(page, tmp_path):
    config, _ = make_case(tmp_path)
    page.locator("#login-required").evaluate("(node) => node.style.display = 'block'")
    state_path = tmp_path / "state.json"
    screenshots = tmp_path / "screenshots"

    def simulate_process_interruption(checkpoint, message, screenshot):
        raise RuntimeError("simulated process interruption")

    first = CNIPASubmitWorkflow(
        page, config, SELECTORS, state_path, screenshots,
        dry_run=True, hitl_handler=simulate_process_interruption
    )
    with pytest.raises(RuntimeError, match="simulated process interruption"):
        first.run()

    interrupted_state = json.loads(state_path.read_text(encoding="utf-8"))
    assert interrupted_state["pending_hitl"] == "login_identity_verification"

    resumed_calls = []

    def manual_login(checkpoint, message, screenshot):
        resumed_calls.append(checkpoint)
        assert Path(screenshot).is_file()
        page.locator("#manual-login").click()

    resumed = CNIPASubmitWorkflow(
        page, config, SELECTORS, state_path, screenshots,
        dry_run=True, hitl_handler=manual_login
    )
    result = resumed.run()

    assert resumed_calls == ["login_identity_verification"]
    assert result["status"] == "draft_saved_dry_run"
    final_state = json.loads(state_path.read_text(encoding="utf-8"))
    assert "login_identity_verification" in final_state["hitl_acknowledgements"]
    assert final_state["pending_hitl"] is None


def test_fee_reduction_and_signature_gates_pause_even_in_dry_run(page, tmp_path):
    config, _ = make_case(tmp_path)
    page.locator("#fee-reduction-required").evaluate("(node) => node.style.display = 'block'")
    page.locator("#signature-required").evaluate("(node) => node.style.display = 'block'")
    calls = []
    workflow = CNIPASubmitWorkflow(
        page, config, SELECTORS, tmp_path / "state.json", tmp_path / "screenshots",
        dry_run=True,
        hitl_handler=lambda checkpoint, message, screenshot: calls.append(checkpoint),
    )

    result = workflow.run()

    assert calls == ["fee_reduction_and_seal_review", "electronic_signature_or_ukey"]
    assert result["status"] == "draft_saved_dry_run"
    assert page.evaluate("window.formalSubmitClicked") is False


def test_live_mode_hands_off_final_submit_without_clicking_it(page, tmp_path):
    config, _ = make_case(tmp_path)
    calls = []
    workflow = CNIPASubmitWorkflow(
        page, config, SELECTORS, tmp_path / "state.json", tmp_path / "screenshots",
        dry_run=False,
        hitl_handler=lambda checkpoint, message, screenshot: calls.append(checkpoint),
    )

    result = workflow.run()

    assert result["status"] == "awaiting_human_finalization"
    assert "final_submission" in calls
    assert page.evaluate("window.formalSubmitClicked") is False
    assert workflow.state.current_step == "awaiting_human_finalization"

    resumed = CNIPASubmitWorkflow(
        page, config, SELECTORS, tmp_path / "state.json", tmp_path / "screenshots",
        dry_run=False,
        hitl_handler=lambda checkpoint, message, screenshot: pytest.fail(
            "Already acknowledged final handoff must not be triggered twice"
        ),
    )
    assert resumed.run()["status"] == "awaiting_human_finalization"


def test_interrupted_upload_checkpoint_can_resume_without_reuploading_completed_items(page, tmp_path):
    config, _ = make_case(tmp_path)
    state_path = tmp_path / "state.json"
    page.evaluate(
        """() => {
          window.uploadEvents = [];
          document.querySelectorAll('input[type=file]').forEach((node) =>
            node.addEventListener('change', () => window.uploadEvents.push(node.id || node.dataset.document))
          );
        }"""
    )
    workflow = CNIPASubmitWorkflow(
        page, config, SELECTORS, state_path, tmp_path / "screenshots", dry_run=True
    )
    workflow._handle_login_gate()
    workflow._open_application()
    workflow._fill_application_fields()
    workflow._upload_five_documents()
    before_resume = page.evaluate("window.uploadEvents.length")
    saved = json.loads(state_path.read_text(encoding="utf-8"))
    assert saved["current_step"] == "five_documents_uploaded"
    assert len(saved["uploaded_documents"]) == 5

    resumed = CNIPASubmitWorkflow(
        page, config, SELECTORS, state_path, tmp_path / "screenshots", dry_run=True
    )
    resumed._upload_five_documents()

    assert page.evaluate("window.uploadEvents.length") == before_resume
    assert resumed.state.has_step("fields_filled")
    assert set(resumed.state.uploaded_documents) == set(config["five_documents"])
