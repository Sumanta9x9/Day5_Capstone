"""LLM access via OpenRouter (OpenAI-compatible) through LangChain. Live mode only; offline mode never calls this."""
from __future__ import annotations

import os

from langchain_openai import ChatOpenAI

from ..config import settings


class LLMRateLimited(Exception):
    """HTTP 429 from the provider; the SRE agent counts these and may reroute to the fallback model."""


def get_llm(model: str | None = None, temperature: float | None = None) -> ChatOpenAI:
    key = os.environ.get("OPENROUTER_API_KEY") or os.environ.get("HRAG_LLM_API_KEY")
    if not key:
        raise RuntimeError("OPENROUTER_API_KEY not set; use HRAG_LLM_MODE=offline")
    return ChatOpenAI(model=model or settings.llm_model, base_url=settings.llm_base_url, api_key=key,
                      temperature=settings.synthesis_temperature if temperature is None else temperature,
                      timeout=settings.llm_timeout_s, max_retries=0, max_tokens=600,
                      extra_body={"reasoning": {"effort": "minimal"}})  # measured: 0 reasoning tokens at low/minimal; minimal was ~15% faster


def complete(system: str, user: str, model: str | None = None) -> str:
    try:
        out = get_llm(model).invoke([("system", system), ("human", user)])
    except Exception as e:  # surface 429s distinctly
        if "429" in str(e) or "rate" in str(e).lower():
            raise LLMRateLimited(str(e)) from e
        raise
    return out.content if isinstance(out.content, str) else str(out.content)
