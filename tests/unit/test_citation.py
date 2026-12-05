from healthrag.tools.citation import split_claims, verify_answer

EV = {"e1": "drug:clarithromycin contraindicated_with drug:simvastatin Clarithromycin Simvastatin"}


def test_citation_after_period_stays_with_claim():
    ans = "Clarithromycin is contraindicated with Simvastatin. [Source: ddi | e1]"
    assert len(split_claims(ans)) == 1
    assert verify_answer(ans, EV)["faithfulness"] == 1.0


def test_uncited_and_fabricated_citations_fail():
    assert verify_answer("Clarithromycin is contraindicated with Simvastatin and always safe.", EV)["faithfulness"] == 0.0
    assert verify_answer("Clarithromycin is contraindicated with Simvastatin. [Source: ddi | e999]", EV)["faithfulness"] == 0.0


def test_unrelated_claim_with_valid_id_fails_overlap():
    assert verify_answer("Metformin requires continuous glucose monitoring approval. [Source: ddi | e1]", EV)["faithfulness"] == 0.0


def test_markdown_headings_and_labels_are_not_claims():
    ans = "## Reasoning chain\n**Hop 1: shared enzymes**\n- Clarithromycin is contraindicated with Simvastatin. [Source: ddi | e1]\n"
    assert len(split_claims(ans)) == 1
    assert verify_answer(ans, EV)["faithfulness"] == 1.0


def test_repair_attaches_citation_only_when_evidence_supports_claim():
    from healthrag.tools.citation import repair_citations
    ev = {"e1": EV["e1"]}
    good, n = repair_citations("Clarithromycin is contraindicated with Simvastatin.", ev, {"e1": "ddi"})
    assert n == 1 and "[Source: ddi | e1]" in good and verify_answer(good, ev)["faithfulness"] == 1.0
    bad, n2 = repair_citations("Metformin requires continuous glucose monitoring approval.", ev, {"e1": "ddi"})
    assert n2 == 0 and verify_answer(bad, ev)["faithfulness"] == 0.0


def test_mandated_disclaimers_are_not_claims_but_real_claims_still_count():
    ans = ("- Clarithromycin is contraindicated with Simvastatin. [Source: ddi | e1]\n"
           "- This is policy information only, not a prescription.\n"
           "- Final coding decisions require clinician and billing-staff judgement.\n"
           "- Metformin requires continuous glucose monitoring approval. [Source: ddi | e1]")
    r = verify_answer(ans, EV)
    assert len(r["claims"]) == 2 and r["faithfulness"] == 0.5   # fabricated claim still fails


def test_multi_source_citation_forms_are_parsed_and_verified():
    from healthrag.tools.citation import iter_citations
    assert iter_citations("x [Source: d1 | e1; d2 | e2]") == [("d1", "e1"), ("d2", "e2")]
    assert iter_citations("x [Source: d1 | e1, e2] y [Source: d3 | e3]") == [("d1", "e1"), ("d1", "e2"), ("d3", "e3")]
    ev = {"e1": EV["e1"], "e2": "drug:simvastatin metabolised_by enzyme:cyp3a4 Simvastatin"}
    ok = "Clarithromycin is contraindicated with Simvastatin. [Source: ddi | e1; cyp | e2]"
    assert verify_answer(ok, ev)["faithfulness"] == 1.0
    fake = "Clarithromycin is contraindicated with Simvastatin. [Source: ddi | e1; cyp | e999]"
    assert verify_answer(fake, ev)["faithfulness"] == 0.0           # one fabricated id in the group still fails
