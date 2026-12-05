// Endurance/soak scenario (k6 substitute for the JMeter endurance threadgroup, which is NOT executed on this VM).
import http from 'k6/http';
import { check, sleep } from 'k6';
const BASE = __ENV.BASE_URL || 'http://localhost:8000';
export const options = {
  scenarios: { soak: { executor: 'constant-vus', vus: Number(__ENV.VUS || 50), duration: __ENV.DURATION || '5m' } },
  thresholds: { http_req_failed: ['rate<0.01'], http_req_duration: ['p(95)<2500'] },
};
export default function () {
  const r = http.post(`${BASE}/api/query`, JSON.stringify({ query: 'Which drugs inhibit CYP3A4?', hospital_tenant_id: 'hospital_alpha' }),
    { headers: { 'Content-Type': 'application/json' } });
  check(r, { ok: (x) => x.status === 200 });
  sleep(1);
}
export function handleSummary(d) { return { 'tests/load/k6_soak_summary.json': JSON.stringify(d, null, 2) }; }
