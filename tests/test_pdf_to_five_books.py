from __future__ import annotations

from pathlib import Path

from pypdf import PdfWriter
from pypdf.generic import (
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
)

from modules.drafting.planner import create_plan_from_files
from modules.drafting.writer import build_draft, write_five_books
from modules.drafting.source_reader import read_source_bundle


class StubAuditor:
    def search(self, query, jurisdictions, limit=20):
        return [{
            "jurisdiction": "US",
            "publication_number": "US2024000001A1",
            "title": "Catalytic electrode preparation",
            "abstract": "A coated electrode and thermal treatment process.",
            "url": "https://example.test/patent/US2024000001A1",
            "relevance_score": 0.23,
        }]

    def incremental_search(self, query, jurisdictions, limit=20):
        return self.search(query, jurisdictions, limit)

    def review_claim_support(self, claims, evidence):
        return [{"claim": claim, "supported": True} for claim in claims]


def _write_minimal_text_pdf(path: Path) -> None:
    """Create a small searchable PDF fixture using a built-in Helvetica font."""
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)

    font = DictionaryObject()
    font.update({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
        NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
    })
    font_ref = writer._add_object(font)

    font_resources = DictionaryObject()
    font_resources[NameObject("/F1")] = font_ref
    resources = DictionaryObject()
    resources[NameObject("/Font")] = font_resources
    page[NameObject("/Resources")] = resources

    lines = [
        "Title: Catalytic electrode process.",
        "The method comprises coating a catalyst on an electrode substrate and annealing under an inert atmosphere.",
        "Electron transfer mechanism explains the lower reaction energy barrier.",
    ]
    commands = []
    y = 740
    for line in lines:
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        commands.append(f"BT /F1 11 Tf 60 {y} Td ({escaped}) Tj ET")
        y -= 28

    stream = DecodedStreamObject()
    stream.set_data("\n".join(commands).encode("latin-1"))
    page[NameObject("/Contents")] = writer._add_object(stream)
    with path.open("wb") as handle:
        writer.write(handle)


def test_searchable_pdf_plus_supporting_information_generates_five_books(tmp_path: Path):
    paper = tmp_path / "paper.pdf"
    supporting = tmp_path / "supporting-information.txt"
    plan_report = tmp_path / "专利撰写规划与避重方案.docx"
    _write_minimal_text_pdf(paper)
    supporting.write_text(
        "The process includes heating the coated electrode at 350 C for 2 hours.",
        encoding="utf-8",
    )

    sources = read_source_bundle(paper, [supporting])
    assert sources[0].kind == "pdf"
    assert "catalyst" in sources[0].text
    assert sources[1].name == "supporting-information.txt"

    plan = create_plan_from_files(
        paper,
        supporting_paths=[supporting],
        output_path=plan_report,
        auditor=StubAuditor(),
    )
    assert plan.audit_status == "COMPLETED"
    assert plan.scientific_mechanisms
    assert plan.protection_candidates
    assert plan_report.is_file()

    bundle = write_five_books(build_draft(plan), tmp_path / "five-books")
    assert all(path.is_file() for path in (
        bundle.claims,
        bundle.description,
        bundle.abstract,
        bundle.drawings,
        bundle.abstract_drawing,
    ))
    assert bundle.validation_report and bundle.validation_report.is_file()
