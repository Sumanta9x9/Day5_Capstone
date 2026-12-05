# RCA Report: INC-28e76b10 (latency_spike under 1,000-VU load)

> **Provenance.** This incident was raised by the Observability agent from *real* telemetry produced by the k6 spike test
> (`tests/load/k6_stress_test.js`, 50 -> 500 -> 1,000 VUs, 3m15s) against the local API in `HRAG_LOAD_TEST_MODE`
> (pre-warmed cache + deterministic synthesis, because a 4-vCPU VM cannot push 1,000 VUs through a live LLM).
> The analysis below is the RCA agent's own output for that incident. It was **not** run on Azure.
>
> **Status: proposal PENDING human approval. Nothing in this report has been applied to the system.**

## Load-test context (measured)
| Metric | Value |
|---|---|
| Requests completed | 23,694 at 121 req/s |
| Error rate (http_req_failed) | 0.00% (threshold < 1%: **pass**) |
| P50 / P95 / max latency | 4433 ms / 7568 ms / 7804 ms |
| P95 threshold < 2,500 ms | **FAIL**: single-process server saturated |
| Cache hit ratio | 100% (pre-warmed) |

SRE behaviour observed: the load-shedding path throttled `max_hops` 2 -> 1 and restored it 60 times (every audit entry carries
who/what/when/why, e.g. `in_flight=8 >= 8`); the Observability agent opened 35 `latency_spike` incidents and SRE marked each
`resolved` after applying `reduce_max_hops`. See "Findings about our own agents" for why that resolution is misleading.

---

## RCA agent output (verbatim)


## Summary
P95 latency 7519 ms exceeds 2500 ms

## Timeline
- 10:05:56Z incident INC-28e76b10 opened (latency_spike)
- 10:05:56Z Observability -> SRE: Raised latency_spike: P95 latency 7519 ms exceeds 2500 ms
- 10:05:57Z SRE -> Observability: Applied reduce_max_hops per runbook RB-001; validation passed. State: {'max_hops': 1, 'circuit_open': False, 'model': 'anthropic/claude-sonnet-5.5', 'load_shed': False}

## Evidence
- Window: 50 traces; recall proxy None, faithfulness 1.0, P95 7301 ms, cache hit 1.00, errors 0, 429s 0, datastore throttles 0
- H-saturation: traces 0c1046d7bc8b, fe9ce853319c, 614b50847873, 13d261bd9bdb, 1abb45f14174
- H-latency-load: traces ffa6cf28e834, 3d428be5ce9d, 511633d1ae0a, 792f5d0e7d78, b21bf9a3b8a1
- H-stale-cache: traces 0c1046d7bc8b, fe9ce853319c, 614b50847873, 13d261bd9bdb, 1abb45f14174

## Hypotheses
1. **Server saturation: requests queue for a free worker (cache hits are slow too)** (confidence 0.75): P95 7301 ms vs budget 2500 ms while cache hit ratio is 1.00 and there are 0 errors: slow responses without graph/LLM work point at queueing, not retrieval.
2. **Load or slow retrieval driving latency** (confidence 0.45): P95 latency 7301 ms vs budget 2500 ms.
3. **Semantic cache serving stale or mismatched entries** (confidence 0.3): Cache hit ratio 1.00; stale hits can mask or distort recall.
4. **Embedding / index drift degrading retrieval quality** (confidence 0.2): Recall proxy averages None (target 0.90) with 0 hard errors and 0 anomalous traces: quality fell without failures, the signature of vector drift.
5. **Wide graph traversal pulling noisy neighbours** (confidence 0.1): Average hops used 1.0; deep traversal dilutes context when entry points are poor.
6. **Upstream LLM provider pressure** (confidence 0.05): 0 rate-limit and 0 datastore throttle errors in window.

## Root cause
Most likely: Server saturation: requests queue for a free worker (cache hits are slow too) (confidence 0.75). Not proven; based on telemetry correlation only.

## Remediation
Proposed runbook entry: `latency_spike` -> `serve_cache` {}. Mitigate: keep serving cache and shed excess load. Reducing max_hops will NOT help (cached requests do not traverse the graph). Human action: scale out replicas or raise worker concurrency.

## Rollback
Remove the approved runbook entry and have SRE restore defaults (max_hops, model, circuit closed, load shed off).

## Approval required
Yes. This proposal is `pending_approval`. RCA never changes the live system; a human must approve, after which SRE applies it on recurrence.

## LLM enrichment (advisory)
The top hypothesis is the strongest and most diagnostic: the detail that cache hits are slow too points to queueing before the request reaches any cache or retrieval logic, which fits worker or thread-pool saturation. The second is vague and overlaps with the first, since "load" is really a cause of saturation, and slow retrieval would not explain slow cache hits, so it should be split into specific, testable claims (e.g., vector store latency vs. upstream load). The third hypothesis is the weakest for a latency spike, because stale or mismatched cache entries are a correctness problem rather than a speed problem, and it would more likely make responses faster, so I'd rank it last unless cache lookups themselves (e.g., embedding or similarity search) turn out to be the slow step.


---

## Findings about our own agents (discovered by this load test, then fixed)

The first k6 run exposed three defects. They are documented here because an RCA report that hides them would not be audit-ready.

1. **Observability blind spot (fixed).** Latency was measured inside the request handler, after the request had already waited for a
   worker thread. Clients saw P95 = 11.1 s while telemetry showed ~100 ms, so no incident fired. Latency is now measured from request
   arrival at the event loop.
2. **Latency rule ignored cache hits (fixed).** `latency_spike` looked only at uncached requests; with 100% cache hits it could never fire.
   It now uses the worst of uncached and all-served P95.
3. **RCA analysed the wrong window and had no saturation hypothesis (fixed).** RCA read the *latest* 50 traces (after the load had
   ended: P95 = 20 ms), so it blamed "stale cache" at confidence 0.3. It now reconstructs the window around the incident and includes a
   saturation hypothesis. The first run's wrong conclusion is the reason for this section.

## Remaining weaknesses (not fixed)

- **SRE "resolved" is not "recovered".** SRE validates that runtime state matches the action it applied, not that latency recovered. Every
  one of the 35 incidents was marked `resolved` while P95 kept rising (3.4 s -> 7.5 s). `reduce_max_hops` cannot help a saturated cache path.
  A production SRE agent must re-measure the SLO after remediation and escalate to RCA when it does not improve.
- **Incident storm.** One sustained condition produced 35 incidents. Needs de-duplication per condition and a re-open instead of a new incident.
- **Throttle flapping.** Max-hops toggled 60 times in 3 minutes; it needs hysteresis.
- **Capacity.** The real fix is horizontal scale (more replicas behind Azure Container Apps autoscaling, shared Redis cache). A single
  Python process peaked at ~120 req/s here. The KPI "P95 < 2,500 ms at 1,000 VUs" is **not met** on this VM; it was not tested on Azure.
