"""Eval metrics: Recall@K and keyword-based answer correctness (no LLM judge, no network)."""
from __future__ import annotations

import re

REFUSAL_MARKERS = ("insufficient evidence", "not enough information", "cannot find", "no information",
                   "not found in", "unable to", "does not contain", "no evidence", "cannot answer")


def recall_at_k(retrieved_ids: list[str], gold_ids: list[str], k: int) -> float:
    """Fraction of gold ids present in the first k retrieved ids. Empty gold -> 1.0 (nothing to find)."""
    if not gold_ids:
        return 1.0
    top = set(retrieved_ids[:k])
    return sum(1 for g in set(gold_ids) if g in top) / len(set(gold_ids))


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.lower())


def keyword_score(answer: str, keywords: list[str]) -> float:
    """Fraction of gold keywords appearing (case-insensitive substring) in the answer."""
    if not keywords:
        return 1.0
    a = _norm(answer)
    return sum(1 for k in keywords if _norm(k) in a) / len(keywords)


def answer_correct(answer: str, keywords: list[str], threshold: float = 1.0) -> bool:
    return keyword_score(answer, keywords) >= threshold


def is_refusal(answer: str) -> bool:
    a = _norm(answer)
    return any(m in a for m in REFUSAL_MARKERS)


def score_item(item: dict, answer: str, retrieved_ids: list[str], k: int = 15) -> dict:
    """Per-question result; unanswerable items are correct iff the system declines."""
    if item["type"] == "unanswerable":
        ok = is_refusal(answer)
    else:
        ok = answer_correct(answer, item["gold_answer_keywords"])
    gold = item.get("gold_chunk_ids") or item.get("gold_doc_ids") or []
    return {"id": item["id"], "correct": ok, "recall": recall_at_k(retrieved_ids, gold, k)}
