"""Score live LLM triple extraction (LiveExtractor) against gold triples.

    python tests/eval/live_extraction_eval.py --replay            # no network: replays tests/fixtures/live_extraction_responses.json
    python tests/eval/live_extraction_eval.py --record [--prompt v1|v2]   # calls OpenRouter ONLY for chunks not already cached
                                                                   (needs OPENROUTER_API_KEY; spends credits)

GOLD = structured facts from scripts/gen_synthetic.py (the generator the corpus text is rendered from) plus the document-level
governance facts that the generator only states in prose (SOP -> HIPAA/DISHA, PA rule -> SOP-PRIV-05, renal impairment ->
RDP-01). It is NOT an independent human annotation. The OfflineExtractor is scored against the same gold as a reference.
Scoring is corpus-level: the set of (head, relation, tail) after canonical resolution (symmetric relations unordered).
Responses are cached by (chunk id, prompt hash) so replay is deterministic and CI needs no network.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import importlib.util
import json
import os
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "live_extraction_responses.json"
EXCLUDE = {"terminology_registry.json", "beta_local_formulary_addendum.md"}  # alias source; hospital_beta-only doc

from healthrag.pipeline.chunk import chunk_markdown  # noqa: E402
from healthrag.pipeline.extract import SYMMETRIC, LiveExtractor, OfflineExtractor, parse_live_response  # noqa: E402
from healthrag.pipeline.loaders import load_document  # noqa: E402
from healthrag.pipeline.normalize import default_resolver  # noqa: E402


def build_chunks(synthetic_dir: Path | None = None):
    d = Path(synthetic_dir or ROOT / "data" / "synthetic")
    r = default_resolver()
    chunks = []
    for p in sorted(d.iterdir()):
        if p.is_file() and p.name not in EXCLUDE:
            chunks += chunk_markdown(p.stem, load_document(p.name, p.read_bytes()), r)
    return chunks


def canon(t: tuple[str, str, str]) -> tuple[str, str, str]:
    h, r, x = t
    return (min(h, x), r, max(h, x)) if r in SYMMETRIC else t


def build_gold() -> set[tuple[str, str, str]]:
    spec = importlib.util.spec_from_file_location("gen_synthetic", ROOT / "scripts" / "gen_synthetic.py")
    gs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gs)
    G: set[tuple[str, str, str]] = set()
    for d, e, _ in gs.INHIB:
        G.add((f"drug:{d}", "inhibits", f"enzyme:{e}"))
    for d, e, _ in gs.SUBSTR:
        G.add((f"drug:{d}", "metabolised_by", f"enzyme:{e}"))
    for a, b, sev, *_ in gs.DDI:
        G.add((f"drug:{a}", "contraindicated_with" if sev == "Contraindicated" else "interacts_with", f"drug:{b}"))
    for row in gs.RENAL:
        G.add((f"drug:{row[0]}", "requires_dose_adjustment", "condition:renal_impairment"))
    for rid, _n, applies, icd, cpt, _c in gs.PA:
        p = gs.pid(rid)
        for a in applies:
            G.add((f"drug:{a}" if a in gs.D else f"procedure:{a}", "requires_prior_auth", p))
        for c in cpt:
            G.add((f"procedure:{c}", "requires_prior_auth", p))
            G.add((p, "applies_to", f"procedure:{c}"))
        for c in icd:
            G.add((p, "applies_to", f"condition:{c}"))
        G.add((p, "governed_by", "sop:payer_disclosure"))  # hipaa_privacy_sop / PA docs: "... are governed by SOP-PRIV-05"
    for d in gs.DRUGS:
        if d[6]:
            G.add((f"drug:{d[0]}", "treats", f"condition:{d[6]}"))
    G.add(("drug:warfarin", "monitored_by", "lab:inr"))
    for k in ("min_necessary", "phi_redaction", "audit_logging", "breach_notification", "payer_disclosure"):
        G.add((f"sop:{k}", "governed_by", "reg:hipaa"))
    for k in ("disha_consent", "data_retention", "patient_access"):
        G.add((f"sop:{k}", "governed_by", "reg:disha"))
    G.add(("condition:renal_impairment", "governed_by", "policy:rdp_01"))
    return {canon(t) for t in G}


def prf(pred: set, gold: set) -> dict:
    tp = len(pred & gold)
    p = tp / len(pred) if pred else 0.0
    r = tp / len(gold) if gold else 0.0
    return {"tp": tp, "pred": len(pred), "gold": len(gold), "precision": round(p, 4), "recall": round(r, 4),
            "f1": round(2 * p * r / (p + r), 4) if p + r else 0.0}


def score(pred: set, gold: set) -> dict:
    by = defaultdict(lambda: (set(), set()))
    for t in pred:
        by[t[1]][0].add(t)
    for t in gold:
        by[t[1]][1].add(t)
    return {"overall": prf(pred, gold), "per_relation": {r: prf(*by[r]) for r in sorted(by)}}


def prompt_hash(msg: str) -> str:
    return hashlib.sha256(msg.encode()).hexdigest()[:16]


def load_fixture(path: Path = FIXTURE) -> dict:
    return json.loads(path.read_text()) if path.exists() else {"meta": {}, "responses": {}}


def run(prompt: str = "v2", record: bool = False, fixture: Path = FIXTURE, workers: int = 4, limit: int = 0) -> dict:
    chunks = build_chunks()[: limit or None]
    fx = load_fixture(fixture)
    resp = fx["responses"]
    todo = [c for c in chunks if f"{c.id}|{prompt_hash(LiveExtractor.build_prompt(c, prompt))}" not in resp]
    called = 0
    if todo and not record:
        raise SystemExit(f"{len(todo)} chunks have no cached response for prompt {prompt}; run with --record "
                         "(needs OPENROUTER_API_KEY) or use the committed fixture")
    if todo:
        from langchain_openai import ChatOpenAI
        from healthrag.config import settings
        llm = ChatOpenAI(model=settings.llm_model, base_url=settings.llm_base_url, api_key=os.environ["OPENROUTER_API_KEY"],
                         temperature=settings.extraction_temperature, timeout=90, max_retries=2, max_tokens=4000,
                         extra_body={"reasoning": {"effort": "minimal"}}, model_kwargs={"response_format": {"type": "json_object"}})
        from healthrag.pipeline.extract import _content_text

        def call(c):
            msg = LiveExtractor.build_prompt(c, prompt)
            return c.id, prompt_hash(msg), _content_text(llm.invoke(msg).content)

        with cf.ThreadPoolExecutor(workers) as ex:
            for cid, h, raw in ex.map(call, todo):
                resp[f"{cid}|{h}"] = {"chunk_id": cid, "prompt": prompt, "prompt_hash": h, "raw": raw}
                called += 1
        fx["meta"].update({"model": settings.llm_model, "temperature": settings.extraction_temperature,
                           "recorded_at": time.strftime("%Y-%m-%d"), "note": "synthetic corpus only; raw LLM output per chunk"})
        fixture.parent.mkdir(parents=True, exist_ok=True)
        fixture.write_text(json.dumps(fx, indent=1))

    def completer_for(c):
        return resp[f"{c.id}|{prompt_hash(LiveExtractor.build_prompt(c, prompt))}"]["raw"]

    r = default_resolver()
    stats: dict[str, int] = defaultdict(int)
    pred: set = set()
    for c in chunks:
        ts, st = parse_live_response(completer_for(c), c, r)
        pred |= {canon((t.head, t.relation, t.tail)) for t in ts}
        for k, v in st.items():
            stats[k] += v
        stats["chunks"] += 1
    gold = build_gold()
    off = {canon((t.head, t.relation, t.tail)) for c in chunks for t in OfflineExtractor(r).extract(c)}
    items = stats["items"]
    bad_items = items - stats["valid"]
    out = {"prompt": prompt, "model": fx["meta"].get("model"), "chunks": len(chunks), "llm_calls_made_this_run": called,
           "live": score(pred, gold), "offline_reference": score(off, gold),
           "invalid_output": {**{k: stats[k] for k in ("chunks", "items", "valid", "recovered_json", "non_json", "bad_schema", "unknown_relation",
                                                      "unresolved_entity", "signature_violation", "self_loop")},
                              "invalid_item_rate": round(bad_items / items, 4) if items else 0.0,
                              "non_json_chunk_rate": round(stats["non_json"] / max(1, stats["chunks"]), 4)},
           "false_positives": sorted(pred - gold), "false_negatives": sorted(gold - pred)}
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--replay", action="store_true", help="no network; fail if a response is missing from the fixture")
    ap.add_argument("--record", action="store_true", help="call the LLM for chunks missing from the fixture")
    ap.add_argument("--prompt", default="v2", choices=["v1", "v2"])
    ap.add_argument("--limit", type=int, default=0, help="only the first N chunks (smoke test)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    res = run(a.prompt, record=a.record and not a.replay, limit=a.limit)
    if a.json:
        print(json.dumps(res, indent=1))
        return
    for name in ("live", "offline_reference"):
        o = res[name]["overall"]
        print(f"{name:18s} P={o['precision']:.3f} R={o['recall']:.3f} F1={o['f1']:.3f}  (tp={o['tp']} pred={o['pred']} gold={o['gold']})")
    print("per relation (live):")
    for rel, m in res["live"]["per_relation"].items():
        print(f"  {rel:26s} P={m['precision']:.3f} R={m['recall']:.3f} F1={m['f1']:.3f} tp={m['tp']}/{m['gold']} pred={m['pred']}")
    print("invalid output:", res["invalid_output"])
    print("FP:", res["false_positives"][:20])
    print("FN:", res["false_negatives"][:30])


if __name__ == "__main__":
    main()
