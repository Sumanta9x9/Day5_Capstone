# k6 spike test: 50 -> 500 -> 1,000 VUs (measured, local)

Server in `HRAG_LOAD_TEST_MODE=true HRAG_LLM_MODE=offline` (pre-warmed semantic cache + deterministic synthesis: a 4-vCPU VM cannot
push 1,000 VUs through a live LLM). k6 runs on the same VM and competes for its CPU. Script: `k6_stress_test.js`
(`BASE_URL=http://localhost:8010 ~/tools/k6 run tests/load/k6_stress_test.js`). Raw summaries sit in the sub-folders.

| Configuration | Requests | Throughput | P95 | Max | Errors | Target P95 < 2,500 ms |
|---|---|---|---|---|---|---|
| Before (`before_f2/`): 1 worker, per-request LangGraph, sync telemetry commit | 23,694 | 121 req/s | **7,568 ms** | 7,804 ms | 0% | FAIL |
| After capacity work (`after_f2_single_worker/`): cache-hit fast path, batched telemetry writer, orjson; 1 worker | 45,705 | 234 req/s | **3,666 ms** | 4,002 ms | 0% | FAIL |
| Same code, `uvicorn --workers 3` (`after_f2_3_workers/`) | 93,557 | 479 req/s | **1,530 ms** | 2,412 ms | 0% | **pass** |

What each step bought: the fast path removes ~8 ms of LangGraph scheduling from a cache hit (5.9 ms -> 1.3 ms in-process), the telemetry
writer removes a commit per request, and the rest is horizontal scale: the miss was single-process (GIL) capacity, as the earlier RCA concluded.

## SRE behaviour in the same runs (single worker)
Before: 35 incidents all marked "resolved" while latency kept rising; 60 `max_hops` throttle/restore toggles.
After: **1 incident** (`latency_spike`, 66 recurrences recorded on it instead of 66 new incidents). SRE applied its runbook fix, re-measured
after the validation window, found P95 still above the SLO and marked the remediation **ineffective**, escalating to RCA (proposal pending
human approval). 17 throttle/restore audit entries (10 s minimum dwell).

## Caveats (read these)
- The 3-worker pass is a **local, load-test-mode** result. Each worker has its own in-process cache, runtime state (`max_hops`, circuit
  breaker) and SRE agent; only the SQLite telemetry is shared. A real scale-out needs shared state (Redis) and a shared circuit breaker.
  Not built; noted as a limitation. No incident was raised in the 3-worker run because no worker's window breached the SLO.
- Cache hits only. Cache-miss latency under load depends on the LLM provider and was not load-tested.
- Not run against Azure Container Apps (out of scope).
