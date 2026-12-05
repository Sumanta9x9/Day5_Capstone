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


class LiveExtractor:
    """OpenRouter-backed extractor. Needs network + OPENROUTER_API_KEY; not exercised in tests."""

    PROMPT = ("Extract knowledge-graph triples from the clinical text. Allowed relations: {rels}. "
              "Use entity names exactly as written. Return JSON: "
              '{{"triples":[{{"head":"...","relation":"...","tail":"..."}}]}}.\n\nTEXT:\n{text}')

    def __init__(self, resolver: Resolver | None = None):
        from langchain_openai import ChatOpenAI
        self.r = resolver or default_resolver()
        self.llm = ChatOpenAI(model=settings.llm_model, base_url=settings.llm_base_url,
                              api_key=os.environ["OPENROUTER_API_KEY"],
                              temperature=settings.extraction_temperature, timeout=settings.llm_timeout_s,
                              model_kwargs={"response_format": {"type": "json_object"}})

    def extract(self, chunk: Chunk) -> list[Triple]:
        msg = self.PROMPT.format(rels=", ".join(RELATIONS), text=chunk.text)
        raw = self.llm.invoke(msg).content
        try:
            items = json.loads(raw).get("triples", [])
        except Exception:
            log.warning("live extractor returned invalid JSON for %s", chunk.id)
            return []
        out = []
        for it in items:
            rel = str(it.get("relation", "")).strip().lower()
            h, t = self.r.resolve(str(it.get("head", ""))), self.r.resolve(str(it.get("tail", "")))
            if rel in RELATIONS and h and t and h != t:
                hs, ts = SIGNATURE[rel]
                if self.r.etype(h) in hs and self.r.etype(t) in ts:
                    out.append(Triple(h, rel, t, chunk.id, chunk.doc_id, "llm"))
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
