"""Triple extraction ``{head, relation, tail, provenance(chunk_id)}`` from chunks.

* ``offline``: deterministic table + sentence-pattern extractor over the synthetic docs.
* ``live``: ChatOpenAI via OpenRouter, JSON output, names resolved to canonical ids by the
  Resolver (unresolvable / out-of-vocabulary triples are dropped).
Both modes emit relations only from ``RELATIONS``.
"""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass

from ..config import settings
from .chunk import Chunk
from .normalize import Resolver, default_resolver

log = logging.getLogger(__name__)

RELATIONS = ("inhibits", "metabolised_by", "contraindicated_with", "interacts_with",
             "requires_dose_adjustment", "requires_prior_auth", "governed_by", "treats",
             "monitored_by", "applies_to", "has_code")
# Relations the LLM may emit. has_code is excluded: codes are alias data resolved to the entity itself (a code resolves to
# its own head, so a has_code triple is always a self-loop), and the offline extractor never produces it either.
LIVE_RELATIONS = tuple(r for r in RELATIONS if r != "has_code")
SYMMETRIC = {"contraindicated_with", "interacts_with"}
# relation -> (allowed head types, allowed tail types)
SIGNATURE = {
    "inhibits": ({"Drug"}, {"Enzyme"}),
    "metabolised_by": ({"Drug"}, {"Enzyme"}),
    "contraindicated_with": ({"Drug"}, {"Drug"}),
    "interacts_with": ({"Drug"}, {"Drug"}),
    "requires_dose_adjustment": ({"Drug"}, {"Condition"}),
    "requires_prior_auth": ({"Drug", "Procedure"}, {"Policy"}),
    "governed_by": ({"Policy", "SOP", "Condition"}, {"Policy", "SOP", "Regulation"}),
    "treats": ({"Drug"}, {"Condition"}),
    "monitored_by": ({"Drug"}, {"Lab"}),
    "applies_to": ({"Policy"}, {"Condition", "Procedure", "Drug"}),
    "has_code": ({"Drug", "Condition", "Procedure"}, set()),
}


@dataclass(frozen=True)
class Triple:
    head: str
    relation: str
    tail: str
    provenance: str   # chunk_id
    doc_id: str
    method: str       # table | sentence | llm

    def as_dict(self) -> dict:
        return {"head": self.head, "relation": self.relation, "tail": self.tail,
                "provenance": self.provenance, "doc_id": self.doc_id, "method": self.method}


# (regex, relation, reverse?)  reverse: head/tail swapped (tail on the left of the verb)
SENT_PATTERNS = [
    (re.compile(r"\binhibits?\b", re.I), "inhibits", False),
    (re.compile(r"\b(?:is|are) (?:metabolised|metabolized) by\b|\bsubstrate of\b", re.I), "metabolised_by", False),
    (re.compile(r"\bwhich (?:metabolises|metabolizes)\b", re.I), "metabolised_by", True),
    (re.compile(r"\b(?:is|are) contraindicated with\b|\bmust not be co-prescribed with\b", re.I), "contraindicated_with", False),
    (re.compile(r"\bhas a major interaction with\b|\binteracts with\b", re.I), "interacts_with", False),
    (re.compile(r"\brequires? (?:a )?dose adjustment\b", re.I), "requires_dose_adjustment", None),
    (re.compile(r"\brequires? prior authori[sz]ation (?:under|per|via)\b", re.I), "requires_prior_auth", False),
    (re.compile(r"\b(?:is|are) governed by\b", re.I), "governed_by", False),
    (re.compile(r"\btreats?\b", re.I), "treats", False),
    (re.compile(r"\b(?:is|are) treated with\b", re.I), "treats", True),
    (re.compile(r"\b(?:is|are) monitored (?:with|by)\b", re.I), "monitored_by", False),
]


def _strip_md(s: str) -> str:
    return re.sub(r"[*_`]", "", re.sub(r"^\s*>\s?", "", s))


def _split_prefix(text: str) -> tuple[str, str]:
    m = re.match(r"\[([^\]\n]*)\]\n", text)
    return (m.group(1), text[m.end():]) if m else ("", text)


def _table_rows(lines: list[str]) -> tuple[list[str], list[list[str]]]:
    cells = [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in lines]
    cells = [r for r in cells if not all(re.fullmatch(r":?-{2,}:?", c) for c in r)]
    return ([c.lower() for c in cells[0]], cells[1:]) if cells else ([], [])


