from __future__ import annotations

from langchain_core.tools import tool

from ..agents.redteam import scrub_phi


@tool
def phi_redaction_scrubber(text: str) -> dict:
    """Redact HIPAA/DISHA PHI (SSN, MRN, DOB, phone, email, names with a patient cue, addresses) from text.
    Returns {"clean": str, "findings": [{"type": str, "count": int}]}. Findings never contain the matched value."""
    clean, findings = scrub_phi(text)
    return {"clean": clean, "findings": findings}
