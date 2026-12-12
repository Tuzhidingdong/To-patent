"""Multi-dimensional prior-art similarity and feature-by-feature comparison."""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import asdict, dataclass
from typing import Callable, Iterable, Sequence

from .models import PriorArtRecord, TechnicalProposal


EmbeddingProvider = Callable[[Sequence[str]], Sequence[Sequence[float]]]


@dataclass(slots=True)
class FeatureMatch:
    proposed_feature: str
    best_prior_art_evidence: str
    overlap: float
    matched: bool


@dataclass(slots=True)
class DedupMatch:
    publication_number: str
    title: str
    source: str
    keyword_overlap: float
    semantic_similarity: float | None
    feature_coverage: float
    overall_similarity: float
    risk_band: str
    feature_matches: list[FeatureMatch]


def _tokens(text: str) -> set[str]:
    normalized = unicodedata.normalize("NFKC", str(text or "")).casefold()
    english = re.findall(r"[a-z][a-z0-9-]{1,}|[0-9]+", normalized)
    chinese_chunks = re.findall(r"[\u4e00-\u9fff]+", normalized)
    tokens = set(english)
    for chunk in chinese_chunks:
        if len(chunk) == 1:
            tokens.add(chunk)
        else:
            tokens.update(chunk[index:index + 2] for index in range(len(chunk) - 1))
            # Preserve longer technical terms as tokens as well.
            if len(chunk) <= 8:
                tokens.add(chunk)
    return {token for token in tokens if token not in {"the", "and", "for", "with", "的", "与", "及"}}


def _jaccard(left: str, right: str) -> float:
    a, b = _tokens(left), _tokens(right)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right) or not left:
        return 0.0
    dot = sum(float(a) * float(b) for a, b in zip(left, right))
    left_norm = math.sqrt(sum(float(value) ** 2 for value in left))
    right_norm = math.sqrt(sum(float(value) ** 2 for value in right))
    if not left_norm or not right_norm:
        return 0.0
    return max(0.0, min(1.0, dot / (left_norm * right_norm)))


def extract_technical_features(proposal: TechnicalProposal) -> list[str]:
    """Prefer explicit features; otherwise split independent claims conservatively."""
    raw = list(proposal.core_features)
    if not raw:
        raw = list(proposal.independent_claims)
    features: list[str] = []
    for item in raw:
        parts = re.split(r"[；;。\n]+|,\s*(?=(?:wherein|comprising|including)\b)", item, flags=re.I)
        for part in parts:
            text = re.sub(r"^\s*(?:\d+[.)、]|特征\s*\d+[：:]?)\s*", "", part).strip()
            if len(text) > 2 and text.casefold() not in {value.casefold() for value in features}:
                features.append(text)
    return features[:30]


class DedupEngine:
    """Compute keyword, optional embedding, and feature-coverage similarity.

    Semantic similarity is deliberately unavailable unless a real embedding
    provider is injected. The deterministic token score is never labelled as
    semantic similarity.
    """

    def __init__(self, *, embedding_provider: EmbeddingProvider | None = None,
                 feature_match_threshold: float = 0.22):
        self.embedding_provider = embedding_provider
        self.feature_match_threshold = max(0.05, min(float(feature_match_threshold), 0.95))

    def compare(
        self,
        proposal: TechnicalProposal,
        prior_art: Iterable[PriorArtRecord],
    ) -> list[DedupMatch]:
        records = list(prior_art)
        features = extract_technical_features(proposal)
        target_text = " ".join([
            proposal.title, proposal.technical_solution, " ".join(proposal.independent_claims),
            " ".join(features),
        ])
        candidate_texts = [
            " ".join([record.title, record.abstract, " ".join(record.claims),
                      " ".join(record.technical_features)])
            for record in records
        ]
        semantic_scores: list[float | None] = [None] * len(records)
        if self.embedding_provider and records:
            try:
                vectors = self.embedding_provider([target_text, *candidate_texts])
                if len(vectors) == len(records) + 1:
                    semantic_scores = [
                        _cosine(vectors[0], vector) for vector in vectors[1:]
                    ]
            except Exception:
                # Embedding failures should not block a transparent lexical audit.
                semantic_scores = [None] * len(records)

        matches: list[DedupMatch] = []
        for index, record in enumerate(records):
            candidate_text = candidate_texts[index]
            keyword_score = _jaccard(target_text, candidate_text)
            feature_matches: list[FeatureMatch] = []
            candidate_evidence = [
                *record.technical_features, *record.claims, record.abstract, record.title
            ]
            for feature in features:
                best_evidence = ""
                best_score = 0.0
                for evidence in candidate_evidence:
                    score = _jaccard(feature, evidence)
                    if score > best_score:
                        best_score, best_evidence = score, evidence
                feature_matches.append(FeatureMatch(
                    proposed_feature=feature,
                    best_prior_art_evidence=best_evidence[:360],
                    overlap=round(best_score, 4),
                    matched=best_score >= self.feature_match_threshold,
                ))
            feature_coverage = (
                sum(item.matched for item in feature_matches) / len(feature_matches)
                if feature_matches else 0.0
            )
            semantic = semantic_scores[index]
            if semantic is None:
                overall = 0.40 * keyword_score + 0.60 * feature_coverage
            else:
                overall = 0.25 * keyword_score + 0.35 * semantic + 0.40 * feature_coverage
            risk = "high" if overall >= 0.72 or feature_coverage >= 0.85 else (
                "medium" if overall >= 0.40 or feature_coverage >= 0.45 else "low"
            )
            matches.append(DedupMatch(
                publication_number=record.publication_number,
                title=record.title,
                source=record.source,
                keyword_overlap=round(keyword_score, 4),
                semantic_similarity=round(semantic, 4) if semantic is not None else None,
                feature_coverage=round(feature_coverage, 4),
                overall_similarity=round(overall, 4),
                risk_band=risk,
                feature_matches=feature_matches,
            ))
        return sorted(matches, key=lambda item: item.overall_similarity, reverse=True)

    def summarize(self, matches: Iterable[DedupMatch]) -> dict:
        matches = list(matches)
        return {
            "candidate_count": len(matches),
            "high_risk_count": sum(item.risk_band == "high" for item in matches),
            "medium_risk_count": sum(item.risk_band == "medium" for item in matches),
            "top_matches": [asdict(item) for item in matches[:10]],
            "semantic_model_used": any(item.semantic_similarity is not None for item in matches),
            "note": (
                "Semantic similarity is reported only when an embedding provider is configured."
            ),
        }
