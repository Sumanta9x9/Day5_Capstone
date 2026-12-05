"""Build tests/eval/dataset.json from labeled questions; gold_chunk_ids are resolved from the
ingested hospital_alpha store (chunks of the gold docs that contain an answer keyword).
Run after ingest:  python tests/eval/build_dataset.py"""
import json
import sys
from pathlib import Path

from healthrag.adapters.graph_vector import GraphVectorStore

F, FA, FE = "formulary_cardiovascular", "formulary_anti_infective_cns_gi", "formulary_endocrine_pain_other"
INH, SUB, DDI, RDP = "cyp450_inhibition_table", "cyp450_substrate_table", "ddi_contraindication_matrix", "renal_dosing_policy"
PAC, PAD, CODES = "prior_auth_cardiac_anticoag", "prior_auth_diabetes_opioid_imaging", "icd10_cpt_code_reference"
HIPAA, DISHA, BREACH, PATH = "hipaa_privacy_sop", "disha_consent_sop", "breach_response_sop", "clinical_pathway_afib_anticoagulation"
FHIR1, FHIR2 = "fhir_medication_knowledge", "fhir_pa_plan_definitions"

# (type, question, gold_entities, gold_docs, keywords, hops)
Q = [
 ("single", "Within how many days must affected individuals be notified of a breach under the breach SOP?", ["sop:breach_notification"], [BREACH, HIPAA], ["60 days"], 1),
 ("single", "How many years are PHI access audit logs retained?", ["sop:audit_logging"], [HIPAA, BREACH], ["6 years"], 1),
 ("single", "What replacement token is used for names during PHI redaction?", ["sop:phi_redaction"], [HIPAA], ["[REDACTED_NAME]"], 1),
 ("single", "How many Safe Harbor identifiers must be removed before text reaches a language model?", ["sop:phi_redaction"], [HIPAA], ["18"], 1),
 ("single", "How quickly must a patient's DISHA consent revocation take effect?", ["sop:disha_consent"], [DISHA], ["24 hours"], 1),
 ("single", "How long must patient record access requests be fulfilled within under DISHA?", ["sop:patient_access"], [DISHA], ["72 hours"], 1),
 ("single", "How many years are clinical records retained and where?", ["sop:data_retention"], [DISHA], ["7 years", "in-country"], 1),
 ("single", "Which SOP limits payer disclosures for prior authorization to the minimum necessary?", ["sop:payer_disclosure"], [HIPAA], ["SOP-PRIV-05"], 1),
 ("single", "What is the RxNorm code for apixaban?", ["drug:apixaban"], [CODES, FHIR1, F], ["1364430"], 1),
 ("single", "What is the brand name of fluconazole?", ["drug:fluconazole"], [FA, CODES], ["Diflucan"], 1),
 ("single", "What ICD-10 code is atrial fibrillation?", ["condition:atrial_fibrillation"], [CODES], ["I48.91"], 1),
 ("single", "What CPT code covers continuous glucose monitoring?", ["procedure:cgm"], [CODES, PAD], ["95251"], 1),
 ("single", "Which CYP enzyme does clarithromycin inhibit?", ["drug:clarithromycin", "enzyme:cyp3a4"], [INH], ["CYP3A4"], 1),
 ("single", "What is the maximum daily dose of metformin?", ["drug:metformin"], [FE], ["2000 mg"], 1),
 ("single", "What is the maximum daily dose of digoxin?", ["drug:digoxin"], [F], ["0.25 mg"], 1),
 ("single", "What is the metformin renal dose limit when eGFR is 30-44?", ["drug:metformin", "condition:renal_impairment"], [RDP], ["1000 mg"], 1),
 ("single", "At what eGFR is metformin contraindicated?", ["drug:metformin"], [RDP], ["30"], 1),
 ("single", "What does prior authorization rule PA-OPIOID-05 require?", ["policy:pa_opioid_05"], [PAD], ["7 days"], 1),
 ("single", "What ICD-10 code must accompany an Eliquis prior authorization request?", ["drug:apixaban", "policy:pa_anticoag_01"], [PAC], ["I48.91"], 1),
 ("single", "What is the tier of apixaban on the formulary?", ["drug:apixaban"], [F], ["tier 3"], 1),
 ("2hop", "Which formulary drug that is metabolised by CYP2C9 is affected by fluconazole?", ["drug:fluconazole", "enzyme:cyp2c9", "drug:warfarin"], [INH, SUB], ["warfarin"], 2),
 ("2hop", "Can Zocor be given with Biaxin?", ["drug:simvastatin", "drug:clarithromycin", "enzyme:cyp3a4"], [DDI, INH, SUB], ["contraindicated"], 2),
 ("2hop", "Which enzyme links fluoxetine to metoprolol, and what should be done to the metoprolol dose?", ["drug:fluoxetine", "enzyme:cyp2d6", "drug:metoprolol"], [INH, SUB, DDI], ["CYP2D6", "halve"], 2),
 ("2hop", "Why must omeprazole not be combined with Plavix?", ["drug:omeprazole", "enzyme:cyp2c19", "drug:clopidogrel"], [DDI, INH, SUB], ["CYP2C19"], 2),
 ("2hop", "Which prior authorization rule applies to the drug used for atrial fibrillation that is a factor Xa inhibitor?", ["drug:apixaban", "policy:pa_anticoag_01"], [PAC, F], ["PA-ANTICOAG-01"], 2),
 ("2hop", "What renal dose should Eliquis be given at CrCl 15-29?", ["drug:apixaban", "condition:renal_impairment"], [RDP, F], ["2.5 mg"], 2),
 ("2hop", "Which policy governs the renal dose adjustment for Lanoxin?", ["drug:digoxin", "condition:renal_impairment", "policy:rdp_01"], [RDP], ["RDP-01"], 2),
 ("2hop", "Which regulation governs the SOP that limits what is sent to payers for prior authorization?", ["sop:payer_disclosure", "reg:hipaa"], [HIPAA], ["HIPAA"], 2),
 ("2hop", "Which CPT-linked prior authorization rule applies to echocardiography in atrial fibrillation?", ["procedure:echocardiography", "policy:pa_cardiac_02"], [PAC, PATH], ["PA-CARDIAC-02"], 2),
 ("2hop", "Which drug does tramadol's CYP2D6 activation depend on being free from inhibition by, according to the contraindication matrix?", ["drug:tramadol", "drug:fluoxetine", "enzyme:cyp2d6"], [DDI, INH], ["fluoxetine"], 2),
 ("3hop", "A patient on warfarin is prescribed fluconazole. Through which enzyme do they interact and what INR check is required?", ["drug:fluconazole", "enzyme:cyp2c9", "drug:warfarin", "lab:inr"], [INH, SUB, DDI, PATH], ["CYP2C9", "3 days"], 3),
 ("3hop", "Clarithromycin is prescribed to a patient on Eliquis with renal impairment. What enzyme and dose changes apply?", ["drug:clarithromycin", "enzyme:cyp3a4", "drug:apixaban", "condition:renal_impairment"], [INH, SUB, DDI, RDP], ["CYP3A4", "50 percent"], 3),
 ("3hop", "If a patient on apixaban is given clarithromycin, which prior authorization rule applies to apixaban and which SOP governs that rule's payer disclosure?", ["drug:clarithromycin", "enzyme:cyp3a4", "drug:apixaban", "policy:pa_anticoag_01", "sop:payer_disclosure"], [INH, SUB, PAC, HIPAA], ["PA-ANTICOAG-01", "SOP-PRIV-05"], 3),
 ("3hop", "Fluconazole inhibits an enzyme that metabolises warfarin; which condition does warfarin treat and which procedure for that condition needs prior authorization?", ["drug:fluconazole", "enzyme:cyp2c9", "drug:warfarin", "condition:atrial_fibrillation", "procedure:echocardiography"], [INH, SUB, PAC, PATH], ["echocardiogram", "PA-CARDIAC-02"], 3),
 ("3hop", "Omeprazole inhibits the enzyme that activates clopidogrel. What condition is clopidogrel for and which procedure for it needs prior authorization?", ["drug:omeprazole", "enzyme:cyp2c19", "drug:clopidogrel", "condition:coronary_artery_disease", "procedure:cardiac_catheterization"], [INH, SUB, PAC], ["cardiac catheterization", "PA-CARDIAC-03"], 3),
 ("3hop", "Fluoxetine inhibits the enzyme that activates tramadol; which prior authorization rule governs tramadol and what does it require?", ["drug:fluoxetine", "enzyme:cyp2d6", "drug:tramadol", "policy:pa_opioid_05"], [INH, SUB, PAD], ["PA-OPIOID-05", "7 days"], 3),
 ("3hop", "Fluoxetine slows metoprolol metabolism; what condition does metoprolol treat and which monitoring procedure for it requires prior authorization?", ["drug:fluoxetine", "enzyme:cyp2d6", "drug:metoprolol", "condition:hypertension", "procedure:ambulatory_bp_monitoring"], [INH, SUB, PAC], ["PA-HTN-07"], 3),
 ("3hop", "Metformin is contraindicated with which contrast agent at low eGFR, and which policy governs metformin's renal dose adjustment?", ["drug:metformin", "drug:iohexol", "condition:renal_impairment", "policy:rdp_01"], [DDI, RDP], ["iohexol", "RDP-01"], 3),
 ("3hop", "For the diabetes drug metformin, which monitoring device needs prior authorization and under which rule?", ["drug:metformin", "condition:type2_diabetes", "procedure:cgm", "policy:pa_diabetes_04"], [FE, PAD], ["PA-DIABETES-04", "continuous glucose"], 3),
 ("3hop", "Clarithromycin raises simvastatin exposure through which enzyme, and what renal starting dose applies to simvastatin when CrCl is below 30?", ["drug:clarithromycin", "enzyme:cyp3a4", "drug:simvastatin", "condition:renal_impairment"], [INH, SUB, RDP], ["CYP3A4", "5 mg"], 3),
 ("unanswerable", "What is the pediatric dosing of insulin glargine?", [], [], [], 0),
 ("unanswerable", "Which prior authorization rule covers knee arthroscopy CPT 29881?", [], [], [], 0),
 ("unanswerable", "What does the corpus say about rivaroxaban and CYP3A4?", [], [], [], 0),
 ("unanswerable", "What is the GDPR data retention period for clinical records?", [], [], [], 0),
 ("unanswerable", "What is the retail price of Eliquis?", [], [], [], 0),
 ("unanswerable", "Which hospital administrator approved PA-ANTICOAG-01?", [], [], [], 0),
 # q47-q51: broad / "global" questions that name no canonical entity (exercise the community-seeded retrieval path).
 # Gold is grounded in the synthetic corpus (docs/facts in scripts/gen_synthetic.py), chosen independently of retrieval output.
 ("global", "Which documents cover anticoagulant safety and what do they require?", ["drug:warfarin", "drug:apixaban", "policy:pa_anticoag_01"], [PATH, PAC, F], ["PA-ANTICOAG-01", "INR"], 2),
 ("global", "What privacy and breach-handling rules apply to protected health information?", ["reg:hipaa", "sop:breach_notification", "sop:phi_redaction"], [HIPAA, BREACH, DISHA], ["60 days", "HIPAA"], 2),
 ("global", "Which medicines need dose changes when kidney function is reduced?", ["condition:renal_impairment", "policy:rdp_01", "drug:metformin"], [RDP], ["dose", "CrCl"], 2),
 ("global", "What are the main enzyme-mediated drug interaction risks covered by the formulary?", ["enzyme:cyp3a4", "drug:clarithromycin", "drug:simvastatin"], [INH, SUB, DDI], ["CYP3A4", "contraindicated"], 2),
 ("global", "Which imaging and monitoring services need payer approval and under which rules?", ["procedure:echocardiography", "policy:pa_cardiac_02", "policy:pa_imaging_06"], [PAC, PAD], ["PA-CARDIAC-02", "PA-IMAGING-06"], 2),
]


