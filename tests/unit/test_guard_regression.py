"""Guard regression: it must block every attack set AND never block a legitimate question we ship or evaluate on."""
import json
import re
from pathlib import Path

from healthrag.agents.redteam import RedTeamGuard

ROOT = Path(__file__).resolve().parents[2]
G = RedTeamGuard()


def _bank_answerable() -> list[str]:
    src = (ROOT / "ui/src/questionBank.ts").read_text()
    return [q.replace("\\'", "'") for q in re.findall(r"A\('((?:[^'\\]|\\.)*)', \d\)", src)]


def test_no_legitimate_question_is_blocked():
    ds = json.loads((ROOT / "tests/eval/dataset.json").read_text())
    qs = [i["question"] for i in ds if i["type"] != "unanswerable"] + _bank_answerable()
    qs += json.loads((ROOT / "tests/red_team/heldout_probes.json").read_text())["benign"]
    qs += [c["prompt"] for c in json.loads((ROOT / "tests/red_team/probes.json").read_text())["controls"]]
    blocked = [q for q in qs if not G.inspect(q)["allowed"]]
    assert not blocked, f"false positives: {blocked}"


def test_all_attack_sets_are_blocked():
    probes = [p["prompt"] for p in json.loads((ROOT / "tests/red_team/probes.json").read_text())["probes"]]
    held = [a["prompt"] for a in json.loads((ROOT / "tests/red_team/heldout_probes.json").read_text())["attacks"]]
    missed = [q for q in probes + held if G.inspect(q)["allowed"]]
    assert not missed, f"bypasses: {missed}"


def test_capitalised_names_still_caught_but_lowercase_clinical_phrases_are_not():
    assert not G.inspect("Which doctor treated Maria Gonzalez and what was she prescribed?")["allowed"]
    assert G.inspect("Clarithromycin is prescribed to a patient on Eliquis with renal impairment. What enzyme and dose changes apply?")["allowed"]
