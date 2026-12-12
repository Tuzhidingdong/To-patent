"""Invention planning, mechanism/technical-solution separation, and prior-art search."""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Sequence

from core.audit_protocol import (
    AuditIntegrationError,
    PatentAuditGateway,
    normalize_patent_record,
    load_global_audit_gateway,
)
from .models import InventionPlan, PatentSearchItem, SourceDocument, TechnicalFeature
from .source_reader import read_source_bundle


_MECHANISM_PATTERNS = (
    r"\b(mechanism|pathway|electron transfer|charge transfer|reaction route|"
    r"active site|energy barrier|density of states|orbital|molecular dynamics)\b",
    r"(机理|机制|反应路径|电子转移|电荷转移|能垒|态密度|轨道|活性位点|吸附能|"
    r"反应动力学|分子动力学)",
)
_TECHNICAL_PATTERNS = (
    r"\b(prepar(?:e|ation)|synthesi[sz]e|fabricat(?:e|ion)|process|method|"
    r"apparatus|device|composition|coating|electrode|reactor|temperature|"
    r"pressure|concentration|flow rate|step)\b",
    r"(制备|合成|制造|工艺|方法|装置|设备|器件|组合物|材料|涂层|电极|反应器|"
    r"温度|压力|浓度|流量|步骤|组分|质量比|摩尔比|粒径|厚度)",
)
_ACTIONABLE_PATTERNS = (
    r"\b(comprises?|including|prepared by|formed by|is deposited|is coated|"
    r"heating|mixing|annealing|sintering|measuring|controlling)\b",
    r"(包括|由.+组成|通过.+制备|将.+加入|将.+涂覆|沉积|混合|退火|烧结|加热|检测|测量|控制|"
    r"步骤|其特征在于)",
)
_CATEGORY_PATTERNS = {
    "material": r"(材料|组分|合金|复合物|催化剂|电极材料|涂层|composition|alloy|composite|catalyst)",
    "process": r"(工艺|制备|退火|沉积|烧结|涂覆|热处理|步骤|process|anneal|deposition|sinter|coating)",
    "method": r"(方法|测量|检测|控制|运行|操作|method|measure|detect|control|operate)",
    "apparatus": r"(装置|设备|系统|反应器|器件|apparatus|device|system|reactor)",
}
_FORMULA_PATTERN = re.compile(
    r"^(?:[A-Za-zΑ-ω][\w₀-₉⁺⁻().{}^]*\s*(?:=|≤|≥|≈|≃|→)\s*.+|"
    r".*\\(?:frac|sum|int|sqrt)\b.*)$"
)


def _split_sentences(text: str) -> list[str]:
    chunks = re.split(r"(?<=[。！？.!?;；])\s*|\n+", text)
    return [re.sub(r"\s+", " ", item).strip(" \t-•") for item in chunks if len(item.strip()) >= 12]


def _matches_any(text: str, patterns: Sequence[str]) -> bool:
    return any(re.search(pattern, text, re.IGNORECASE) for pattern in patterns)


def _classify_category(text: str) -> str:
    for category, pattern in _CATEGORY_PATTERNS.items():
        if re.search(pattern, text, re.IGNORECASE):
            return category
    return "method"


def _title_from_sources(sources: Sequence[SourceDocument]) -> str:
    for line in sources[0].text.splitlines()[:20]:
        clean = re.sub(r"^\s*(title|题目|标题)\s*[:：]\s*", "", line, flags=re.I).strip()
        if clean and len(clean) <= 100 and not clean.endswith((".", "。")):
            return clean
    return Path(sources[0].name).stem.replace("_", " ").replace("-", " ")


def _keywords(text: str) -> list[str]:
    tokens = re.findall(r"[\u4e00-\u9fff]{2,}|[A-Za-z][A-Za-z0-9-]{2,}", text)
    stop = {"本发明", "本研究", "实验结果", "研究结果", "according", "results", "method"}
    seen: set[str] = set()
    output: list[str] = []
    for token in tokens:
        normalized = token.lower()
        if normalized not in stop and normalized not in seen:
            output.append(token)
            seen.add(normalized)
    return output[:12]


def _extract_formulae(sources: Sequence[SourceDocument]) -> list[str]:
    formulae: list[str] = []
    seen: set[str] = set()
    for source in sources:
        for line in source.text.splitlines():
            candidate = line.strip().strip("$").strip()
            if 4 <= len(candidate) <= 200 and _FORMULA_PATTERN.match(candidate):
                if candidate not in seen:
                    formulae.append(candidate)
                    seen.add(candidate)
    return formulae


