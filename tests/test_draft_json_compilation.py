from __future__ import annotations

import json
import re
from pathlib import Path

from docx import Document
from PIL import Image

from modules.cnipa_submit.config import load_submission_config
from modules.drafting.cli import compile_draft_json
from modules.drafting.validator import count_omml_formulas


def _write_input(path: Path) -> Path:
    payload = {
        "title": "一种测试材料制备方法",
        "claims": [
            "一种材料制备方法，其特征在于，包括混合前驱体和热处理步骤。",
            "根据权利要求1所述的方法，其特征在于，所述热处理在惰性气氛下进行。"
        ],
        "description_paragraphs": [
            "[0008] 本申请涉及材料制备技术领域。",
            "所述方法包括混合前驱体并进行热处理。"
        ],
        "abstract": "本申请公开一种材料制备方法，包括混合前驱体和热处理步骤。",
        "formulas": ["E = h\\nu"],
        "drawings": [{
            "number": 1,
            "caption": "制备流程示意图",
            "orientation": "horizontal",
            "nodes": [
                {"id": "N1", "label": "前驱体混合"},
                {"id": "N2", "label": "热处理"},
                {"id": "N3", "label": "目标材料"}
            ],
            "edges": [{"from": "N1", "to": "N2"}, {"from": "N2", "to": "N3"}]
        }],
        "evidence_ledger": [{"id": "E001", "source_file": "paper.pdf", "source_locator": "p. 2"}]
    }
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def test_draft_json_compile_generates_cnipa_submission_template_and_assets(tmp_path):
    source = _write_input(tmp_path / "draft.json")
    output = tmp_path / "compiled"
    report = compile_draft_json(source, output)

    assert report["status"] == "COMPILED"
    for name in ("权利要求书.docx", "说明书.docx", "说明书摘要.docx", "说明书附图.docx", "摘要附图-预览.docx"):
        assert (output / "五书" / name).is_file()
    assert count_omml_formulas(output / "五书" / "说明书.docx") == 1

    doc = Document(output / "五书" / "说明书.docx")
    prefixes = [
        match.group(1)
        for paragraph in doc.paragraphs
        if (match := re.match(r"^\[(\d{4})\]", paragraph.text))
    ]
    assert prefixes == [f"{number:04d}" for number in range(1, len(prefixes) + 1)]

    assert {path.name for path in (output / "ckeditor").glob("*.html")} == {
        "claims.html", "description.html", "drawings.html", "abstract.html"
    }
    html_description = (output / "ckeditor" / "description.html").read_text(encoding="utf-8")
    assert "[0001]" in html_description and "[0002]" in html_description
    assert "[0008]" not in html_description
    drawing = output / "五书" / "figures" / "figure_1.jpg"
    tiff = output / "五书" / "figures" / "figure_1.tif"
    for asset in (drawing, tiff):
        assert asset.is_file()
        with Image.open(asset) as image:
            assert image.info["dpi"][0] >= 299 and image.info["dpi"][1] >= 299
            assert image.mode in {"1", "L"}

    template_path = output / "cnipa_submission.template.json"
    template = json.loads(template_path.read_text(encoding="utf-8"))
    assert set(template["ckeditor_content"]) == {"claims", "description", "drawings", "abstract"}
    assert template["human_review_required"] is True
    loaded = load_submission_config(template_path)
    assert loaded["invention_title"] == "一种测试材料制备方法"
    assert loaded["five_doc_mode"] == "ckeditor"
    assert len(loaded["drawings"]) == 1
    assert loaded["ckeditor_content"]["claims"].startswith("<p>1.")
    assert json.loads((output / "evidence-ledger.json").read_text(encoding="utf-8"))[0]["id"] == "E001"


def test_top_level_draft_json_cli_uses_deterministic_compiler(tmp_path, capsys):
    from modules.drafting.cli import main

    source = _write_input(tmp_path / "draft.json")
    output = tmp_path / "cli-output"
    assert main(["--draft-json", str(source), "--output-dir", str(output)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "COMPILED"
    assert (output / "cnipa_submission.template.json").is_file()



def test_draft_json_rejects_figure_without_disclosed_nodes_or_labels(tmp_path):
    from modules.drafting.cli import _drawings

    import pytest

    with pytest.raises(ValueError, match="must provide non-empty node_labels"):
        _drawings([{"number": 1, "caption": "未提供图形内容"}])


def test_draft_json_rejects_edges_that_reference_unknown_nodes(tmp_path):
    from modules.drafting.cli import _drawings

    import pytest

    with pytest.raises(ValueError, match="existing node ids"):
        _drawings([{
            "number": 1,
            "caption": "流程",
            "nodes": [{"id": "N1", "label": "输入"}],
            "edges": [{"from": "N1", "to": "N2"}]
        }])
