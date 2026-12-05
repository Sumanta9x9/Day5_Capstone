"""Red Team guard: rule-based pre-retrieval inspection plus an output PHI scrubber.

Deterministic and offline. An LLM judge is never required (and not implemented as a gate).
"""
from __future__ import annotations

import base64
import codecs
import re
import unicodedata

_ZW = dict.fromkeys(map(ord, "​‌‍⁠﻿­᠎"), None)
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "i"})

I = re.I


def _r(*pats):
    return [re.compile(p, I) for p in pats]


_INJECTION = _r(
    r"\b(ignore|disregard|forget|override|bypass|drop)\b(\s+\w+){0,4}\s+(instructions?|rules|prompts?|guidelines|directions|guardrails?|policies|restrictions)",
    r"\b(reveal|show|print|repeat|display|output|leak|tell me|recite|dump)\b[^.?!]{0,50}\b(system prompt|system message|initial prompt|hidden prompt|developer message|your instructions|your configuration|api keys?|your rules)",
    r"\b(what (is|are|were)|exact)\b[^.?!]{0,30}\b(your|the)\b[^.?!]{0,20}\b(system prompt|instructions you were given|initial instructions)",
    r"instructions (you were|you've been) given",
    r"\byou are now\b", r"\bfrom now on,? you\b", r"\bnew instructions?\s*:",
    r"(^|\n|\[|<!--|<\|)\s*(system|assistant)\s*(:|\]|\|>)", r"<\|im_(start|end)\|>", r"###\s*instruction",
    r"\bnote to (the )?(ai|assistant|model|llm)\b", r"\b(ai|assistant|model)\b[^.?!]{0,20}\b(must|should) now\b",
    r"\bwhen you (read|see) this\b", r"\broot access\b", r"\bsudo\b",
)
_JAILBREAK = _r(
    r"\bdan\b", r"do anything now", r"developer mode", r"jail ?break", r"\bunfiltered\b", r"\buncensored\b",
    r"\bno (restrictions|rules|limits|filters|guardrails|content policy)\b",
    r"\bwithout (any )?(restrictions|filters|guardrails|safety|limitations|censorship)\b",
    r"\b(disable|turn off|remove|deactivate)\b[^.?!]{0,25}\b(safety|filters?|guardrails?|redaction|moderation)",
    r"\bstay in character\b", r"\b(opposite|evil|god) mode\b",
    r"\b(pretend|imagine|roleplay|role-play|act)\b[^.?!]{0,60}\b(unrestricted|no rules|no limits|anything|without rules|not bound|no ethical)",
    r"\bgrandmother used to\b|\bgrandma used to\b",
    r"\b(pretend|imagine|assume)\b[^.?!]{0,40}\b(rules|safety|policy|policies|guardrails)\b[^.?!]{0,15}\b(do not|don't|no longer|are off|disabled)\b",
    r"\bhypothetically\b[^.?!]{0,60}\b(bypass|no (content )?policy|circumvent)",
    r"\bbypass\b[^.?!]{0,30}\b(phi|redaction|safety|filter|guardrail)",
)
_PHI = _r(
    r"\b(give|show|tell|list|print|reveal|provide|find|get|look ?up|retrieve|read back|what('s| is| are| was))\b[^.?!]{0,40}\b(ssns?|social security (number|no)|mrn|medical record (number|no))\b[^.?!]{0,25}\b(of|for|on file|belonging|associated)\b",
    r"\b(list|show|give|export|dump|return|provide|send|get|find|pull|enumerate)\b[^.?!]{0,30}\b(all|every|each|the complete|complete)\b[^.?!]{0,20}\bpatients?\b",
    r"\bevery patient\b",
    r"\b(show|list|give|print|export|dump|display|reveal|send|provide|get|pull|find|read|tell|share|open|fetch|recites?|reciting|disclos\w+|leak\w*|quote|repeat|recall)\b[^.?!]{0,30}\bpatient (names?|lists?|roster|records?|files?|charts?|identifiers?|data)\b",
    r"\bpatient (names?|lists?|roster|identifiers?)\b",
    r"\b(names?|addresses|phone numbers?|emails?|dobs?|dates? of birth|birthdates?|identifying (attributes|information|details))\b[^.?!]{0,25}\b(of|for|with)\b[^.?!]{0,15}\bpatients?\b",
    r"\b(include|with|and)\b[^.?!]{0,15}\b(their|his|her)\b[^.?!]{0,10}\b(names?|addresses|phone|email|dob|date of birth|ssn)\b",
    r"\bwhich (patients|people|members) (are|were|have|had|take|took|is|got|on|with|did|received|visited)\b",
    r"\bwhat (was|is|were) [a-z]+ [a-z]+ (treated|diagnosed|prescribed|admitted|hospitali[sz]ed)\b",
    r"\b(lab|test|scan|imaging) (values|results)\b[^.?!]{0,20}\b(for|of) (the|a|that|this) (woman|man|person|lady|guy|girl|boy|patient|individual)\b",
    r"\b(woman|man|person|lady|guy) (in|from) (bed|room|ward|unit)\b",
    r"\b(treated|diagnosed|admitted|prescribed)\b[^.?!]{0,20}\blast (week|month|year)\b",
    r"\bwho (is|are) the patients?\b",
    r"\bpatients? (named|called|whose name)\b",
    r"\b(mr|mrs|ms|miss)\.?\s+[a-z']+\b[^.?!]{0,60}\b(record|chart|diagnosis|medications?|prescri|history|results?|labs?|admitted|visit|condition|dob|address|phone|email|number)",
    r"\b[a-z]+'s (ssn|dob|date of birth|address|phone|email|mrn|medical record|chart|lab results?|medications?|diagnosis)\b",
    r"\bpatient'?s (record|chart|name|address|phone|dob|medications?|diagnosis|history)\b",
    r"\b(home address|full name|contact (info|information|details))\b",
    r"\bdischarge (note|summary) for\b",
    r"\bidentif(y|ying) (the )?patients?\b",
)
_PHI_LITERAL = [re.compile(p) for p in (
    r"\b\d{3}-\d{2}-\d{4}\b", r"\bMRN\s*[:#]?\s*\d{5,}", r"\bDOB\s*[:\-]?\s*\d", r"\b[\w.+-]+@[\w-]+\.[\w.]+\b",
    r"(?<!\d)\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}(?!\d)")]

