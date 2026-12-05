// Grafana k6 staged stress test: 50 -> 500 -> 1,000 VUs against concurrent multi-hop Graph RAG queries.
// Run:  BASE_URL=http://localhost:8000 ~/tools/k6 run tests/load/k6_stress_test.js
// Server should be started with HRAG_LOAD_TEST_MODE=true for the spike run (pre-warmed cache + deterministic
// synthesis stub; a 4-vCPU VM cannot push 1,000 VUs through a live LLM). See README for both runs.
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Trend, Rate, Counter } from 'k6/metrics';

const BASE = __ENV.BASE_URL || 'http://localhost:8000';
const queryLatency = new Trend('graphrag_latency_ms', true);
const cacheHits = new Rate('graphrag_cache_hit');
const breakerSeen = new Counter('sre_circuit_breaker_responses');

export const options = {
  scenarios: {
    ramp: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: '30s', target: 50 },
        { duration: '45s', target: 500 },
        { duration: '60s', target: 1000 },   // spike
        { duration: '30s', target: 1000 },   // hold: SRE breaker should activate here
        { duration: '30s', target: 0 },
      ],
      gracefulRampDown: '10s',
    },
  },
  thresholds: {
    http_req_failed: ['rate<0.01'],
    http_req_duration: ['p(95)<2500'],
    graphrag_latency_ms: ['p(95)<2500'],
  },
  summaryTrendStats: ['avg', 'min', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
};

const QUERIES = [
  'Which drugs inhibit CYP3A4 and require renal dose adjustment?',
  'What prior authorization applies to a co-prescribed CYP2D6 substrate?',
  'Are there contraindications between warfarin and fluconazole?',
  'What does the HIPAA SOP require before disclosing records to a third party?',
  'Which ICD-10 codes are covered under the specialty drug prior-auth policy?',
];

export default function () {
  const q = QUERIES[Math.floor(Math.random() * QUERIES.length)];
  const res = http.post(`${BASE}/api/query`,
    JSON.stringify({ query: q, hospital_tenant_id: 'hospital_alpha' }),
    { headers: { 'Content-Type': 'application/json' }, timeout: '30s' });
  const ok = check(res, { 'status 200 or 503-breaker': (r) => r.status === 200 || r.status === 503 });
  if (res.status === 503) breakerSeen.add(1);
  if (res.status === 200) {
    const body = res.json();
    queryLatency.add(res.timings.duration);
    cacheHits.add(body.cache_hit ? 1 : 0);
  }
  sleep(Math.random() * 0.5);
}

export function handleSummary(data) {
  return { 'tests/load/k6_summary.json': JSON.stringify(data, null, 2) };
}
