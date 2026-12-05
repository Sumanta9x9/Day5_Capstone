"""SRE/RCA exercised by REAL pressure: an HTTP 429 from a local provider stub and a request-unit budget on the graph store."""
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from stubs.llm_stub import LLMStub  # noqa: E402

from healthrag.adapters.graph_vector import DatastoreThrottled, RUBucket  # noqa: E402
from healthrag.config import settings  # noqa: E402
from healthrag.graph.llm import LLMRateLimited, complete  # noqa: E402


def test_ru_bucket_throttles_then_refills():
    b = RUBucket(10)
    b.charge(8)
    with pytest.raises(DatastoreThrottled) as e:
        b.charge(8)
    assert "cosmos" in str(e.value).lower() and "429" in str(e.value) and e.value.retry_after_ms > 0
    time.sleep(0.5)
    b.charge(4)  # refilled ~5 RU
    assert RUBucket(0).charge(10**9) is None  # disabled: never throttles


def test_llm_http_429_is_raised_as_rate_limited(monkeypatch):
    stub = LLMStub()
    stub.start()
    monkeypatch.setattr(settings, "llm_base_url", stub.url)
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy")
    try:
        assert complete("s", "u", "m-ok") == stub.answer
        stub.limit_models = {"m-limited"}
        with pytest.raises(LLMRateLimited):
            complete("s", "u", "m-limited")
        assert complete("s", "u", "m-ok")  # the fallback model is still served
    finally:
        stub.stop()


def test_real_429s_trigger_sre_fallback_and_recovery(tmp_path, monkeypatch):
    """Provider rate-limits the primary model -> traces carry 429 -> SRE switches model -> recovery verified."""
    from healthrag.api.service import Service
    from healthrag.agents.runtime import runtime
    stub = LLMStub()
    stub.start()
    for k, v in dict(llm_base_url=stub.url, llm_mode="live", load_test_mode=False,
                     telemetry_db_path=tmp_path / "t.db", runbook_path=tmp_path / "rb.json").items():
        monkeypatch.setattr(settings, k, v)
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy")
    runtime.reset()
    try:
        svc = Service()
        svc.sre.validation_window_s = 1.5
        stub.limit_models = {settings.llm_model}
        q = "Which formulary drug that is metabolised by CYP2C9 is affected by fluconazole?"
        codes = [svc.query(q + f" ({i})", "hospital_alpha", None)[0] for i in range(4)]
        assert codes == [503] * 4
        res = svc.scan()
        assert any(r.get("status") in ("mitigating", "resolved") for r in res)
        assert runtime.model == settings.llm_fallback_model
        assert svc.query(q + " retry", "hospital_alpha", None)[0] == 200  # fallback model answers
        for i in range(3):
            svc.query(q + f" ok{i}", "hospital_alpha", None)
        for _ in range(120):  # the background scan may also validate; either way the end state is the same
            svc.sre.validate_pending()
            inc = next(i for i in svc.telemetry.list_incidents() if i["kind"] == "rate_limit_429")
            if inc["status"] == "resolved":
                break
            time.sleep(0.1)
        assert inc["status"] == "resolved" and inc["recovery"]["verified"] and inc["recovery"]["recovered"]
    finally:
        stub.stop()
        runtime.reset()


def test_ru_throttle_opens_the_circuit_for_real(tmp_path, monkeypatch):
    """A tight RU budget makes real reads fail with a Cosmos-style 429 -> cosmos_throttle incident -> circuit opens."""
    from healthrag.api.service import Service
    from healthrag.agents.runtime import runtime
    for k, v in dict(llm_mode="offline", load_test_mode=False, telemetry_db_path=tmp_path / "t.db",
                     runbook_path=tmp_path / "rb.json", ru_per_second=40.0).items():
        monkeypatch.setattr(settings, k, v)
    runtime.reset()
    try:
        svc = Service()
        codes = [svc.query(f"Which formulary drug that is metabolised by CYP2C9 is affected by fluconazole? v{i}", "hospital_alpha", None)[0]
                 for i in range(12)]
        assert 503 in codes
        svc.scan()
        assert runtime.circuit_open and runtime.load_shed
        assert any(i["kind"] == "cosmos_throttle" for i in svc.telemetry.list_incidents())
        assert svc.engine.store.ru.throttled > 0
    finally:
        runtime.reset()
