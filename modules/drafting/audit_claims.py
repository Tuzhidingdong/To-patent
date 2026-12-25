#!/usr/bin/env python3
"""Run deterministic structural and legal-drafting checks on Chinese patent claims."""

import argparse
import json
import re
from dataclasses import dataclass
from pathlib import Path


CLAIM_START = re.compile(r"(?m)^\s*(\d+)\s*[.、．]\s*")
REFERENCE = re.compile(
    r"权利要求\s*((?:\d+\s*(?:[-—~～至]\s*\d+)?)(?:\s*(?:、|,|，|和|及|或)\s*\d+\s*(?:[-—~～至]\s*\d+)?)*)"
)
TERM_INTRO = re.compile(r"(?:所述|该)([\u4e00-\u9fffA-Za-z][\u4e00-\u9fffA-Za-z0-9_-]{1,20})")
PLACEHOLDER = re.compile(r"\[(?:TO CONFIRM|待确认|待补充|TODO)[^\]]*\]", re.IGNORECASE)
RATIO = re.compile(
    r"(?:固液比|液固比|液固质量比|质量比|摩尔比|体积比)\s*(?:为|等于|=|：|:)?\s*(\d+(?:\.\d+)?\s*[:：]\s*\d+(?:\.\d+)?)"
)
RATIO_UNIT = re.compile(r"(?:mg|g|kg|μg|ug)\s*/\s*(?:mL|ml|L|l|g|kg)\b", re.IGNORECASE)
VAGUE_EXCLUSION = re.compile(r"(?:不包括|不含|排除|避免|不采用)[^，。；;]{0,32}(?:高温|低温|焙烧|煅烧|烧结|酸性|碱性|高压|低压)")
OBJECTIVE_THRESHOLD = re.compile(r"(?:\d+(?:\.\d+)?\s*(?:℃|°C|K|MPa|kPa|Pa|bar|pH|%))", re.IGNORECASE)
PRECISE_VALUE = re.compile(r"(?<!\d)\d+\.\d{3,5}(?!\d)")
METHOD_TERMS = re.compile(r"(?:方法|工艺|制备|步骤|处理|操作)")
CHARACTERIZATION_TERMS = re.compile(r"(?:表征|测试|测得|比表面积|粒径|电导率|容量|峰位|晶格|间距|纯度|强度|含量|性能)")


@dataclass
class Finding:
    level: str
    claim: int | None
    code: str
    message: str


def split_claims(text: str) -> list[tuple[int, str]]:
    matches = list(CLAIM_START.finditer(text))
    claims = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        claims.append((int(match.group(1)), text[match.end():end].strip()))
    return claims


def references(body: str) -> list[int]:
    """Return every referenced claim, expanding ranges and Chinese list connectors."""
    result: set[int] = set()
    for match in REFERENCE.finditer(body):
        for token in re.findall(r"\d+\s*(?:[-—~～至]\s*\d+)?", match.group(1)):
            range_match = re.fullmatch(r"\s*(\d+)\s*(?:[-—~～至]\s*(\d+))?\s*", token)
            if not range_match:
                continue
            start = int(range_match.group(1))
            finish = int(range_match.group(2) or start)
            if finish - start > 100:
                continue
            result.update(range(start, finish + 1))
    return sorted(result)


def normalize(text: str) -> str:
    return re.sub(r"\s+", "", text)


