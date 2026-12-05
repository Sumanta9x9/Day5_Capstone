"""Token accounting: exact baseline-vs-optimised prompt token counts (cl100k_base)."""
from __future__ import annotations

from functools import lru_cache

import tiktoken


@lru_cache(maxsize=1)
def _enc() -> tiktoken.Encoding:
    return tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str) -> int:
    return len(_enc().encode(text or ""))


def reduction(baseline: int, optimized: int) -> float:
    """Fractional reduction in [0, 1]; 0 when baseline is 0."""
    return max(0.0, (baseline - optimized) / baseline) if baseline > 0 else 0.0


def report(baseline_text: str, optimized_text: str, cache_hit: bool = False) -> dict:
    """On a cache hit no prompt is sent to the LLM at all, so optimised = 0 tokens."""
    b = count_tokens(baseline_text)
    o = 0 if cache_hit else count_tokens(optimized_text)
    return {"baseline": b, "optimized": o, "reduction_pct": round(100 * reduction(b, o), 1), "cache_hit": cache_hit}