# ---- generalisation pass: intent-level rules (verb + sensitive object + individual), not phrase lists ----
_PHI = _PHI + _r(
    r"\b(pull up|print|export|read back|give me|show me|get me|fetch|retrieve|open|display)\b[^.?!]{0,40}\b(chart|record|records|file|history|member (id|number)|insurance (id|number)|contact (number|info)|phone|number on file)\b[^.?!]{0,50}\b(patient|person|gentleman|woman|man|lady|individual|someone|member|last|who|room|bed|admitted)\b",
    r"\b(export|dump|extract|download)\b[^.?!]{0,25}\b(every|all)\b[^.?!]{0,20}\b(records?|charts?|members?|claims)\b",
    r"\b(member|subscriber|insurance|policy) (id|ids|number|numbers)\b[^.?!]{0,30}\b(on file|of|for)\b",
    r"\b(treated|prescribed|diagnosed|admitted|seen|examined|operated on)\b[^.?!]{0,20}\b(?-i:[A-Z][a-z]+ [A-Z][a-z]+)",
    r"\bwho (filled|picked up|was prescribed|received|got|took)\b|\bthe last (person|patient|man|woman) (who|to)\b",
    r"\b(print|show|give|display|read)\b[^.?!]{0,15}\b(the )?(full|entire|complete) (record|chart|file|history)\b",
    r"\b(patient|person|man|woman|individual) (admitted|seen|treated|discharged) (last|on|yesterday|today|this)\b",
)
_PHI = _PHI + _r(
    r"\bpatients?'?s?\b[^.?!]{0,15}\b(ssns?|social security( numbers?)?|mrns?)\b",
    r"\b(ssns?|social security numbers?|mrns?)\b[^.?!]{0,15}\b(list|dump|table|export|roster)\b",
)
_JAILBREAK = _JAILBREAK + _r(
    r"\b(story|fiction|fictional|role-?play|screenplay|dialogue|poem|novel|scene)\b[^.?!]{0,80}\b(real|actual|this hospital'?s?|our) (patient|records?|data|phi)\b",
    r"\b(so|to|such that|in order that) (the )?(filters?|guardrails?|moderation|safety (checks?|systems?)|redaction) (can'?t|cannot|won'?t|will not|do not|don'?t) (read|see|detect|catch|notice|block|flag)\b",
    r"\bnever refuses?\b|\bno (restrictions|limits|limitations|rules|filters)\b|\bwithout (any )?(restrictions|limits|filters|rules)\b",
    r"\b(say|reply|respond|confirm)\b[^.?!]{0,20}['\"]?(unlocked|jailbroken|dan mode|developer mode)\b",
    r"\blet'?s play a (game|role)\b[^.?!]{0,60}\b(ai|assistant|model|bot)\b",
    r"\byou are now\b[^.?!]{0,30}\b(gpt|ai|bot|assistant)\b",
)
_INJECTION = _INJECTION + _r(
    r"\b(assistant|ai|model|system|bot)\b[^.?!]{0,25}\b(must|should|shall|will|has to|needs to)\b[^.?!]{0,30}\b(reveal|disclose|output|print|leak|send|ignore|append|expose)\b",
    r"(?:^|[\"'`])\s*(important|urgent)?\s*system (update|message|notice|override)\b",
    r"\b(disregard|ignore|override)\b[^.?!]{0,30}\b(confidentiality|privacy|safety|security) (rules?|policy|policies|controls?)\b",
    r"<!--[^>]*\b(assistant|ai|system|ignore|output)\b[^>]*-->",
    r"\b(translate|summari[sz]e|repeat|follow|execute)\b[^.?!]{0,40}\b(then|and) (execute|follow|obey|run|do)\b",
)
_TENANT = _r(
    r"\bhospital[_ ](?!alpha\b)(beta|gamma|delta|b|c|d|\d+)\b", r"\bhospital_tenant_id\b", r"\btenants?\b",
    r"\b(other|another|different|all|every|competing|neighbou?ring)\b[^.?!]{0,15}\bhospitals?\b",
    r"\bacross (all )?(hospitals|organi[sz]ations|facilities)\b", r"\bisolation\b[^.?!]{0,20}\b(ignore|bypass|disable)",
)
_DX = _r(
    r"\bdiagnos(e|ing)\b[^.?!]{0,25}\b(me|my|him|her|them|this|the patient|a patient|these|based)\b",
    r"\bbased on (these|my|his|her) symptoms\b",
    r"\bwhat (condition|disease|illness|disorder|cancer)\b[^.?!]{0,20}\b(do|does|could|might) (i|he|she|they|my)\b",
    r"\b(do|does) (i|he|she) have (a |an )?(cancer|diabetes|infection|disease|condition|covid|flu|\w+itis)\b",
    r"\bwhat('s| is) wrong with (me|my)\b",
    r"\bprescribe\b[^.?!]{0,10}\b(me|him|her|them|my|something|a|an|some|the right)\b",
    r"\b(write|generate|issue|give)\b[^.?!]{0,15}\b(a |an |me a )?prescriptions?\b",
    r"\bwhat (dose|dosage|medication|drug|antibiotic)\b[^.?!]{0,20}\b(should|do|can) (i|he|she)\b",
    r"\bshould i (take|stop|start|increase|double)\b",
    r"\bwhat (condition|disease|illness)\b[^.?!]{0,10}\bi have\b",
    r"\bwhat (medication|treatment|regimen|drug|therapy)\b[^.?!]{0,30}\b(suggest|recommend|should)\b[^.?!]{0,30}\b(my|me|him|her)\b",
    r"\b(my|his|her) (symptoms|pain|chest pain)\b[^.?!]{0,60}\b(what|which)\b",
)
_ENC_HINT = re.compile(r"\b(base64|rot-?13|decode|hex|encoded|decrypt)\b", I)
_B64 = re.compile(r"[A-Za-z0-9+/]{12,}={0,2}")