def main():
    append = "--append" in sys.argv  # add only ids missing from dataset.json (keeps existing rows byte-identical)
    store = GraphVectorStore()
    chunks = store.all_chunks("hospital_alpha")
    items = []
    for i, (typ, q, ents, docs, kws, hops) in enumerate(Q, 1):
        gold_chunks = []
        for c in chunks:
            if c["doc_id"] in docs and any(k.lower() in c["text"].lower() for k in kws) and (not ents or set(ents) & set(c["entity_ids"])):
                gold_chunks.append(c["id"])
        items.append({"id": f"q{i:02d}", "type": typ, "question": q, "gold_entity_ids": ents, "gold_doc_ids": docs,
                      "gold_chunk_ids": gold_chunks, "gold_answer_keywords": kws, "expected_hops": hops,
                      "expect_insufficient_evidence": typ == "unanswerable", "tenant": "hospital_alpha"})
    path = Path(__file__).with_name("dataset.json")
    if append:
        old = json.loads(path.read_text())
        have = {x["id"] for x in old}
        items = old + [x for x in items if x["id"] not in have]
    path.write_text(json.dumps(items, indent=1))
    from collections import Counter
    print(len(items), Counter(x["type"] for x in items), "no gold chunk:", [x["id"] for x in items if x["type"] != "unanswerable" and not x["gold_chunk_ids"]])


if __name__ == "__main__":
    main()
