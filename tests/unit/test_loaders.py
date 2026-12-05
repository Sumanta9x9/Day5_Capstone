"""PDF/DOCX loaders: triples from the binary copy must equal triples from the markdown original."""
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("pypdf")
pytest.importorskip("docx")
pytest.importorskip("reportlab")

from healthrag.pipeline.chunk import chunk_markdown
from healthrag.pipeline.extract import OfflineExtractor
from healthrag.pipeline.loaders import SUPPORTED, load_document
from healthrag.pipeline.normalize import Resolver

ROOT = Path(__file__).resolve().parents[2]
BIN = ROOT / "data" / "synthetic_binary"
SYN = ROOT / "data" / "synthetic"
DOCS = ["hipaa_privacy_sop", "breach_response_sop", "renal_dosing_policy", "cyp450_inhibition_table"]
R = Resolver()


@pytest.fixture(scope="module", autouse=True)
def _binary_docs():
    if not all((BIN / f"{d}.{e}").exists() for d in DOCS for e in ("pdf", "docx")):
        subprocess.run([sys.executable, str(ROOT / "scripts" / "gen_binary_docs.py")], check=True)


def triples(doc_id, text):
    ex = OfflineExtractor(R)
    return {(t.head, t.relation, t.tail) for c in chunk_markdown(doc_id, text, R) for t in ex.extract(c)}


def md_tables(text):
    return [l for l in text.splitlines() if l.startswith("|") and not set(l) <= set("|-: ")]


@pytest.mark.parametrize("ext", ["pdf", "docx"])
@pytest.mark.parametrize("doc", DOCS)
def test_triples_equal_markdown_original(doc, ext):
    orig = (SYN / f"{doc}.md").read_text()
    got = load_document(f"{doc}.{ext}", (BIN / f"{doc}.{ext}").read_bytes())
    a, b = triples(doc, orig), triples(doc, got)
    assert a, "reference document must yield triples"
    assert a == b, f"only in md: {sorted(a - b)}; only in {ext}: {sorted(b - a)}"
    # table rows survive as markdown rows and the first header is recovered
    assert len(md_tables(got)) == len(md_tables(orig))
    assert got.lstrip().startswith("# ")


@pytest.mark.parametrize("ext", ["pdf", "docx"])
def test_headers_and_warning_blocks_preserved(ext):
    got = load_document(f"renal_dosing_policy.{ext}", (BIN / f"renal_dosing_policy.{ext}").read_bytes())
    assert "## Scope" in got and "## Dose adjustment table" in got and "## Escalation" in got
    assert any(l.startswith("> ") and "Metformin is contraindicated" in l for l in got.splitlines())
    c = [c for c in chunk_markdown("r", got, R) if "Dose adjustment table" in c.section][0]
    assert "| Fluconazole (Diflucan)" in c.text and "Metformin is contraindicated" in c.text  # table glued to warning


def test_md_json_unchanged_and_unsupported():
    assert load_document("x.md", b"# Hi\n") == "# Hi\n"
    assert load_document("fhir.json", b'{"resourceType":"Bundle","entry":[{"resource":{"resourceType":"X","id":"a","title":"T"}}]}').startswith("# Fhir")
    with pytest.raises(ValueError):
        load_document("x.exe", b"")
    assert {".pdf", ".docx", ".md", ".json"} == set(SUPPORTED)


def test_pdf_heuristics_without_font_metadata():
    from healthrag.pipeline.loaders import pdf_text_to_markdown
    page = ("My Policy Title\n\nSome sentence here.\nwrapped line.\n\nDrug      Dose     Note\n"
            "Warfarin  5 mg     x\nApixaban  2 mg\n\nWarning: be careful.\n")
    out = pdf_text_to_markdown([page])
    assert out.startswith("# My Policy Title")
    assert "Some sentence here. wrapped line." in out
    assert "| Apixaban | 2 mg |  |" in out  # empty trailing cell survives
    assert "> Warning: be careful." in out


def test_ingest_discovers_binary_docs(tmp_path):
    from healthrag.adapters.blob import LocalBlobStore
    from healthrag.pipeline.ingest import load_docs
    blob = LocalBlobStore(tmp_path / "blob")
    for n in ("renal_dosing_policy.pdf", "hipaa_privacy_sop.docx", "breach_response_sop.pdf"):
        blob.put("t", n, (BIN / n).read_bytes())
    blob.put("t", "breach_response_sop.md", (SYN / "breach_response_sop.md").read_bytes())
    docs = load_docs("t", blob)
    assert set(docs) == {"renal_dosing_policy", "hipaa_privacy_sop", "breach_response_sop", "breach_response_sop_md"} or \
        len(docs) == 4
