"""SRE must verify that a remediation recovered the SLO, not just that its state change applied."""
from healthrag.adapters.telemetry import TelemetryStore
from healthrag.agents.observability import ObservabilityAgent
from healthrag.agents.runbook import Runbook
from healthrag.agents.runtime import RuntimeState
from healthrag.agents.sre import SREAgent


def _env(tmp_path):
    store, clock = TelemetryStore(tmp_path / "t.db"), {"t": 1000.0}
    rt = RuntimeState()
    sre = SREAgent(store, Runbook(tmp_path / "rb.json"), rt, clock=lambda: clock["t"], validation_window_s=15)
    return store, rt, sre, clock, ObservabilityAgent(store)


def _real_incident(store, kind="latency_spike"):  # no inject_ids: a real (non-synthetic) incident
    return store.add_incident(kind, "high", {"agent_path": ["Observability"], "audit": [],
                                              "evidence": {"metrics": {"p95_latency_ms": 7000.0}}})


def _traces(store, ts, ms, n=6, **kw):
    for i in range(n):
        store.add_trace({"trace_id": f"x{ts}-{i}", "ts": ts + i * 1e-3, "ok": True, "latency_ms": ms, **kw})


def test_real_incident_is_mitigating_not_resolved(tmp_path):
    store, rt, sre, clock, _ = _env(tmp_path)
    iid = _real_incident(store)
    res = sre.handle(store.get_incident(iid))
    assert res["status"] == "mitigating" and store.get_incident(iid)["status"] == "mitigating"
    assert sre.validate_pending() == []  # window not elapsed


def test_recovery_verified_resolves(tmp_path):
    store, rt, sre, clock, _ = _env(tmp_path)
    iid = _real_incident(store)
    sre.handle(store.get_incident(iid))
    _traces(store, 1005.0, 900.0)
    clock["t"] += 20
    assert sre.validate_pending()[0]["status"] == "resolved"
    inc = store.get_incident(iid)
    assert inc["status"] == "resolved" and inc["recovery"]["recovered"] is True


def test_ineffective_remediation_escalates_to_rca(tmp_path):
    store, rt, sre, clock, _ = _env(tmp_path)
    iid = _real_incident(store)
    sre.handle(store.get_incident(iid))
    _traces(store, 1005.0, 8000.0)  # latency kept rising
    clock["t"] += 20
    r = sre.validate_pending()[0]
    inc = store.get_incident(iid)
    assert r["escalated"] and inc["status"] == "escalated_rca" and inc["remediation_ineffective"]
    assert any(h["to"] == "RCA" for h in store.list_handoffs(iid))


def test_no_traffic_resolves_unverified_only_after_waiting(tmp_path):
    store, rt, sre, clock, _ = _env(tmp_path)
    iid = _real_incident(store)
    sre.handle(store.get_incident(iid))
    clock["t"] += 20
    assert sre.validate_pending() == [] and store.get_incident(iid)["status"] == "mitigating"
    clock["t"] += 40
    assert sre.validate_pending()[0]["verified"] is False


def test_two_failed_validations_open_circuit(tmp_path):
    store, rt, sre, clock, _ = _env(tmp_path)
    for kind, base in (("latency_spike", 1005.0), ("rate_limit_429", 1006.0)):
        iid = _real_incident(store, kind)
        sre.handle(store.get_incident(iid))
        if kind == "latency_spike":
            _traces(store, base, 9000.0)
        else:
            _traces(store, base, 100.0, ok=False, error="429 rate limit")
    clock["t"] += 20
    sre.validate_pending()
    assert rt.circuit_open


def test_one_open_incident_per_kind(tmp_path):
    store, rt, sre, clock, obs = _env(tmp_path)
    import time
    now = time.time()
    _traces(store, now - 5, 9000.0, n=8)
    first = obs.check_thresholds()
    assert [b["kind"] for b in first] == ["latency_spike"]
    _traces(store, time.time() + 1, 9500.0, n=8)
    assert obs.check_thresholds() == []  # recurrence is recorded, not a new incident
    incs = [i for i in store.list_incidents() if i["kind"] == "latency_spike"]
    assert len(incs) == 1 and incs[0]["occurrences"] >= 2


def test_kpi_snapshot_roundtrip_survives_reset(tmp_path):
    store = TelemetryStore(tmp_path / "t.db")
    assert store.latest_snapshot("eval") is None
    store.add_snapshot("eval", {"recall_at_k": 0.95})
    store.reset()
    assert store.latest_snapshot("eval")["recall_at_k"] == 0.95