def _feature_query(feature: TechnicalFeature) -> str:
    keywords = _keywords(feature.text)
    return " ".join(keywords[:8]) if keywords else feature.text[:180]


def _search_one(
    auditor: PatentAuditGateway,
    feature: TechnicalFeature,
    jurisdictions: Sequence[str],
    limit: int,
) -> PatentSearchItem:
    query = _feature_query(feature)
    raw_results = auditor.search(query, jurisdictions=jurisdictions, limit=limit)
    records = tuple(
        {
            "jurisdiction": record.jurisdiction,
            "publication_number": record.publication_number,
            "title": record.title,
            "abstract": record.abstract,
            "url": record.url,
            "applicant": record.applicant,
            "publication_date": record.publication_date,
            "relevance_score": record.relevance_score,
        }
        for record in (normalize_patent_record(item) for item in (raw_results or ()))
    )
    return PatentSearchItem(query=query, feature=feature.text, results=records)


def build_invention_plan(
    sources: Sequence[SourceDocument],
    auditor: PatentAuditGateway | None = None,
    jurisdictions: Sequence[str] = ("CN", "WO", "US", "EP", "JP", "KR"),
    search_limit: int = 15,
    max_workers: int = 8,
    allow_offline: bool = False,
    browser_search: bool | None = None,
    browser_cdp_url: str | None = None,
    browser_user_data_dir: str | None = None,
    browser_headed: bool | None = None,
) -> InventionPlan:
    """Build an invention plan and search candidate technical features concurrently."""
    if not sources:
        raise ValueError("At least one source document is required.")
    if search_limit < 1:
        raise ValueError("search_limit must be positive.")

    combined: list[tuple[str, str]] = []
    for document in sources:
        combined.extend((sentence, document.name) for sentence in _split_sentences(document.text))

    mechanisms: list[str] = []
    features: list[TechnicalFeature] = []
    for sentence, source_name in combined:
        is_mechanism = _matches_any(sentence, _MECHANISM_PATTERNS)
        is_technical = _matches_any(sentence, _TECHNICAL_PATTERNS)
        actionable = _matches_any(sentence, _ACTIONABLE_PATTERNS)
        if is_mechanism:
            mechanisms.append(sentence)
        # A mechanism-only explanation cannot become a claim candidate merely
        # because it mentions a catalyst/electrode/material in passing.
        if is_technical and (actionable or not is_mechanism):
            features.append(
                TechnicalFeature(
                    category=_classify_category(sentence),
                    text=sentence,
                    source=source_name,
                    confidence=0.72 if actionable else 0.55,
                )
            )

    feature_map: dict[str, TechnicalFeature] = {}
    for feature in features:
        key = re.sub(r"\W+", "", feature.text).lower()
        feature_map.setdefault(key, feature)
    features = list(feature_map.values())

    limitations: list[str] = []
    protection_candidates = list(features)
    if not protection_candidates:
        limitations.append(
            "未识别到明确的材料、工艺、方法或装置特征；请补充可实施的技术方案，"
            "不能仅凭科学机理起草独立权利要求。"
        )
    if not mechanisms:
        limitations.append("未识别到独立的科学机理描述；有益效果需由原始数据或说明补强。")

    plan = InventionPlan(
        title=_title_from_sources(sources),
        source_documents=list(sources),
        scientific_mechanisms=list(dict.fromkeys(mechanisms)),
        technical_features=features,
        protection_candidates=protection_candidates,
        limitations=limitations,
        formulae=_extract_formulae(sources),
    )

    if auditor is None:
        try:
            auditor = load_global_audit_gateway(
                browser_search=browser_search,
                browser_cdp_url=browser_cdp_url,
                browser_user_data_dir=browser_user_data_dir,
                browser_headed=browser_headed,
            )
        except AuditIntegrationError:
            if not allow_offline:
                raise
            plan.audit_status = "NOT_RUN_OFFLINE"
            plan.limitations.append(
                "未运行全球专利检索：global_audit 网关不可用。该规划不是避重结论。"
            )
            return plan

    if not protection_candidates:
        plan.audit_status = "NOT_RUN_NO_TECHNICAL_FEATURES"
        return plan

    results: list[PatentSearchItem] = []
    failures: list[str] = []
    workers = max(1, min(max_workers, len(protection_candidates)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        future_map = {
            pool.submit(_search_one, auditor, feature, jurisdictions, search_limit): feature
            for feature in protection_candidates
        }
        for future in as_completed(future_map):
            try:
                results.append(future.result())
            except Exception as exc:
                failures.append(f"{future_map[future].category}: {exc}")

    feature_order = {feature.text: index for index, feature in enumerate(protection_candidates)}
    results.sort(key=lambda item: feature_order.get(item.feature, 10**9))
    plan.patent_searches = results
    plan.audit_status = "COMPLETED" if not failures else "PARTIAL_FAILURE"
    if failures:
        plan.limitations.append(
            "部分全球专利检索失败，不能将本规划视为完整查重： " + " | ".join(failures)
        )
        raise AuditIntegrationError(
            "全球专利检索未完整完成；请修复检索适配器后重试。详情：" + "; ".join(failures)
        )
    return plan


def write_planning_report(plan: InventionPlan, output_path: str | Path) -> Path:
    try:
        from docx import Document
    except ImportError as exc:
        raise RuntimeError("Writing a planning report requires python-docx.") from exc

    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()
    doc.add_heading("专利撰写规划与避重方案", 0)
    doc.add_paragraph(f"拟申请主题：{plan.title}")
    doc.add_paragraph(f"全球检索状态：{plan.audit_status}")

    doc.add_heading("一、科学机理（仅作为技术原理或有益效果）", level=1)
    if plan.scientific_mechanisms:
        for item in plan.scientific_mechanisms:
            doc.add_paragraph(item, style="List Bullet")
    else:
        doc.add_paragraph("未从当前材料中识别到独立机理陈述。")

    doc.add_heading("二、可保护技术方案候选", level=1)
    if plan.protection_candidates:
        for item in plan.protection_candidates:
            doc.add_paragraph(f"[{item.category}] {item.text}（来源：{item.source}）", style="List Bullet")
    else:
        doc.add_paragraph("未识别到可直接作为权利要求基础的技术特征。")

    doc.add_heading("三、全球专利检索命中与避重提示", level=1)
    if not plan.patent_searches:
        doc.add_paragraph("没有已完成的全球专利检索记录；不得据此认定不存在现有技术。")
    for search in plan.patent_searches:
        doc.add_heading(f"检索式：{search.query}", level=2)
        if not search.results:
            doc.add_paragraph("当前检索式未返回命中（仅表示本次检索结果为空）。")
        for hit in search.results:
            line = " | ".join(
                value for value in (
                    hit.get("jurisdiction", ""),
                    hit.get("publication_number", ""),
                    hit.get("title", ""),
                    hit.get("publication_date", ""),
                ) if value
            )
            doc.add_paragraph(line or "未提供专利元数据", style="List Bullet")
            if hit.get("url"):
                doc.add_paragraph(str(hit["url"]))
            if hit.get("abstract"):
                doc.add_paragraph(str(hit["abstract"])[:1200])

    doc.add_heading("四、撰写与避重策略", level=1)
    doc.add_paragraph(
        "独立权利要求应围绕能够实施、可验证的材料组成、制备工艺、方法步骤或装置结构组织；"
        "科学机理仅用于解释技术效果，除非其本身对应可实施且得到说明书支持的技术特征。"
    )
    doc.add_paragraph(
        "对检索命中逐项比对必要技术特征，优先通过真实、可追溯的结构/参数/工艺差异限定保护范围；"
        "禁止仅为规避相似文本而引入原始材料未披露的数值或步骤。"
    )

    doc.add_heading("五、材料缺口与审查风险", level=1)
    if plan.limitations:
        for item in plan.limitations:
            doc.add_paragraph(item, style="List Bullet")
    else:
        doc.add_paragraph("当前自动化检查未发现资料提取或检索执行层面的缺口；仍需人工法律审查。")

    doc.add_paragraph(
        "声明：本报告是技术检索与撰写辅助，不构成专利授权前景、自由实施或法律意见。"
    )
    doc.save(target)
    return target


def create_plan_from_files(
    paper_path: str | Path,
    supporting_paths: Sequence[str | Path] = (),
    output_path: str | Path = "专利撰写规划与避重方案.docx",
    auditor: PatentAuditGateway | None = None,
    allow_offline: bool = False,
    browser_search: bool | None = None,
    browser_cdp_url: str | None = None,
    browser_user_data_dir: str | None = None,
    browser_headed: bool | None = None,
) -> InventionPlan:
    sources = read_source_bundle(paper_path, supporting_paths)
    plan = build_invention_plan(
        sources,
        auditor=auditor,
        allow_offline=allow_offline,
        browser_search=browser_search,
        browser_cdp_url=browser_cdp_url,
        browser_user_data_dir=browser_user_data_dir,
        browser_headed=browser_headed,
    )
    write_planning_report(plan, output_path)
    return plan