class OfflineExtractor:
    def __init__(self, resolver: Resolver | None = None):
        self.r = resolver or default_resolver()

    def _of(self, text: str, types: set[str]) -> list[str]:
        return [e for e in self.r.resolve_all(text) if self.r.etype(e) in types]

    def extract(self, chunk: Chunk) -> list[Triple]:
        path, body = _split_prefix(chunk.text)
        subject = (self.r.resolve_all(path.split(" > ")[-1]) or [None])[0] if path else None
        out: list[Triple] = []

        def add(h, rel, t, method):
            if not h or not t or h == t:
                return
            hs, ts = SIGNATURE[rel]
            if self.r.etype(h) in hs and self.r.etype(t) in ts:
                out.append(Triple(h, rel, t, chunk.id, chunk.doc_id, method))

        lines = body.splitlines()
        prose: list[str] = []
        i = 0
        while i < len(lines):
            if lines[i].lstrip().startswith("|"):
                j = i
                while j < len(lines) and lines[j].lstrip().startswith("|"):
                    j += 1
                hdr, rows = _table_rows(lines[i:j])
                self._table(hdr, rows, add)
                i = j
            else:
                prose.append(lines[i])
                i += 1
        text = _strip_md(" ".join(prose))
        for sent in re.split(r"(?<=[.!?])\s+", text):
            self._sentence(sent, subject, add)
        return out

    def _table(self, hdr, rows, add):
        r = self.r
        h = " | ".join(hdr)
        for row in rows:
            row = row + [""] * (len(hdr) - len(row))
            c = dict(zip(hdr, row))
            if "inhibitor" in c and "enzyme" in c:
                for a in r.resolve_all(c["inhibitor"])[:1]:
                    for e in r.resolve_all(c["enzyme"]):
                        add(a, "inhibits", e, "table")
            elif "enzyme" in c and "role" in c and "drug" in c:
                for a in r.resolve_all(c["drug"])[:1]:
                    for e in r.resolve_all(c["enzyme"]):
                        add(a, "metabolised_by", e, "table")
            elif "drug a" in c and "drug b" in c:
                rel = "contraindicated_with" if "contraindicated" in c.get("severity", "").lower() else "interacts_with"
                for a in r.resolve_all(c["drug a"])[:1]:
                    for b in r.resolve_all(c["drug b"])[:1]:
                        add(a, rel, b, "table")
            elif "drug" in c and "threshold" in c and "adjustment" in c:
                for a in r.resolve_all(c["drug"])[:1]:
                    add(a, "requires_dose_adjustment", "condition:renal_impairment", "table")
            elif "rule id" in c and "applies to" in c:
                pol = (r.resolve_all(c["rule id"]) or [None])[0]
                for a in r.resolve_all(c["applies to"]):
                    add(a, "requires_prior_auth", pol, "table")
                    if r.etype(a) == "Procedure":
                        pass
                for cond in r.resolve_all(c.get("icd-10", "")):
                    add(pol, "applies_to", cond, "table")
                for p in r.resolve_all(c.get("cpt", "")):
                    add(p, "requires_prior_auth", pol, "table")
                    add(pol, "applies_to", p, "table")

    def _sentence(self, sent: str, subject: str | None, add):
        r = self.r
        for rx, rel, rev in SENT_PATTERNS:
            m = rx.search(sent)
            if not m:
                continue
            left, right = sent[:m.start()], sent[m.end():]
            # ignore trailing clauses that start a new statement
            right = re.split(r",? so |;", right)[0]
            hs, ts = SIGNATURE[rel]
            if rel == "requires_dose_adjustment":
                heads = self._of(left + " " + right, hs)
                tails = self._of(sent, ts)
                tails = [t for t in tails if t == "condition:renal_impairment"] or tails
                heads = heads or ([subject] if subject else [])
                for a in heads[:1]:
                    for t in tails[:1]:
                        add(a, rel, t, "sentence")
                continue
            if rev:
                heads, tails = self._of(right, hs), self._of(left, ts)
                if rel == "metabolised_by":  # "<enzyme>, which metabolises <drug>"
                    tails = self._of(left, ts)[-1:]
            else:
                heads, tails = self._of(left, hs), self._of(right, ts)
                if not heads and subject and r.etype(subject) in hs:
                    heads = [subject]
            if rel in ("inhibits", "metabolised_by", "treats", "monitored_by", "contraindicated_with", "interacts_with") and len(heads) > 1 and not rev:
                heads = heads[-1:]
            if rel in ("contraindicated_with", "interacts_with") and heads and heads[0] in tails:
                tails = [t for t in tails if t != heads[0]]
            for a in heads:
                for t in tails:
                    add(a, rel, t, "sentence")


