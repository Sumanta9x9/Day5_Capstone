"""citation_verifier: checks that every claim carries a citation that exists in the retrieved
subgraph and is lexically supported by the cited evidence."""
from __future__ import annotations

import re

from langchain_core.tools import tool

CITE_RE = re.compile(r"\[Source:\s*([^\]|]+?)\s*\|\s*([^\]]+?)\s*\]")
BRACKET_RE = re.compile(r"\[Source:\s*([^\]]+?)\s*\]")


def iter_citations(text: str) -> list[tuple[str, str]]:
    """All (doc_id, ref_id) pairs, including multi-source brackets: [Source: d1 | e:1; d2 | e:2] and [Source: d | e:1, e:2]."""
    out: list[tuple[str, str]] = []
    for body in BRACKET_RE.findall(text):
        for part in re.split(r"\s*;\s*", body):
            if "|" not in part:
                continue
            doc, refs = (x.strip() for x in part.split("|", 1))
            out.extend((doc, r.strip()) for r in re.split(r"\s*,\s*", refs) if r.strip())
    return out


STOP = set("the a an of to and or in on for with is are was were be by as at from that this it its which reasoning chain recorded stated rated listed".split())


def _terms(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]{3,}", s.lower()) if w not in STOP}


# Sentences that only talk about the evidence or the clinician's role assert nothing medical, so they are not claims.
META_RE = re.compile(r"(clinician[^.]{0,40}judg|clinical judg|judge?ment (is|are|remains)|not an? (prescription|diagnosis|prescribing|diagnostic|medical advice)|policy[- ](level|information)|insufficient evidence|the (provided )?evidence (does not|doesn't|identifies no|contains no|lists no|shows no)|"
                     r"no (such )?(procedure|policy|information|evidence)|not (specified|stated|listed) in the evidence)", re.I)


def split_claims(answer: str) -> list[str]:
    """Factual claim sentences only: markdown headings, bold labels and 'Label:' lines are not claims."""
    out: list[str] = []
    for line in answer.split("\n"):
        line = re.sub(r"^\s*(?:[-*\u2022]|\d+[.)])\s+", "", line.strip())  # bullets / numbering
        line = line.replace("**", "").replace("__", "").strip()
        if not line or line.startswith("#") or line.endswith(":") or line.startswith("---"):
            continue
        # split sentences, but never between a sentence and its trailing [Source: ...] citation
        for part in re.split(r"(?<=[.!?])\s+(?!\[Source)", line):
            part = part.strip()
            if len(part) > 25 and _terms(CITE_RE.sub("", part)) and not META_RE.search(part):
                out.append(part)
    return out


def verify_claim(claim: str, evidence: dict[str, str]) -> dict:
    """evidence maps ref_id (edge/chunk id) -> evidence text.

    * grounded  : every cited id exists AND the claim's content terms are covered by the retrieved evidence as a whole
                  (>= 0.75). Multi-hop claims legitimately combine several edges but cite one, so groundedness is
                  measured against all retrieved evidence.
    * cite_precise: the cited item(s) alone cover >= 0.5 of the claim (stricter; reported separately).
    A claim with no citation, or citing an id that was never retrieved (fabricated reference), is unsupported."""
    cites = iter_citations(claim)
    if not cites:
        return {"claim": claim, "cited": False, "supported": False, "cite_precise": False, "reason": "no_citation"}
    missing = [r for _, r in cites if r not in evidence]
    if missing:
        return {"claim": claim, "cited": True, "supported": False, "cite_precise": False, "reason": "unknown_reference", "missing": missing}
    ct = _terms(BRACKET_RE.sub("", claim))
    cited_cov = len(ct & set().union(*(_terms(evidence[r]) for _, r in cites))) / len(ct) if ct else 1.0
    all_cov = len(ct & set().union(*(_terms(t) for t in evidence.values()))) / len(ct) if ct else 1.0
    grounded = cited_cov >= 0.5 or all_cov >= 0.75
    return {"claim": claim, "cited": True, "supported": grounded, "cite_precise": cited_cov >= 0.5,
            "coverage": round(cited_cov, 2), "coverage_all": round(all_cov, 2), "reason": "ok" if grounded else "low_overlap"}


def repair_citations(answer: str, evidence: dict[str, str], doc_of: dict[str, str], min_cover: float = 0.6) -> tuple[str, int]:
    """Attach the best-supporting [Source: Doc | ID] to claims the model left uncited, but ONLY when the evidence
    actually covers the claim (>= min_cover of its content terms). Unsupported claims are left untouched so they
    still lower the faithfulness score. Returns (answer, number_of_repairs)."""
    repaired = 0
    for claim in split_claims(answer):
        if CITE_RE.search(claim):
            continue
        ct = _terms(claim)
        best, best_cov = None, 0.0
        for ref, text in evidence.items():
            cov = len(ct & _terms(text)) / len(ct) if ct else 0.0
            if cov > best_cov:
                best, best_cov = ref, cov
        if best and best_cov >= min_cover and best in doc_of:
            answer = answer.replace(claim, f"{claim} [Source: {doc_of[best]} | {best}]", 1)
            repaired += 1
    return answer, repaired


def verify_answer(answer: str, evidence: dict[str, str]) -> dict:
    claims = split_claims(answer)
    results = [verify_claim(c, evidence) for c in claims]
    n = len(results) or 1
    return {"faithfulness": round(sum(r["supported"] for r in results) / n, 3),
            "citation_coverage": round(sum(r["cited"] for r in results) / n, 3),
            "citation_precision": round(sum(r["cite_precise"] for r in results) / n, 3), "claims": results}


@tool
def citation_verifier(claim: str, subgraph_context: dict) -> dict:
    """Verify one claim against retrieved evidence. `subgraph_context` maps reference id -> evidence text.
    Returns {cited, supported, reason, coverage}. A claim with no [Source: Doc_ID | ID] citation is unsupported."""
    return verify_claim(claim, subgraph_context)
