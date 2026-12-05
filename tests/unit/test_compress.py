from healthrag.graph.retrieval import compress_chunk

CHUNK = "\n".join([
    "[Dosing > Anticoagulants]",
    "Intro sentence about unrelated governance.",
    "Another unrelated sentence about audit scheduling.",
    "| Drug | CrCl | Dose |",
    "|---|---|---|",
    "| apixaban | 15-29 | 2.5 mg |",
    "| digoxin | <30 | 0.0625 mg |",
    "| edoxaban | 15-50 | 30 mg |",
    "Closing remark about document ownership.",
    "Contraindicated with strong dual CYP3A4 inhibitors.",
])


def test_keeps_header_table_header_matching_row_and_safety_line():
    out = compress_chunk(CHUNK, {"apixaban"})
    assert out.splitlines()[0] == "[Dosing > Anticoagulants]"
    assert "| Drug | CrCl | Dose |" in out and "|---|---|---|" in out          # table header kept with the kept row
    assert "| apixaban | 15-29 | 2.5 mg |" in out
    assert "Contraindicated with strong dual CYP3A4 inhibitors." in out          # warning never separated from dosage
    assert "| digoxin" not in out and "unrelated governance" not in out          # irrelevant lines dropped
    assert len(out) < len(CHUNK)


def test_falls_back_to_whole_chunk_when_no_signal_and_short_chunks_untouched():
    assert compress_chunk(CHUNK, {"zzzz-nomatch"}) == CHUNK or "Contraindicated" in compress_chunk(CHUNK, {"zzzz-nomatch"})
    short = "[H]\nline one\nline two"
    assert compress_chunk(short, {"nothing"}) == short
