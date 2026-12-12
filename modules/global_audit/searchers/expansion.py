"""Deterministic Chinese-English expansion with an injectable translator."""

from __future__ import annotations

from collections.abc import Callable, Iterable


DEFAULT_BILINGUAL_TERMS = {
    "神经网络": "neural network",
    "机器学习": "machine learning",
    "深度学习": "deep learning",
    "电池": "battery",
    "锂离子电池": "lithium-ion battery",
    "电极": "electrode",
    "电解质": "electrolyte",
    "催化剂": "catalyst",
    "催化": "catalysis",
    "涂层": "coating",
    "薄膜": "thin film",
    "传感器": "sensor",
    "无线传感器": "wireless sensor",
    "无线通信": "wireless communication",
    "图像处理": "image processing",
    "数据处理": "data processing",
    "热管理": "thermal management",
    "散热": "heat dissipation",
    "流体": "fluid",
    "复合材料": "composite material",
    "增材制造": "additive manufacturing",
    "3D打印": "3D printing",
    "solar cell": "太阳能电池",
    "fuel cell": "燃料电池",
    "semiconductor": "半导体",
    "semiconductor device": "半导体器件",
    "wireless sensor network": "无线传感器网络",
    "battery management": "电池管理",
    "thermal conductivity": "导热系数",
}


def expand_bilingual_keywords(
    terms: Iterable[str],
    *,
    translator: Callable[[str, str, str], str | None] | None = None,
) -> list[str]:
    """Expand terms into both Chinese and English without inventing translations.

    A caller may inject a translation provider callable. The local glossary is
    deterministic and works offline; unknown terms are retained as-is unless an
    explicit translator is supplied.
    """
    glossary = dict(DEFAULT_BILINGUAL_TERMS)
    glossary.update({value.casefold(): key for key, value in DEFAULT_BILINGUAL_TERMS.items()})
    expanded: list[str] = []
    seen: set[str] = set()

    def add(value: str | None) -> None:
        value = (value or "").strip()
        key = value.casefold()
        if value and key not in seen:
            seen.add(key)
            expanded.append(value)

    for raw in terms:
        term = str(raw or "").strip()
        if not term:
            continue
        add(term)
        translation = glossary.get(term.casefold())
        if not translation and translator:
            for source, target in (("zh", "en"), ("en", "zh")):
                try:
                    translation = translator(term, source, target)
                except Exception:
                    translation = None
                if translation and translation.strip().casefold() != term.casefold():
                    break
        add(translation)
    return expanded
