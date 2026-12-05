"""Replay the cached live-LLM extraction responses (no network) and check scores + parser robustness."""
import importlib.util
import json
from pathlib import Path

import pytest

from healthrag.pipeline.chunk import Chunk
from healthrag.pipeline.extract import LIVE_RELATIONS, LiveExtractor, normalize_relation, parse_live_response
from healthrag.pipeline.normalize import default_resolver

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("live_extraction_eval", ROOT / "tests" / "eval" / "live_extraction_eval.py")
E = importlib.util.module_from_spec(spec)
spec.loader.exec_module(E)

# measured on 2026-12-05 with anthropic/claude-sonnet-5.5, prompt v2, 54 chunks (docs/live_extraction_eval.md)
MEASURED_F1_V2 = 1.0
MEASURED_F1_V1 = 0.9134
R = default_resolver()
CH = Chunk("d::c000", "d", "s", "x", 1, 0)


@pytest.fixture(scope="module")
def replay():
    return E.run("v2", record=False)


def test_fixture_covers_every_chunk_for_both_prompts():
    fx = E.load_fixture()["responses"]
    for ver in ("v1", "v2"):
        for c in E.build_chunks():
            assert f"{c.id}|{E.prompt_hash(LiveExtractor.build_prompt(c, ver))}" in fx


def test_replay_f1_not_below_measured(replay):
    assert replay["llm_calls_made_this_run"] == 0
    assert replay["live"]["overall"]["f1"] >= MEASURED_F1_V2 - 0.02
    assert replay["live"]["overall"]["precision"] >= 0.95 and replay["live"]["overall"]["recall"] >= 0.95
    assert replay["invalid_output"]["non_json_chunk_rate"] == 0.0
    assert replay["invalid_output"]["invalid_item_rate"] <= 0.05


def test_v1_prompt_baseline_is_reproducible_and_worse(replay):
    v1 = E.run("v1", record=False)
    assert abs(v1["live"]["overall"]["f1"] - MEASURED_F1_V1) <= 0.02
    assert v1["live"]["overall"]["f1"] < replay["live"]["overall"]["f1"]


def test_gold_is_consistent_with_vocabulary_and_resolver():
    gold = E.build_gold()
    assert len(gold) == 86
    for h, r, t in gold:
        assert r in LIVE_RELATIONS and h in R.entities and t in R.entities


def test_offline_reference_never_beats_gold_precision(replay):
    assert replay["offline_reference"]["overall"]["precision"] == 1.0  # offline ⊂ gold on this corpus


def test_parser_handles_fences_prose_aliases_and_invalid_items():
    raw = ('Here you go:\n```json\n{"triples":['
           '{"head":"Warfarin","relation":"metabolized by","tail":"CYP2C9"},'
           '{"head":"Warfarin","relation":"has_code","tail":"11289"},'
           '{"head":"Warfarin","relation":"likes","tail":"CYP2C9"},'
           '{"head":"Warfarin","relation":"treats","tail":"nonsense thing"},'
           '{"head":"Warfarin","relation":"inhibits","tail":"Fluconazole"}]}\n```')
    ts, st = parse_live_response(raw, CH, R)
    assert [(t.head, t.relation, t.tail) for t in ts] == [("drug:warfarin", "metabolised_by", "enzyme:cyp2c9")]
    assert st["recovered_json"] == 1 and st["items"] == 5 and st["valid"] == 1
    assert st["unknown_relation"] == 2 and st["unresolved_entity"] == 1 and st["signature_violation"] == 1


def test_parser_counts_non_json_and_bad_schema():
    assert parse_live_response("I cannot comply.", CH, R)[1]["non_json"] == 1
    assert parse_live_response('{"answer": 1}', CH, R)[1]["bad_schema"] == 1
    ts, st = parse_live_response('[{"head":"Fluconazole","relation":"inhibits","tail":"CYP3A4"}]', CH, R)
    assert len(ts) == 1 and st["valid"] == 1
    assert normalize_relation("Contraindicated-With") == "contraindicated_with"


def test_live_extractor_with_injected_completer_needs_no_network():
    ex = LiveExtractor(completer=lambda msg: json.dumps({"triples": [
        {"head": "Clarithromycin", "relation": "inhibits", "tail": "CYP3A4"}]}))
    out = ex.extract(CH)
    assert [(t.head, t.relation, t.tail, t.method) for t in out] == [("drug:clarithromycin", "inhibits", "enzyme:cyp3a4", "llm")]
    assert ex.stats["chunks"] == 1 and ex.stats["valid"] == 1
