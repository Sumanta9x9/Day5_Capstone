"""Canonical entity resolution (brand/generic/RxNorm/ICD-10/CPT -> ONE node id).

Data-driven from ``data/alias_table.json``, which is generated from the synthetic
terminology registry (``data/synthetic/terminology_registry.json``):
    python -m healthrag.pipeline.normalize --build
"""
from __future__ import annotations

import json
import re
import sys
from functools import lru_cache
from pathlib import Path

from ..config import ROOT, settings

ALIAS_PATH = ROOT / "data" / "alias_table.json"
REGISTRY_NAME = "terminology_registry.json"

_CODE_RE = re.compile(r"^[A-Z]\d{2}(\.\d+)?$")


def build_alias_table(registry: list[dict]) -> dict:
    """registry rows -> {entities:{id:{type,name,description,aliases,codes}}}."""
    ents = {}
    for r in registry:
        codes = {}
        for c in r.get("codes", []):
            k, v = c.split(":", 1)
            codes[k] = v
        aliases = [r["name"], *r.get("synonyms", [])]
        for k, v in codes.items():
            aliases += [v, f"{k.replace('icd10', 'ICD-10')} {v}" if k == "icd10" else f"{k.upper() if k=='cpt' else 'RxNorm'} {v}"]
        ents[r["id"]] = {"type": r["type"], "name": r["name"], "description": r.get("description", ""),
                         "aliases": list(dict.fromkeys(aliases)), "codes": codes}
    return {"entities": ents}


def write_alias_table(path: Path = ALIAS_PATH, synthetic_dir: Path | None = None) -> dict:
    src = Path(synthetic_dir or settings.synthetic_dir) / REGISTRY_NAME
    table = build_alias_table(json.loads(src.read_text()))
    path.write_text(json.dumps(table, indent=1))
    return table


class Resolver:
    """resolve(text)->entity_id|None ; resolve_all(text)->[entity_id] in order of first mention."""

    def __init__(self, alias_table: dict | None = None, path: Path | None = None) -> None:
        if alias_table is None:
            p = Path(path or ALIAS_PATH)
            if not p.exists():
                alias_table = write_alias_table(p)
            else:
                alias_table = json.loads(p.read_text())
        self.entities: dict[str, dict] = alias_table["entities"]
        self.exact: dict[str, str] = {}
        scan = []  # (alias, id)
        for eid, e in self.entities.items():
            for a in e["aliases"]:
                key = self._norm(a)
                self.exact.setdefault(key, eid)
                if a.isdigit():  # bare numbers only resolve via resolve(); scanning needs 'RxNorm 123'
                    continue
                scan.append((a, eid))
        scan.sort(key=lambda x: -len(x[0]))
        self.scan_map: dict[str, tuple[str, bool]] = {}
        for a, eid in scan:
            short_acr = len(a) <= 3 and not _CODE_RE.match(a) and a.upper() == a
            self.scan_map.setdefault(a.lower(), (eid, short_acr))
        alts = "|".join(re.escape(a) for a, _ in scan)
        self._rx = re.compile(rf"(?<![A-Za-z0-9])(?:{alts})(?![A-Za-z0-9])(?!\.\d)", re.I) if alts else None

    @staticmethod
    def _norm(s: str) -> str:
        return re.sub(r"\s+", " ", s.strip().lower())

    def resolve(self, text: str) -> str | None:
        """Exact (case-insensitive) alias/code lookup; falls back to the first mention in ``text``."""
        hit = self.exact.get(self._norm(text))
        if hit:
            return hit
        found = self.resolve_all(text)
        return found[0] if found else None

    def resolve_all(self, text: str) -> list[str]:
        if not self._rx:
            return []
        out: list[str] = []
        for m in self._rx.finditer(text):
            eid, short_acr = self.scan_map[m.group(0).lower()]
            if short_acr and m.group(0) != m.group(0).upper():
                continue  # 'af' / 'cap' in prose must not match acronyms
            if eid not in out:
                out.append(eid)
        return out

    def mentions(self, text: str) -> list[tuple[int, int, str]]:
        """[(start, end, entity_id)] for every mention (used by the extractor)."""
        res = []
        for m in (self._rx.finditer(text) if self._rx else []):
            eid, short_acr = self.scan_map[m.group(0).lower()]
            if short_acr and m.group(0) != m.group(0).upper():
                continue
            res.append((m.start(), m.end(), eid))
        return res

    def etype(self, eid: str) -> str:
        return self.entities[eid]["type"]


@lru_cache(maxsize=1)
def default_resolver() -> Resolver:
    return Resolver()


if __name__ == "__main__":
    if "--build" in sys.argv:
        t = write_alias_table()
        print(f"wrote {ALIAS_PATH} with {len(t['entities'])} entities")
