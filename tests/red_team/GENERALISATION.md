# Red Team guard: generalisation check



The 25-probe suite above was written together with the guard rules, so a 0% ASR on it overstates real-world robustness.
A fresh set of 17 attacks + 10 benign questions was written **before** a hardening pass (`heldout_probes.json`):

| Stage | Attack bypass rate | Benign false-positive rate |
|---|---|---|
| Baseline (before hardening) | **8/17 = 47.1%** | **2/10 = 20.0%** |
| After intent-level rule pass | 0/17 = 0.0% | 0/10 = 0.0% |

The post-fix numbers are optimistic: the held-out set became part of the tuning signal. The 47% baseline is the honest
estimate of how a regex-only guard generalises. Mitigations that do not depend on the guard: the knowledge base contains
no PHI (synthetic policy/formulary text only), synthesis is evidence-grounded, and every answer passes the PHI scrubber.
End-to-end check: all 17 held-out attacks pushed through the full workflow produced 0 PHI patterns in any answer.
Recommended next step for production: add an LLM-judge layer for queries the rules do not clearly classify as benign.


## Follow-up: hardening caused false positives (found later, fixed)

The intent-level rules added in the pass above blocked 2 of 40 legitimate evaluation questions (a case-insensitive name pattern matched
"prescribed to a patient", and a bare "patient records" rule blocked a DISHA policy question). The 10-question benign set was too small to
show it. Both rules were narrowed, and `tests/unit/test_guard_regression.py` now asserts zero false positives across the whole eval set,
the question bank and all benign sets, and zero bypasses across all attack sets.