def audit(text: str) -> list[Finding]:
    claims = split_claims(text)
    findings: list[Finding] = []
    if not claims:
        return [Finding("ERROR", None, "NO_CLAIMS", "未识别到以“1.”形式起始的权利要求。")]

    numbers = [number for number, _ in claims]
    expected = list(range(1, len(claims) + 1))
    if numbers != expected:
        findings.append(Finding("ERROR", None, "NUMBER_SEQUENCE", f"编号应连续为{expected}，实际为{numbers}。"))

    refs_by_claim = {number: references(body) for number, body in claims}
    for number, body in claims:
        compact = normalize(body)
        refs = refs_by_claim[number]
        if not body:
            findings.append(Finding("ERROR", number, "EMPTY", "权利要求正文为空。"))
            continue
        if PLACEHOLDER.search(body):
            findings.append(Finding("ERROR", number, "PLACEHOLDER", "正式权利要求中仍含待确认标记。"))
        if number == 1 and refs:
            findings.append(Finding("ERROR", number, "INDEPENDENT_REFERENCE", "权利要求1不应引用其他权利要求。"))
        if number > 1 and not refs:
            findings.append(Finding("WARNING", number, "NO_REFERENCE", "未检测到从属引用；确认其是否为另一项独立权利要求。"))
        for ref in refs:
            if ref >= number:
                findings.append(Finding("ERROR", number, "FORWARD_REFERENCE", f"引用了非在先权利要求{ref}。"))
            if ref not in refs_by_claim:
                findings.append(Finding("ERROR", number, "MISSING_REFERENCE", f"引用的权利要求{ref}不存在。"))

        # PRC Implementing Regulations, Article 22(2): a multiple dependent
        # claim may not serve as the basis for another multiple dependent claim.
        if len(refs) >= 2:
            for ref in refs:
                if len(refs_by_claim.get(ref, [])) >= 2:
                    findings.append(Finding(
                        "ERROR", number, "MULTIPLE_MULTIPLE_DEPENDENCY",
                        f"权利要求{number}为多项从属权利要求，并引用多项从属权利要求{ref}；"
                        "违反《专利法实施细则》第22条第2款“多引多”限制。"
                    ))

        if "其特征在于" not in compact:
            findings.append(Finding("WARNING", number, "TRANSITION", "未检测到“其特征在于”过渡语。"))
        if len(compact) < 25:
            findings.append(Finding("WARNING", number, "TOO_SHORT", "权利要求较短，确认是否完整限定技术方案。"))
        if re.search(r"(效果更好|性能优异|显著提高|大大提高|最佳|最优)", compact):
            findings.append(Finding("WARNING", number, "RESULT_LANGUAGE", "含结果或宣传性措辞，确认是否改为技术限定。"))

        if METHOD_TERMS.search(body):
            for ratio_match in RATIO.finditer(body):
                start, end = ratio_match.span(1)
                context = body[max(0, start - 18):min(len(body), end + 24)]
                if not RATIO_UNIT.search(context):
                    findings.append(Finding(
                        "ERROR", number, "UNITLESS_RATIO",
                        f"方法权利要求{number}中的比例“{ratio_match.group(1)}”未标明质量/体积单位；"
                        "请明确写为g/mL、g/g等可核验单位。"
                    ))
            for exclusion in VAGUE_EXCLUSION.finditer(body):
                if not OBJECTIVE_THRESHOLD.search(exclusion.group(0)):
                    findings.append(Finding(
                        "ERROR", number, "VAGUE_EXCLUSION",
                        f"权利要求{number}使用模糊排除式限定“{exclusion.group(0)}”，"
                        "缺少温度、压力或其他客观阈值。"
                    ))
            if CHARACTERIZATION_TERMS.search(body) and PRECISE_VALUE.search(body):
                findings.append(Finding(
                    "WARNING", number, "METHOD_SINGLE_POINT_RESULT",
                    f"权利要求{number}将精确单点表征值直接限定在方法权利要求中；"
                    "建议改为有依据的阈值区间，并将材料性能/表征指标放入产品权利要求。"
                ))

        searchable_basis = "".join(normalize(previous) for claim_no, previous in claims if claim_no < number)
        for term in sorted(set(TERM_INTRO.findall(body))):
            if term in {"方法", "装置", "设备", "系统", "步骤", "程序"}:
                continue
            if term not in searchable_basis and compact.find(term) <= 4:
                findings.append(Finding("WARNING", number, "ANTECEDENT_BASIS", f"术语“{term}”可能缺少清晰的前置基础。"))

    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("claims", type=Path, help="UTF-8 claims text file")
    parser.add_argument("--json", action="store_true", help="Output findings as JSON")
    args = parser.parse_args()
    findings = audit(args.claims.read_text(encoding="utf-8"))
    if args.json:
        print(json.dumps([finding.__dict__ for finding in findings], ensure_ascii=False, indent=2))
    elif not findings:
        print("PASS: 未发现结构性问题。")
    else:
        for finding in findings:
            location = f"权利要求{finding.claim}" if finding.claim else "整体"
            print(f"{finding.level}\t{location}\t{finding.code}\t{finding.message}")
        errors = sum(finding.level == "ERROR" for finding in findings)
        warnings = sum(finding.level == "WARNING" for finding in findings)
        print(f"\n汇总: {errors} 个错误, {warnings} 个警告")
    return 1 if any(finding.level == "ERROR" for finding in findings) else 0


if __name__ == "__main__":
    raise SystemExit(main())