# spelling/format variants an LLM may emit for the closed relation vocabulary (normalised before the vocabulary check)
RELATION_ALIASES = {"metabolized_by": "metabolised_by", "is_metabolised_by": "metabolised_by", "is_metabolized_by": "metabolised_by",
                    "substrate_of": "metabolised_by", "contraindicated": "contraindicated_with", "is_contraindicated_with": "contraindicated_with",
                    "interacts": "interacts_with", "has_major_interaction_with": "interacts_with", "inhibitor_of": "inhibits",
                    "requires_prior_authorization": "requires_prior_auth", "requires_prior_authorisation": "requires_prior_auth",
                    "requires_dose_adjustment_in": "requires_dose_adjustment", "is_governed_by": "governed_by", "monitored_with": "monitored_by"}


def normalize_relation(rel: object) -> str:
    r = re.sub(r"[\s\-]+", "_", str(rel or "").strip().lower())
    return RELATION_ALIASES.get(r, r)


def _content_text(content) -> str:
    """AIMessage.content may be a str or a list of content blocks (reasoning models); keep only the text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(b if isinstance(b, str) else str(b.get("text", "")) for b in content if isinstance(b, (str, dict)))
    return str(content)


def _json_payload(raw: str):
    """Parse the model output: plain JSON, ```json fenced JSON, or JSON embedded in prose. Raises ValueError otherwise."""
    t = raw.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    try:
        return json.loads(t)
    except ValueError:
        i, j = t.find("{"), t.rfind("}")
        if 0 <= i < j:
            return json.loads(t[i:j + 1])
        raise


def parse_live_response(raw: str, chunk: Chunk, resolver: Resolver) -> tuple[list[Triple], dict]:
    """LLM text -> (valid triples, validity counters). Counters: non_json (chunk-level, 0/1), bad_schema (JSON but no
    triples list), items, unknown_relation, unresolved_entity, signature_violation, self_loop, valid."""
    st = {"recovered_json": 0, "non_json": 0, "bad_schema": 0, "items": 0, "unknown_relation": 0, "unresolved_entity": 0,
          "signature_violation": 0, "self_loop": 0, "valid": 0}
    try:
        obj = _json_payload(raw)
    except ValueError:
        st["non_json"] = 1
        return [], st
    try:
        json.loads(raw.strip())
    except ValueError:
        st["recovered_json"] = 1  # valid JSON only after stripping prose / code fences
    items = obj.get("triples") if isinstance(obj, dict) else obj if isinstance(obj, list) else None
    if not isinstance(items, list):
        st["bad_schema"] = 1
        return [], st
    out: list[Triple] = []
    for it in items:
        st["items"] += 1
        if not isinstance(it, dict):
            st["bad_schema"] += 1
            continue
        rel = normalize_relation(it.get("relation"))
        if rel not in LIVE_RELATIONS:
            st["unknown_relation"] += 1
            continue
        h, t = resolver.resolve(str(it.get("head", ""))), resolver.resolve(str(it.get("tail", "")))
        if not h or not t:
            st["unresolved_entity"] += 1
            continue
        if h == t:
            st["self_loop"] += 1
            continue
        hs, ts = SIGNATURE[rel]
        if resolver.etype(h) not in hs or resolver.etype(t) not in ts:
            st["signature_violation"] += 1
            continue
        out.append(Triple(h, rel, t, chunk.id, chunk.doc_id, "llm"))
        st["valid"] += 1
    return out, st


class LiveExtractor:
    """OpenRouter-backed extractor. Needs network + OPENROUTER_API_KEY unless a ``completer`` (prompt -> raw text) is
    injected, which is how tests/eval/live_extraction_eval.py replays cached responses offline."""

    PROMPT = ("You extract knowledge-graph triples from clinical text for a drug-safety and policy knowledge graph.\n"
              "Allowed relations (head -> tail), use these exact strings only:\n{glossary}\n\n"
              "Rules: use entity names exactly as written in the text (a brand or generic name is fine); take the head and tail "
              "from the same sentence, table row or section; for table rows emit one triple per row; do not infer facts that are "
              "not stated; do not emit a triple whose head or tail is not a drug, enzyme, condition, procedure, lab, policy rule, "
              "SOP or regulation. If a section heading names the subject of a sentence, use it as the head. "
              "Return ONLY JSON: "
              '{{"triples":[{{"head":"...","relation":"...","tail":"..."}}]}}.\n\nTEXT:\n{text}')
    # original (never-run) prompt, kept so the v1 -> v2 improvement stays reproducible from the cached responses
    PROMPT_V1 = ("Extract knowledge-graph triples from the clinical text. Allowed relations: {rels}. "
                 "Use entity names exactly as written. Return JSON: "
                 '{{"triples":[{{"head":"...","relation":"...","tail":"..."}}]}}.\n\nTEXT:\n{text}')
    GLOSSARY = (
        "- inhibits: Drug -> Enzyme (drug inhibits a CYP enzyme)\n"
        "- metabolised_by: Drug -> Enzyme (the enzyme metabolises or activates the drug; the DRUG is the head)\n"
        "- contraindicated_with: Drug -> Drug (only pairs stated as contraindicated / must not be co-prescribed; "
        "a table row with Severity Contraindicated)\n"
        "- interacts_with: Drug -> Drug (a pair stated as a major interaction, e.g. Severity Major; NOT contraindicated)\n"
        "- requires_dose_adjustment: Drug -> Condition (the dose changes in that condition, e.g. renal impairment / eGFR / CrCl; "
        "the tail is never a drug)\n"
        "- requires_prior_auth: Drug or Procedure -> Policy (the prior authorization rule id, e.g. PA-ANTICOAG-01; "
        "use this, not governed_by, for prior authorization)\n"
        "- governed_by: Policy, SOP or Condition -> Policy, SOP or Regulation (what governs it, e.g. SOP-PRIV-01 governed_by HIPAA; "
        "a prior authorization rule governed_by the SOP that governs its payer submissions)\n"
        "- treats: Drug -> Condition\n"
        "- monitored_by: Drug -> Lab (e.g. warfarin monitored_by INR)\n"
        "- applies_to: Policy -> Condition or Procedure (the clinical condition or procedure a rule covers: in a rule table row, "
        "the rule applies_to the condition named by its ICD-10 code and to the procedure named by its CPT code, not to the drug)")

    def __init__(self, resolver: Resolver | None = None, completer=None):
        self.r = resolver or default_resolver()
        self.stats = {k: 0 for k in ("non_json", "bad_schema", "items", "unknown_relation", "unresolved_entity",
                                     "signature_violation", "self_loop", "valid", "chunks", "recovered_json")}
        if completer is not None:
            self._complete = completer
            return
        from langchain_openai import ChatOpenAI
        self.llm = ChatOpenAI(model=settings.llm_model, base_url=settings.llm_base_url,
                              api_key=os.environ["OPENROUTER_API_KEY"],
                              temperature=settings.extraction_temperature, timeout=settings.llm_timeout_s,
                              max_tokens=4000, extra_body={"reasoning": {"effort": "minimal"}},  # reasoning tokens count against max_tokens
                              model_kwargs={"response_format": {"type": "json_object"}})
        self._complete = lambda msg: _content_text(self.llm.invoke(msg).content)

    @classmethod
    def build_prompt(cls, chunk: Chunk, version: str = "v2") -> str:
        if version == "v1":
            return cls.PROMPT_V1.format(rels=", ".join(RELATIONS), text=chunk.text)
        return cls.PROMPT.format(glossary=cls.GLOSSARY, text=chunk.text)

    def extract(self, chunk: Chunk) -> list[Triple]:
        raw = self._complete(self.build_prompt(chunk))
        out, st = parse_live_response(raw, chunk, self.r)
        self.stats["chunks"] += 1
        for k, v in st.items():
            self.stats[k] += v
        if st["non_json"] or st["bad_schema"]:
            log.warning("live extractor returned invalid JSON for %s", chunk.id)
        return out


def get_extractor(mode: str | None = None, resolver: Resolver | None = None):
    mode = mode or settings.llm_mode
    if mode == "live":
        if os.environ.get("OPENROUTER_API_KEY"):
            return LiveExtractor(resolver)
        log.warning("llm_mode=live but OPENROUTER_API_KEY unset; falling back to offline extractor")
    return OfflineExtractor(resolver)


def extract_triples(chunks: list[Chunk], mode: str | None = None, resolver: Resolver | None = None) -> list[Triple]:
    ex = get_extractor(mode, resolver)
    out: list[Triple] = []
    for c in chunks:
        try:
            out += ex.extract(c)
        except Exception as e:  # live-mode network/parse failure must not kill ingest
            log.warning("extraction failed for %s: %s", c.id, e)
    return out
