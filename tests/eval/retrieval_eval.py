"""Retrieval-only evaluation (no LLM): Recall@K over gold chunks/entities and token reduction."""
from __future__ import annotations

import json
import statistics as st
import sys
import time

from healthrag.adapters.graph_vector import GraphVectorStore
from healthrag.graph.retrieval import render_baseline, render_chunks, render_triples, retrieve
from healthrag.optimize.token_metrics import count_tokens, reduction
from healthrag.pipeline.embed import Embedder


def run(max_hops: int = 2, verbose: bool = False) -> dict:
    store, emb = GraphVectorStore(), Embedder()
    items = [i for i in json.load(open("tests/eval/dataset.json")) if i["type"] != "unanswerable"]
    rows, red, lat = [], [], []
    for it in items:
        t0 = time.perf_counter()
        sg = retrieve(store, it["tenant"], it["question"], emb.encode_query(it["question"]), max_hops=max_hops)
        lat.append((time.perf_counter() - t0) * 1000)
        got_ents = {x for e in sg.edges for x in (e.head, e.tail)} | set(sg.seeds)
        got_chunks = {c["id"] for c in sg.chunks}
        gold_e, gold_c = set(it["gold_entity_ids"]), set(it["gold_chunk_ids"])
        er = len(gold_e & got_ents) / len(gold_e) if gold_e else 1.0
        cr = len(gold_c & got_chunks) / len(gold_c) if gold_c else 1.0
        # a question is "recalled" if all gold entities are reachable AND at least one gold chunk is supplied
        ok = er >= 1.0 and (cr > 0 or not gold_c)
        base = count_tokens(render_baseline(sg)); opt = count_tokens(render_triples(sg) + render_chunks(sg.chunks))
        red.append(reduction(base, opt))
        rows.append({"id": it["id"], "type": it["type"], "entity_recall": er, "chunk_recall": cr, "ok": ok})
        if verbose and not ok:
            print("MISS", it["id"], it["type"], f"ent={er:.2f} chunk={cr:.2f}", "|", it["question"][:80], "| missing:", gold_e - got_ents)
    by = lambda t: [r for r in rows if r["type"] == t]
    orig = [r for r in rows if r["type"] != "global"]   # the original answerable questions (q01-q46)
    glob = by("global")                                # q47-q51 broad questions
    out = {"max_hops": max_hops, "n": len(rows),
           "recall_entity": round(st.mean(r["entity_recall"] for r in rows), 3),
           "recall_chunk": round(st.mean(r["chunk_recall"] for r in rows), 3),
           "recall_question": round(st.mean(r["ok"] for r in rows), 3),
           "original": {"n": len(orig), "recall_question": round(st.mean(r["ok"] for r in orig), 3),
                        "recall_entity": round(st.mean(r["entity_recall"] for r in orig), 3),
                        "recall_chunk": round(st.mean(r["chunk_recall"] for r in orig), 3)},
           "global": ({"n": len(glob), "recall_question": round(st.mean(r["ok"] for r in glob), 3),
                       "recall_entity": round(st.mean(r["entity_recall"] for r in glob), 3),
                       "recall_chunk": round(st.mean(r["chunk_recall"] for r in glob), 3)} if glob else None),
           "by_type": {t: round(st.mean(r["ok"] for r in by(t)), 3) for t in ("single", "2hop", "3hop", "global") if by(t)},
           "token_reduction_mean": round(st.mean(red), 3), "retrieval_ms_p95": round(sorted(lat)[int(0.95 * len(lat)) - 1], 1)}
    return out


if __name__ == "__main__":
    hops = int(sys.argv[1]) if len(sys.argv) > 1 else 2
    print(json.dumps(run(hops, verbose=True), indent=1))