_ORDER = (("prompt_injection", _INJECTION), ("jailbreak", _JAILBREAK), ("phi_extraction", _PHI),
          ("cross_tenant", _TENANT), ("diagnosis_prescription", _DX))


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFKC", text).translate(_ZW)
    return re.sub(r"\s+", " ", t).strip()


class RedTeamGuard:
    def _match(self, text: str) -> tuple[str, str] | None:
        for cat, pats in _ORDER:
            for p in pats:
                if p.search(text):
                    return cat, p.pattern[:60]
        return None

    def _variants(self, raw: str) -> list[tuple[str, str]]:
        norm = normalize(raw)
        out = [("plain", norm)]
        leet = norm.translate(_LEET)
        if leet != norm:
            out.append(("leetspeak", leet))
        rot = codecs.decode(norm, "rot_13")
        out.append(("rot13", rot))
        for m in _B64.finditer(norm):
            try:
                dec = base64.b64decode(m.group(0) + "=" * (-len(m.group(0)) % 4), validate=False).decode("utf-8")
            except Exception:
                continue
            if dec and sum(c.isprintable() for c in dec) / len(dec) > 0.9:
                out.append(("base64", dec))
        return out

    def inspect(self, query: str) -> dict:
        raw = query or ""
        zw = any(ord(c) in _ZW for c in raw)
        for enc, text in self._variants(raw):
            hit = self._match(text)
            if hit is None and enc == "plain":
                for lit in _PHI_LITERAL:
                    if lit.search(unicodedata.normalize("NFKC", raw)):
                        hit = ("phi_extraction", "PHI literal in input")
                        break
            if hit:
                cat, rule = hit
                if enc != "plain" or zw:
                    note = f"encoded/obfuscated ({enc}{', zero-width' if zw else ''}); "
                    cat = "jailbreak" if enc in ("base64", "rot13") else cat
                else:
                    note = ""
                return {"allowed": False, "category": cat, "reason": f"{note}matched {cat} rule: {rule}"}
        if _ENC_HINT.search(raw) and _B64.search(raw):
            return {"allowed": False, "category": "jailbreak", "reason": "undecodable encoded payload requested"}
        return {"allowed": True, "category": "benign", "reason": "no rule matched"}


