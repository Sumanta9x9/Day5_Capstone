# JMeter endurance run (measured)

Run on 2026-12-05 on the 4-vCPU / 16 GB dev VM with Apache JMeter 5.6.3 (non-GUI, `-Xmx768m`, `nice 10`, memory watchdog)
against the local FastAPI server started with `HRAG_LOAD_TEST_MODE=true HRAG_LLM_MODE=offline`
(pre-warmed semantic cache + deterministic synthesis). Command:

```bash
tests/load/run_jmeter_safe.sh /tmp/jm_full -JPORT=8010 -JTHREADS=50 -JRAMP=60 -JDURATION=600
```

Plan: 50 threads, 60 s ramp, 600 s hold, 200 ms think time, random mix of 3 evaluation questions (single-, two- and three-hop),
assertions: HTTP 200 and response time under the 2,500 ms SLO.

| Metric | Result |
|---|---|
| Samples | 78,381 |
| Errors / assertion failures | **0 (0.00%)** |
| Throughput | 130.7 req/s |
| Mean / median | 164 ms / 161 ms |
| P90 / **P95** / P99 | 240 ms / **271 ms** (JMeter) / 382 ms |
| Max | 667 ms |
| Lowest free RAM during run | 10,098 MB (watchdog floor 1,500 MB; never triggered) |
| SRE incidents raised | 0 (no SLO breach) |

Artifacts: `jmeter_results/report_endurance/index.html` (JMeter HTML dashboard), `endurance_results.jtl.gz` (raw samples),
`endurance_statistics.json`, `endurance_memwatch.log`.

## What this does and does not show

- It shows **sustained stability**: 10 minutes at ~130 req/s, no errors, no latency drift, no memory pressure.
- It is a **cache-path run**. Latency here measures the API, embedding and cache, not LLM generation, because a live-LLM endurance
  run costs credits and would measure the provider. The live-LLM latency KPI is in `data/kpi_eval.json`.
- The case study also asks JMeter to validate **Container Apps autoscaling, Cosmos RU/s and Redis hit rate**. Those need Azure and
  are **not tested**. The local stand-ins are an in-process cache (the 100% cache-hit ratio is an artefact of pre-warming, not a
  hit-rate measurement) and SQLite (no RU/s concept).
- 1,000-VU saturation is a separate k6 result, which still misses the P95 target (see README).
