from __future__ import annotations

import json
import zipfile
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.shared import Pt

from modules.revision.engine import _extract_claims, _read_paragraph_texts, revise_docx
from modules.revision.models import RevisionEdit


class StubAuditor:
    def __init__(self):
        self.incremental_queries = []
        self.reviewed_claims = []

    def search(self, query, jurisdictions, limit=20):
        return []

    def incremental_search(self, query, jurisdictions, limit=20):
        self.incremental_queries.append(query)
        return []

    def review_claim_support(self, claims, evidence):
        self.reviewed_claims.extend(claims)
        return [{"claim": claim, "supported": True, "rationale": "supported by specification"} for claim in claims]


def _create_sample_docx(path: Path):
    document = Document()
    section = document.sections[0]
    section.header.paragraphs[0].text = "Original patent header"
    section.footer.paragraphs[0].text = "Original patent footer"

    paragraph = document.add_paragraph()
    run = paragraph.add_run("[0001] 原始技术方案包括材料A")
    run.bold = True
    run.font.name = "Arial"
    run.font.size = Pt(12)

    paragraph2 = document.add_paragraph()
    run2 = paragraph2.add_run("[0002] 原始工艺温度为100摄氏度")
    run2.italic = True

    paragraph3 = document.add_paragraph()
    paragraph3.add_run("权利要求书")

    paragraph4 = document.add_paragraph()
    paragraph4.add_run("1. 一种材料制备方法，其特征在于，包括材料A和热处理步骤。")

    formula_paragraph = document.add_paragraph()
    math = OxmlElement("m:oMath")
    math_run = OxmlElement("m:r")
    math_text = OxmlElement("m:t")
    math_text.text = "E = hν"
    math_run.append(math_text)
    math.append(math_run)
    formula_paragraph._p.append(math)

    document.save(path)


def _package_contents(path: Path):
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def test_three_edits_preserve_styles_numbering_formula_and_headers(tmp_path: Path):
    source = tmp_path / "original.docx"
    output = tmp_path / "revised.docx"
    _create_sample_docx(source)
    auditor = StubAuditor()

    edits = [
        RevisionEdit("材料A", "材料B", "根据原始实施例将材料名称规范化", paragraph_index=0),
        RevisionEdit("100摄氏度", "110摄氏度", "修正有原始记录支持的工艺温度", paragraph_index=1),
        RevisionEdit("热处理步骤", "热处理工序", "统一说明书与权利要求术语", paragraph_index=3),
    ]
    result = revise_docx(source, output, edits, auditor=auditor)

    assert output.is_file()
    assert result.revision_log.status == "APPROVED"
    assert len(result.revision_log.edits) == 3
    assert result.revision_log.package_integrity["valid"] is True
    assert len(auditor.incremental_queries) == 1
    assert len(auditor.reviewed_claims) == 1

    original_parts = _package_contents(source)
    revised_parts = _package_contents(output)
    assert set(original_parts) == set(revised_parts)
    for name in original_parts:
        if name != "word/document.xml":
            assert original_parts[name] == revised_parts[name]

    doc = Document(output)
    text = "\n".join(paragraph.text for paragraph in doc.paragraphs)
    assert "[0001]" in text and "[0002]" in text
    assert "材料B" in text and "110摄氏度" in text and "热处理工序" in text
    assert doc.paragraphs[0].runs[0].bold is True
    assert doc.paragraphs[1].runs[0].italic is True
    assert doc.sections[0].header.paragraphs[0].text == "Original patent header"
    assert doc.sections[0].footer.paragraphs[0].text == "Original patent footer"

    with zipfile.ZipFile(output) as archive:
        xml = archive.read("word/document.xml")
    assert b"oMath" in xml and b"E = h" in xml
    log = json.loads(result.log_path.read_text(encoding="utf-8"))
    assert log["edits"][0]["before"] == "材料A"
    assert log["edits"][0]["reason"] == "根据原始实施例将材料名称规范化"


def test_high_similarity_result_blocks_output_and_keeps_revision_log(tmp_path: Path):
    source = tmp_path / "original.docx"
    output = tmp_path / "blocked.docx"
    _create_sample_docx(source)

    class DuplicateAuditor(StubAuditor):
        def incremental_search(self, query, jurisdictions, limit=20):
            return [{
                "jurisdiction": "CN",
                "publication_number": "CN123456A",
                "title": "highly similar",
                "relevance_score": 0.99,
            }]

    import pytest
    from modules.revision.engine import RevisionAuditRejected

    with pytest.raises(RevisionAuditRejected):
        revise_docx(
            source, output,
            [RevisionEdit("材料A", "材料B", "supported correction", paragraph_index=0)],
            auditor=DuplicateAuditor(),
        )
    assert not output.exists()
    assert output.with_name("blocked.revision-log.json").is_file()



def test_extracts_one_independent_and_nine_dependent_claims_from_docx(tmp_path: Path):
    source = tmp_path / "ten-claims.docx"
    document = Document()
    document.add_paragraph("说明书")
    document.add_paragraph("本发明涉及一种材料制备方法。")
    document.add_paragraph("一、权利要求书")
    document.add_paragraph(
        "1. 一种材料制备方法，其特征在于，包括混合和热处理步骤。"
    )
    for number in range(2, 11):
        document.add_paragraph(
            f"{number}. 根据权利要求{number - 1}所述的材料制备方法，"
            f"其中步骤{number}包括对应的处理条件。"
        )
    document.save(source)

    extracted = _extract_claims(_read_paragraph_texts(source))

    assert len(extracted) == 10
    assert extracted[0].startswith("1.")
    assert extracted[1].startswith("2. 根据权利要求1所述")
    assert extracted[-1].startswith("10. 根据权利要求9所述")
