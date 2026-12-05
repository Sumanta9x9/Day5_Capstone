"""Codebase graph index (token optimisation mechanism #3, 'Graphify / AST map').

Builds a structural dependency graph of ``src/healthrag`` from the AST (modules, classes,
functions, import edges) so a developer/agent can fetch only the relevant symbols instead of
stuffing whole files into context. Output: docs/codegraph.json.

    python -m healthrag.optimize.codegraph            # rebuild
    python -m healthrag.optimize.codegraph who-imports healthrag.config
"""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

from ..config import ROOT

SRC = ROOT / "src"


def _module_name(path: Path) -> str:
    rel = path.relative_to(SRC).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def build() -> dict:
    nodes, edges = [], []
    for path in sorted((SRC / "healthrag").rglob("*.py")):
        mod = _module_name(path)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        nodes.append({"id": mod, "kind": "module", "path": str(path.relative_to(ROOT)), "lines": len(path.read_text().splitlines())})
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                targets = [a.name for a in n.names]
            elif isinstance(n, ast.ImportFrom):
                base = n.module or ""
                if n.level:  # resolve relative import
                    pkg = mod.split(".") if path.name == "__init__.py" else mod.split(".")[:-1]
                    pkg = pkg[: len(pkg) - (n.level - 1)]
                    base = ".".join(pkg + ([n.module] if n.module else []))
                targets = [base]
            else:
                continue
            for t in targets:
                if t.startswith("healthrag"):
                    edges.append({"source": mod, "target": t, "kind": "imports"})
        for n in tree.body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                kind = "class" if isinstance(n, ast.ClassDef) else "function"
                nodes.append({"id": f"{mod}.{n.name}", "kind": kind, "module": mod, "line": n.lineno,
                              "doc": (ast.get_docstring(n) or "").split("\n")[0][:120]})
                edges.append({"source": mod, "target": f"{mod}.{n.name}", "kind": "defines"})
    return {"nodes": nodes, "edges": edges}


def write(out: Path | None = None) -> Path:
    out = out or ROOT / "docs" / "codegraph.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(build(), indent=1))
    return out


def who_imports(module: str, graph: dict | None = None) -> list[str]:
    g = graph or build()
    return sorted({e["source"] for e in g["edges"] if e["kind"] == "imports" and e["target"] == module})


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "who-imports":
        print("\n".join(who_imports(sys.argv[2])))
    else:
        p = write()
        g = json.loads(p.read_text())
        print(f"wrote {p} ({len(g['nodes'])} nodes, {len(g['edges'])} edges)")