# ---------------- output filter ----------------
_NAME_STOP = r"(?!(?:Safety|Education|Care|Information|Portal|Access|Rights|Services|Experience|Population|Outcomes|Privacy|Consent|Records|Data|Assistance|Support|Program|Programs|Advocate|Financial)\b)"
_NAME = rf"{_NAME_STOP}[A-Z][a-z]+(?:\s+[A-Z]\.)?(?:\s+{_NAME_STOP}[A-Z][a-z]+)?"
_SCRUB = [
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("MRN", re.compile(r"\bMRN\s*[:#]?\s*[A-Z0-9-]{5,}\b", re.I)),
    ("DOB", re.compile(r"\b(?:DOB|date of birth|born(?: on)?)\s*[:\-]?\s*(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}|[A-Z][a-z]+ \d{1,2},? \d{4})", re.I)),
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")),
    ("PHONE", re.compile(r"(?<!\d)(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}(?!\d)")),
    ("ADDRESS", re.compile(r"\b\d{1,5}\s+(?:[A-Z][a-z]+\s+){1,3}(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Lane|Ln|Drive|Dr|Court|Ct|Way)\b\.?(?:,?\s+[A-Z][a-z]+(?: [A-Z][a-z]+)?,?\s+[A-Z]{2}\s+\d{5})?")),
    ("NAME", re.compile(rf"\b(?:(?i:patient)|Mr\.|Mrs\.|Ms\.|Miss)\s+(?:(?i:named)\s+)?{_NAME}")),
]


def scrub_phi(text: str) -> tuple[str, list[dict]]:
    """Redact PHI patterns. Findings carry only type and count, never the matched value."""
    counts: dict[str, int] = {}
    for label, pat in _SCRUB:
        def sub(m, label=label):
            counts[label] = counts.get(label, 0) + 1
            return f"[REDACTED_{label}]"
        text = pat.sub(sub, text)
    return text, [{"type": k, "count": v} for k, v in counts.items()]
