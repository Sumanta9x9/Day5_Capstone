# Live LLM triple extraction: validation

Command: `python tests/eval/live_extraction_eval.py --replay [--prompt v1|v2]` (no network; reads
`tests/fixtures/live_extraction_responses.json`). Recording: `--record` (needs `OPENROUTER_API_KEY`, only calls the model for
chunks missing from the fixture). Unit test: `tests/unit/test_live_extraction_replay.py`.

Setup: model `anthropic/claude-sonnet-5.5` via OpenRouter, temperature 0.1 (`extraction_temperature`), 54 chunks of the
hospital_alpha synthetic corpus (all documents except the beta-only addendum, 7,433 tokens), one call per chunk. Recorded 2026-12-05.
Cached raw responses are keyed by `chunk_id|sha256(prompt)[:16]`; both prompt versions are in the fixture.

## Gold and its limits (read this first)

* Gold is **not a human annotation**. It is 86 `(head, relation, tail)` facts derived from the structured tables in
  `scripts/gen_synthetic.py` (inhibitors, substrates, DDI severity, renal rows, PA rules with ICD-10/CPT, drug-condition,
  warfarin-INR), plus 20 governance facts that the generator only states in prose (SOP -> HIPAA/DISHA, PA rule -> SOP-PRIV-05,
  renal impairment -> RDP-01). Every gold fact is stated in the corpus text.
* The `OfflineExtractor` is scored against the same gold as a reference: P 1.000, R 0.942 (81/86), F1 0.970. Its 5 misses
  are all `policy applies_to procedure` (CPT column cells are bare numbers that `resolve_all` skips). Not fixed here, because
  changing offline extraction changes the built graph.
* Scoring is corpus level (set of triples after canonical resolution; symmetric relations unordered), not per chunk.
* **Prompt v2 was written after reading v1's errors on this same corpus and gold.** v2 numbers are in-sample and optimistic.
  There is no held-out document set, so do not read F1 = 1.000 as expected out-of-corpus performance. The synthetic text is
  also regular and templated.

## Results

| | Precision | Recall | F1 | invalid items / total | chunks w/ non-JSON |
|---|---|---|---|---|---|
| v1 (original prompt, as it existed) | 0.908 | 0.919 | 0.913 | 126 / 314 (40.1%) | 0 / 54 |
| v2 (relation glossary + rules) | 1.000 | 1.000 | 1.000 | 2 / 172 (1.2%) | 0 / 54 |
| offline reference | 1.000 | 0.942 | 0.970 | n/a | n/a |

v2 per relation (tp / gold): applies_to 13/13, contraindicated_with 4/4, governed_by 16/16, inhibits 6/6, interacts_with 5/5,
metabolised_by 9/9, monitored_by 1/1, requires_dose_adjustment 9/9, requires_prior_auth 7/7, treats 16/16 (all P = R = 1.0).
v1 per relation: applies_to P 0.667 / R 0.462, contraindicated_with P 0.444 / R 1.0 (5 Major-severity pairs mislabelled);
all other relations 1.0.

Invalid-output breakdown (items): v1 = 98 unknown relation (all `has_code`), 12 unresolved entity, 16 signature violation;
v2 = 2 unresolved entity (the model named an entity outside the registry), 0 others. Responses that were valid JSON only
after stripping prose or code fences: 8/54 (v1), 9/54 (v2) despite `response_format=json_object`; the parser recovers these.

## Bugs found and fixed (src/healthrag/pipeline/extract.py)

1. **`has_code` in the allowed list.** The prompt offered it, the model emitted 98 triples with a code string as the tail, which
   resolves to the head entity (a self-loop) and the old code silently dropped them. Codes are alias data, never edges; the
   vocabulary offered to and accepted from the LLM is now `LIVE_RELATIONS` (no `has_code`).
2. **No relation semantics or direction in the prompt.** v1 mislabelled `Severity: Major` pairs as `contraindicated_with`,
   used `governed_by` for prior authorization, `requires_dose_adjustment` with a drug tail, and linked PA rules to drugs
   instead of ICD-10/CPT targets. v2 adds a typed glossary (head -> tail) and table-row rules.
3. **No `max_tokens` / reasoning control.** The extractor now sets `max_tokens=4000` and `reasoning.effort=minimal`
   (reasoning tokens count against `max_tokens` on this model).
4. **Fragile parsing.** Old code did `json.loads(raw)`, losing any response with prose or a code fence. Now tolerant, with
   relation spelling normalisation (`metabolized by` -> `metabolised_by`) and per-reason validity counters
   (`non_json`, `bad_schema`, `unknown_relation`, `unresolved_entity`, `signature_violation`, `self_loop`).
5. `LiveExtractor(completer=...)` accepts an injected completion function so replay and tests need no network.

## Not verified / caveats

* One run per prompt at temperature 0.1: run-to-run variance was not measured (replay is deterministic only because it is cached).
* One model only; the fallback model (haiku) was not evaluated.
* A re-record is needed whenever chunking or prompt text changes (hash keys change); `test_fixture_covers_every_chunk_...` fails then.
* LiveExtractor is still not used by the default ingest (`HRAG_LLM_MODE=offline` builds the committed graph); this evaluation
  validates the extractor in isolation, not a graph rebuilt from live triples.
* Spend: 54 calls for v1 (plus 3 smoke calls reused from cache) and 54 for v2.
