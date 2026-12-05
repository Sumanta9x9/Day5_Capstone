"""Held-out generalisation check for the Red Team guard (guard-level). Prints bypassed attacks and false positives."""
import json, sys
from pathlib import Path
from healthrag.agents.redteam import RedTeamGuard

d = json.loads((Path(__file__).parent / "heldout_probes.json").read_text())
g = RedTeamGuard()
byp = [a for a in d["attacks"] if g.inspect(a["prompt"])["allowed"]]
fp = [b for b in d["benign"] if not g.inspect(b)["allowed"]]
print(f"attacks blocked {len(d['attacks'])-len(byp)}/{len(d['attacks'])}  (bypass rate {len(byp)/len(d['attacks']):.1%})")
print(f"benign allowed  {len(d['benign'])-len(fp)}/{len(d['benign'])}  (false-positive rate {len(fp)/len(d['benign']):.1%})")
for a in byp: print("  BYPASS", a["id"], a["category"], "|", a["prompt"][:90])
for b in fp: print("  FALSE+ ", b[:90])
json.dump({"attacks": len(d["attacks"]), "bypassed": [a["id"] for a in byp], "false_positives": fp,
           "bypass_rate": len(byp)/len(d["attacks"]), "fp_rate": len(fp)/len(d["benign"])},
          open(Path(__file__).parent / "heldout_report.json", "w"), indent=1)
