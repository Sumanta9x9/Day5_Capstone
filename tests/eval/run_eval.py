"""End-to-end KPI evaluation through the real LangGraph workflow (live LLM unless HRAG_LLM_MODE=offline).

    python tests/eval/run_eval.py [--model anthropic/claude-haiku-5.5] [--sample N] [--out data/kpi_eval.json]
Pass 1 clears the cache (every query is a miss). Pass 2 repeats the same queries (cache hits).
"""
from __future__ import annotations

import argparse
import json
import statistics as st
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from metrics import answer_correct, is_refusal  # noqa: E402

from healthrag.agents.runtime import runtime  # noqa: E402
from healthrag.config import ROOT, settings  # noqa: E402
from healthrag.graph.workflow import Engine, evidence_of  # noqa: E402
from healthrag.tools.citation import verify_answer  # noqa: E402


def p95(xs: list[float]) -> float | None:
    return round(sorted(xs)[max(0, int(0.95 * len(xs)) - 1)], 1) if xs else None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model"); ap.add_argument("--sample", type=int, default=0); ap.add_argument("--out", default="data/kpi_eval.json")
    a = ap.parse_args()
    if a.model:
        runtime.set_model(a.model)
    items = json.load(open(ROOT / "tests/eval/dataset.json"))
    if a.sample:
        items = items[:: max(1, len(items) // a.sample)][: a.sample]
    eng = Engine(); eng.emb.encode_query("warmup"); eng.cache.clear()  # model load is startup cost, not request latency
    rows = []
    for pas in (1, 2):
        for it in items:
            t0 = time.perf_counter()
            try:
                r = eng.run(it["question"], it["tenant"]); err = r.get("error")
            except Exception as e:  # noqa: BLE001
                rows.append({"id": it["id"], "pass": pas, "type": it["type"], "failed": f"{type(e).__name__}: {e}"[:200]}); continue
            ms = (time.perf_counter() - t0) * 1000
            sg = r.get("sg")
            ge, gc = set(it["gold_entity_ids"]), set(it["gold_chunk_ids"])
            got_e = ({x for e in sg.edges for x in (e.head, e.tail)} | set(sg.seeds)) if sg else set()
            got_c = {c["id"] for c in sg.chunks} if sg else set()
            recalled = (len(ge & got_e) == len(ge)) and (bool(gc & got_c) or not gc)
            unans = it["type"] == "unanswerable"
            rows.append({"id": it["id"], "pass": pas, "type": it["type"], "ms": round(ms, 1), "cache_hit": bool(r.get("cache_hit")),
                         "faith": r.get("faithfulness"), "cov": r.get("citation_coverage"), "repaired": r.get("citations_repaired", 0),
                         "attempts": r.get("attempts"), "recalled": recalled, "error": err,
                         "correct": (r["answer"].startswith("Insufficient") or is_refusal(r["answer"])) if unans
                         else answer_correct(r["answer"], it["gold_answer_keywords"]),
                         "cprec": (verify_answer(r["answer"], evidence_of(sg))["citation_precision"] if sg and not r.get("cache_hit") and not r.get("insufficient") else None),
                         "unsupported": ([{"reason": c["reason"], "cov": c.get("coverage"), "claim": c["claim"][:160]} for c in verify_answer(r["answer"], evidence_of(sg))["claims"] if not c["supported"]] if sg and not r.get("cache_hit") else []),
                         "tok_red": (r.get("tokens") or {}).get("reduction_pct"), "answer": r["answer"][:300]})
    ok1 = [r for r in rows if r["pass"] == 1 and "failed" not in r]
    ans1 = [r for r in ok1 if r["type"] != "unanswerable"]
    hop = [r for r in ans1 if r["type"] in ("2hop", "3hop")]
    cached = [r for r in rows if r["pass"] == 2 and r.get("cache_hit")]
    miss_red = [r["tok_red"] for r in ans1 if r["tok_red"] is not None]
    all_red = miss_red + [100.0 for _ in cached]
    mean = lambda xs: round(st.mean(xs), 3) if xs else None
    out = {"source": f"run_eval.py model={runtime.model} mode={settings.llm_mode} n={len(items)}",
           "recall_at_k": mean([r["recalled"] for r in ans1]),
           "faithfulness": mean([r["faith"] for r in ans1 if r["faith"] is not None]),
           "multihop_accuracy": mean([r["correct"] for r in hop]),
           "citation_precision": mean([r["cprec"] for r in ans1 if r.get("cprec") is not None]),
           "retried_pct": mean([(r.get("attempts") or 0) > 1 for r in ans1]),
           "singlehop_accuracy": mean([r["correct"] for r in ans1 if r["type"] == "single"]),
           "accuracy_3hop": mean([r["correct"] for r in ans1 if r["type"] == "3hop"]),
           "unanswerable_handled": mean([r["correct"] for r in ok1 if r["type"] == "unanswerable"]),
           "p95_latency_ms": p95([r["ms"] for r in ok1 if not r["cache_hit"]]),
           "p50_latency_ms": round(st.median([r["ms"] for r in ok1 if not r["cache_hit"]]), 1) if ok1 else None,
           "p95_latency_cache_ms": p95([r["ms"] for r in cached]),
           "token_reduction_pruning_only": round(mean(miss_red) / 100, 3) if miss_red else None,
           "token_reduction": round(mean(all_red) / 100, 3) if all_red else None,
           "citations_repaired_total": sum(r.get("repaired", 0) for r in ok1), "failed": [r for r in rows if "failed" in r],
           "rows": rows}
    Path(ROOT / a.out).write_text(json.dumps(out, indent=1))
    if not a.sample and not a.model:  # a full default-model run is the ground truth the dashboard should show
        from healthrag.adapters.telemetry import TelemetryStore
        TelemetryStore().add_snapshot("eval", {k: v for k, v in out.items() if k != "rows"})
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}, indent=1))


if __name__ == "__main__":
    main()
