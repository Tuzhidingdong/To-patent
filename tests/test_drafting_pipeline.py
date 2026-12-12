from pathlib import Path

from modules.drafting.models import SourceDocument, PatentDraft
from modules.drafting.planner import build_invention_plan
from modules.drafting.writer import write_five_books
from modules.drafting.validator import count_abstract_characters


class StubAuditor:
    def __init__(self):
        self.queries = []

    def search(self, query, jurisdictions, limit=20):
        self.queries.append((query, tuple(jurisdictions), limit))
        return [{"jurisdiction": "CN", "publication_number": "CN000000A", "title": "示例现有技术"}]

    def incremental_search(self, query, jurisdictions, limit=20):
        return self.search(query, jurisdictions, limit)

    def review_claim_support(self, claims, evidence):
        return [{"claim": item, "supported": True} for item in claims]


def test_planner_separates_mechanism_from_technical_solution_and_searches():
    source = SourceDocument(
        path="paper.pdf",
        name="paper.pdf",
        kind="pdf",
        text=(
            "Title: Catalytic electrode process\n"
            "该方法包括将催化剂涂覆到电极基底并在惰性气氛下退火。\n"
            "电子转移机制解释了反应能垒降低的原因。"
        ),
        sha256="abc",
    )
    auditor = StubAuditor()
    plan = build_invention_plan([source], auditor=auditor)
    assert plan.audit_status == "COMPLETED"
    assert plan.protection_candidates
    assert plan.scientific_mechanisms
    assert len(auditor.queries) == len(plan.protection_candidates)
    assert all(item.results for item in plan.patent_searches)


def test_abstract_character_limit_counts_non_whitespace():
    assert count_abstract_characters("甲 乙\nA") == 3


def test_write_five_books_with_omml_and_300dpi_line_art(tmp_path: Path):
    draft = PatentDraft(
        title="示例材料制备方法",
        claims=["一种材料制备方法，其特征在于，包括混合和热处理步骤。"],
        description_paragraphs=["该方法包括将原料混合后进行热处理。"],
        abstract="本申请提供一种材料制备方法，包括混合和热处理步骤。",
        formulas=["E = hν"],
    )
    bundle = write_five_books(draft, tmp_path)
    assert all(Path(path).is_file() for path in [
        bundle.claims, bundle.description, bundle.abstract,
        bundle.drawings, bundle.abstract_drawing
    ])
    assert bundle.validation_report and bundle.validation_report.is_file()
    from modules.drafting.validator import count_omml_formulas
    assert count_omml_formulas(bundle.description) == 1
    from PIL import Image
    with Image.open(bundle.figure_files[0]) as image:
        assert image.mode == "1"
        assert image.info["dpi"][0] >= 299
    assert count_abstract_characters(draft.abstract) <= 300
