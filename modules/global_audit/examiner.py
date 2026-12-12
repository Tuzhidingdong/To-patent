"""Independent, strict patent examiner using a Chinese-law-oriented checklist."""

from __future__ import annotations

import re
from typing import Iterable

from .dedup import DedupEngine, DedupMatch, extract_technical_features
from .models import AuditFinding, AuditReport, PriorArtRecord, TechnicalProposal


class IndependentPatentExaminer:
    """Review a technical disclosure without reading drafting-session context."""

    def __init__(self, dedup_engine: DedupEngine | None = None):
        self.dedup_engine = dedup_engine or DedupEngine()

    def examine(
        self,
        proposal: TechnicalProposal,
        prior_art: Iterable[PriorArtRecord] = (),
        *,
        dedup_matches: list[DedupMatch] | None = None,
        search_status: list[dict] | None = None,
    ) -> AuditReport:
        records = list(prior_art)
        matches = dedup_matches if dedup_matches is not None else self.dedup_engine.compare(proposal, records)
        findings: list[AuditFinding] = []
        recommendations: list[str] = []
        features = extract_technical_features(proposal)

        self._check_novelty(records, matches, features, findings, recommendations)
        self._check_inventive_step(proposal, records, matches, features, findings, recommendations)
        self._check_industrial_applicability(proposal, findings, recommendations)
        self._check_support(proposal, findings, recommendations)
        self._check_formalities(proposal, findings, recommendations)

        statuses = list(search_status or [])
        successful_sources = sum(
            status.get("status") in {"ok", "available", "no_results"}
            for status in statuses
        )
        if not records:
            findings.append(AuditFinding(
                category="检索完整性",
                severity="unknown",
                title="未取得可用于实质比对的现有技术文献",
                analysis="当前没有归一化的专利文献可供权利要求逐项比对。门户入口可访问、检索无命中或接口需认证，均不能证明不存在相关现有技术。",
                evidence=[f"{item.get('provider')}: {item.get('status')}" for item in statuses],
                recommendation="补齐可访问的专利全文、摘要、权利要求和法律状态；在完成检索前，不应把新颖性视为已确认。",
                legal_basis="《专利法》第22条；《专利审查指南》关于现有技术检索与评价的规定",
            ))
            recommendations.append("在提交前补齐全球检索证据，尤其是独立权利要求对应的最接近现有技术。")
        elif statuses and successful_sources == 0:
            recommendations.append("所有自动检索源均未完成结构化检索；请通过保留的官方检索入口人工复核。")

        high_findings = sum(item.severity == "high" for item in findings)
        medium_findings = sum(item.severity == "medium" for item in findings)
        unknown_findings = sum(item.severity == "unknown" for item in findings)
        novelty_destroyed = any(
            item.category == "新颖性" and item.severity == "high" for item in findings
        )
        if novelty_destroyed or high_findings >= 2:
            conclusion = "风险过高拦截"
            summary = "发现足以阻碍直接提交的高风险事项。应先处理新颖性/权利要求支持等关键缺陷，再考虑提交。"
        elif high_findings or medium_findings or unknown_findings or not records:
            conclusion = "需规避修改"
            summary = "当前方案存在需要修改或补充证据的事项。该结论不等同于认定方案必然不具备授权条件。"
        else:
            conclusion = "建议提交"
            summary = "在当前提供的技术交底和检索证据范围内，未发现明确的高风险障碍；正式提交前仍须完成代理师核验。"

        if not recommendations:
            recommendations.append("保持独立权利要求的技术特征、说明书实施方式与有益效果之间的一致对应。")
        limitations = [
            "本模块是规则化辅助预审，不等同于国家知识产权局或其他专利局的正式审查决定。",
            "自动检索受数据库覆盖、网页结构、认证、配额、语言和公开时滞影响；未检索到不代表不存在。",
            "没有配置语义向量模型时，语义相似度字段保持为空，不能将关键词重叠分数误称为语义分数。",
            "新颖性与创造性判断受权利要求解释、优先权日、公开日、同族/抵触申请及法律状态影响，需要人工核验。",
        ]
        return AuditReport(
            proposal_title=proposal.title,
            conclusion=conclusion,
            executive_summary=summary,
            findings=findings,
            prior_art=records,
            search_status=statuses,
            dedup_summary=self.dedup_engine.summarize(matches),
            recommendations=list(dict.fromkeys(recommendations)),
            independent_review=True,
            limitations=limitations,
        )

    def _check_novelty(self, records, matches, features, findings, recommendations) -> None:
        if not records or not features:
            return
        by_number = {record.canonical_publication_number: record for record in records}
        top = matches[0] if matches else None
        if not top:
            return
        record = by_number.get("".join(ch for ch in top.publication_number.upper() if ch.isalnum()))
        matched = [item for item in top.feature_matches if item.matched]
        coverage = len(matched) / max(1, len(features))
        evidence = [
            f"{item.proposed_feature} ↔ {item.best_prior_art_evidence}"
            for item in matched[:8] if item.best_prior_art_evidence
        ]
        if coverage >= 0.85:
            findings.append(AuditFinding(
                category="新颖性", severity="high",
                title="单篇现有技术可能覆盖大部分独立权利要求特征",
                analysis=(
                    "按当前文本相似性启发式，最接近文献覆盖了所抽取核心特征的 "
                    f"{coverage:.0%}。若该文献在相关申请日之前已构成现有技术，且经权利要求解释确认其直接、无歧义地公开全部技术特征，则独立权利要求可能不具备新颖性。"
                ),
                evidence=evidence or [f"最接近文献：{top.publication_number} {top.title}"],
                recommendation="逐项核验公开文本、优先权日和公开日；若确有完整公开，应把真实区别技术特征写入独立权利要求，不能只改名称或效果表述。",
                legal_basis="《专利法》第22条第2款",
            ))
            recommendations.append("围绕最接近文献逐项确认独立权利要求是否存在至少一个实质区别技术特征。")
        elif coverage >= 0.45:
            findings.append(AuditFinding(
                category="新颖性", severity="medium",
                title="独立权利要求与单篇现有技术存在较多相同特征",
                analysis=f"最高单篇特征覆盖率约为 {coverage:.0%}，尚不足以据此认定缺乏新颖性，但需要核对每项特征的原文公开位置和技术含义。",
                evidence=evidence or [f"相关文献：{top.publication_number} {top.title}"],
                recommendation="制作权利要求特征对照表，区分明示公开、隐含公开和仅属相似但技术含义不同的特征。",
                legal_basis="《专利法》第22条第2款",
            ))
        else:
            findings.append(AuditFinding(
                category="新颖性", severity="low",
                title="当前检索样本未显示单篇文献完整覆盖核心特征",
                analysis=f"最高单篇特征覆盖率约为 {coverage:.0%}。这不是新颖性结论，仍需验证完整权利要求文本及文献时间效力。",
                evidence=evidence,
                recommendation="保留检索式、原始文献和公开时间证据，并继续查找同族、引证文献及中文/英文同义表达。",
                legal_basis="《专利法》第22条第2款",
            ))

    def _check_inventive_step(self, proposal, records, matches, features, findings, recommendations) -> None:
        if not records or not matches:
            return
        top = matches[0]
        candidate = next(
            (record for record in records if record.canonical_publication_number ==
             "".join(ch for ch in top.publication_number.upper() if ch.isalnum())),
            None,
        )
        if not candidate:
            return
        covered = [item.proposed_feature for item in top.feature_matches if item.matched]
        distinguishing = [feature for feature in features if feature not in covered]
        other_matches = matches[1:5]
        combination_support = [
            item for item in other_matches
            if item.feature_coverage >= 0.35 and item.overall_similarity >= 0.30
        ]
        problem = proposal.technical_problem or "解决本领域相关技术问题并取得可验证的技术效果"
        analysis = [
            "三步法初步分析：",
            f"1. 确定最接近现有技术：{candidate.publication_number}，{candidate.title or '标题缺失'}。",
            "2. 确定区别特征：" + ("；".join(distinguishing) if distinguishing else "当前文本抽取未识别出明显区别特征。"),
            f"3. 客观技术问题暂定为：{problem}。",
        ]
        if combination_support:
            analysis.append(
                "其他检索文献也出现部分相关特征，存在组合启示的核查必要；仅凭特征共现不能直接等同于显而易见。"
            )
            severity = "medium" if distinguishing else "high"
        else:
            analysis.append(
                "当前样本未提供充分的组合启示证据；仍需核对区别特征是否解决技术问题、是否产生预料不到的技术效果，以及本领域技术人员是否有动机组合。"
            )
            severity = "low" if distinguishing else "medium"
        evidence = [f"D1：{candidate.publication_number}；已匹配特征 {len(covered)}/{max(1, len(features))}"]
        evidence.extend(f"组合线索：{item.publication_number}（特征覆盖 {item.feature_coverage:.0%}）"
                        for item in combination_support)
        findings.append(AuditFinding(
            category="创造性", severity=severity,
            title="按最接近现有技术开展创造性三步法初审",
            analysis="\n".join(analysis),
            evidence=evidence,
            recommendation=(
                "补充区别特征带来的可验证技术效果和对比数据；对于已知特征组合，说明为何现有技术没有给出相应技术启示，"
                "并避免仅以用途、目的或效果替代结构/步骤限定。"
            ),
            legal_basis="《专利法》第22条第3款；《专利审查指南》创造性判断三步法",
        ))
        recommendations.append("围绕最接近现有技术补强区别特征、客观技术问题、技术效果和非显而易见性的论证链条。")

    def _check_industrial_applicability(self, proposal, findings, recommendations) -> None:
        statement = " ".join([
            proposal.industrial_applicability, proposal.utility_statement,
            proposal.beneficial_effects, proposal.description,
        ]).strip()
        if not statement or len(statement) < 20:
            findings.append(AuditFinding(
                category="实用性", severity="medium",
                title="工业适用性/实用性证据不足",
                analysis="技术交底未充分说明方案能够制造或使用、能够产生积极效果及其可重复实施方式。",
                recommendation="补充至少一个可实施实施例、应用场景、关键参数范围和可观察的技术效果；说明如何在产业上制造或使用。",
                legal_basis="《专利法》第22条第4款",
            ))
            recommendations.append("补充工业适用性、可重复实施方式及可验证技术效果。")
        else:
            findings.append(AuditFinding(
                category="实用性", severity="low",
                title="已提供用途或效果描述，仍需核验可实施性",
                analysis="输入包含应用/效果描述，但自动审查无法证明其真实可重复性；应由实施例和数据支撑。",
                evidence=[statement[:500]],
                recommendation="确保实施例的原料、步骤、条件和结果可重复，避免只给出愿景式用途。",
                legal_basis="《专利法》第22条第4款",
            ))

    def _check_support(self, proposal, findings, recommendations) -> None:
        claims = proposal.independent_claims
        description = " ".join([
            proposal.technical_solution, proposal.description, proposal.beneficial_effects,
        ])
        if not claims:
            findings.append(AuditFinding(
                category="权利要求支持", severity="high",
                title="缺少权利要求文本",
                analysis="无法评价权利要求是否清楚、简要并以说明书为依据。",
                recommendation="提供至少一项独立权利要求，并在说明书中记载其技术特征及实现方式。",
                legal_basis="《专利法》第26条第4款",
            ))
            recommendations.append("补充权利要求书和与之对应的说明书内容。")
            return
        for index, claim in enumerate(claims, start=1):
            claim_tokens = _meaningful_tokens(claim)
            description_tokens = _meaningful_tokens(description)
            coverage = len(claim_tokens & description_tokens) / max(1, len(claim_tokens))
            if coverage < 0.30:
                severity = "high"
            elif coverage < 0.55:
                severity = "medium"
            else:
                severity = "low"
            findings.append(AuditFinding(
                category="权利要求支持", severity=severity,
                title=f"独立权利要求 {index} 的说明书支持检查",
                analysis=f"基于词项覆盖的初步检查约为 {coverage:.0%}。此值只用于定位可能缺少记载的特征，不取代技术含义和概括范围判断。",
                evidence=[f"权利要求文本：{claim[:600]}"],
                recommendation=(
                    "逐项在说明书中补足对应结构、步骤、参数范围和可选实施方式；对于概括性上位概念，说明其覆盖范围有充分实施例支持。"
                    if coverage < 0.55 else
                    "人工确认每个限定特征均有直接、明确的说明书依据，且修改未超出原始公开范围。"
                ),
                legal_basis="《专利法》第26条第4款；必要时同时核验第26条第3款的充分公开要求",
            ))
            if severity in {"high", "medium"}:
                recommendations.append(f"补强独立权利要求 {index} 中各技术特征在说明书中的逐项依据。")

    def _check_formalities(self, proposal, findings, recommendations) -> None:
        issues = list(proposal.formal_issues)
        claims = proposal.claims
        if not claims:
            issues.append("未提供权利要求书")
        for index, claim in enumerate(claims, start=1):
            if not claim.strip():
                issues.append(f"第{index}项权利要求为空")
            if index > 1:
                references = [int(value) for value in re.findall(r"权利要求\s*(\d+)", claim)]
                if any(value >= index for value in references):
                    issues.append(f"第{index}项权利要求引用了自身或在后的权利要求")
            if claim.strip() and not re.match(r"^\s*\d+\s*[.、)]", claim):
                issues.append(f"第{index}项权利要求缺少规范编号")
        if not proposal.title:
            issues.append("缺少发明名称")
        if not proposal.description:
            issues.append("未提供说明书文本")
        if issues:
            findings.append(AuditFinding(
                category="形式规范", severity="medium",
                title="申请文件存在需要核对的形式/结构问题",
                analysis="自动规则检测到以下问题：" + "；".join(dict.fromkeys(issues)),
                evidence=list(dict.fromkeys(issues)),
                recommendation="按专利请求书、说明书、权利要求书、摘要及附图要求逐项校对名称、编号、引用关系、术语一致性和文件组成。",
                legal_basis="《专利法》第26条及《专利法实施细则》《专利审查指南》关于申请文件的规定",
            ))
            recommendations.append("完成说明书、权利要求书、摘要及附图的形式一致性校对。")
        else:
            findings.append(AuditFinding(
                category="形式规范", severity="low",
                title="基础形式规则未发现明显异常",
                analysis="输入通过了本模块的基础编号、引用和必填项检查；仍需核对法定格式、附图标记和电子申请文件规范。",
                recommendation="提交前以最新官方表格和电子申请要求复核。",
                legal_basis="《专利法》第26条及相关实施细则",
            ))


def _meaningful_tokens(text: str) -> set[str]:
    english = set(re.findall(r"[a-zA-Z][a-zA-Z0-9-]{1,}", text.casefold()))
    chinese = set()
    for chunk in re.findall(r"[\u4e00-\u9fff]+", text):
        if len(chunk) == 1:
            chinese.add(chunk)
        else:
            chinese.update(chunk[i:i + 2] for i in range(len(chunk) - 1))
    return english | chinese
