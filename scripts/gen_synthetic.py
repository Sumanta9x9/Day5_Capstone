"""Generate the SYNTHETIC clinical corpus into data/synthetic. No real patient data.

Single source of truth for facts, so docs, alias registry and eval stay consistent.
Run: python scripts/gen_synthetic.py
"""
import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "data" / "synthetic"

# id, generic, brand, rxnorm, class, tier, condition, PA rule, doses[(ind,start,usual,max)]
DRUGS = [
 ("warfarin","Warfarin","Coumadin","11289","vitamin K antagonist anticoagulant",2,"atrial_fibrillation",None,
  [("Atrial fibrillation","5 mg daily","2-10 mg daily (INR-guided)","15 mg daily")]),
 ("apixaban","Apixaban","Eliquis","1364430","direct factor Xa inhibitor anticoagulant",3,"atrial_fibrillation","PA-ANTICOAG-01",
  [("Atrial fibrillation","5 mg twice daily","5 mg twice daily","10 mg daily"),("Renal impairment CrCl 15-29","2.5 mg twice daily","2.5 mg twice daily","5 mg daily")]),
 ("digoxin","Digoxin","Lanoxin","3407","cardiac glycoside","2","heart_failure",None,
  [("Heart failure","0.125 mg daily","0.125-0.25 mg daily","0.25 mg daily")]),
 ("metoprolol","Metoprolol","Lopressor","6918","beta blocker",1,"hypertension",None,
  [("Hypertension","50 mg daily","100 mg daily","400 mg daily")]),
 ("lisinopril","Lisinopril","Zestril","29046","ACE inhibitor",1,"hypertension",None,
  [("Hypertension","10 mg daily","20 mg daily","80 mg daily")]),
 ("simvastatin","Simvastatin","Zocor","36567","HMG-CoA reductase inhibitor (statin)",1,"hyperlipidemia",None,
  [("Hyperlipidemia","20 mg nightly","20-40 mg nightly","40 mg nightly")]),
 ("atorvastatin","Atorvastatin","Lipitor","83367","HMG-CoA reductase inhibitor (statin)",1,"hyperlipidemia",None,
  [("Hyperlipidemia","10 mg daily","20-40 mg daily","80 mg daily")]),
 ("clopidogrel","Clopidogrel","Plavix","32968","P2Y12 platelet inhibitor",1,"coronary_artery_disease",None,
  [("Coronary artery disease","75 mg daily","75 mg daily","75 mg daily")]),
 ("fluconazole","Fluconazole","Diflucan","4450","triazole antifungal",2,"candidiasis",None,
  [("Candidiasis","200 mg loading","100-200 mg daily","400 mg daily")]),
 ("clarithromycin","Clarithromycin","Biaxin","21212","macrolide antibiotic",2,"community_acquired_pneumonia",None,
  [("Community-acquired pneumonia","250 mg twice daily","500 mg twice daily","1000 mg daily")]),
 ("omeprazole","Omeprazole","Prilosec","7646","proton pump inhibitor",1,"gerd",None,
  [("GERD","20 mg daily","20 mg daily","40 mg daily")]),
 ("fluoxetine","Fluoxetine","Prozac","4493","selective serotonin reuptake inhibitor",1,"major_depressive_disorder",None,
  [("Major depressive disorder","20 mg morning","20-40 mg morning","80 mg daily")]),
 ("tramadol","Tramadol","Ultram","10689","opioid analgesic",3,"chronic_pain","PA-OPIOID-05",
  [("Chronic pain","25 mg every morning","50 mg every 6 hours","300 mg daily")]),
 ("gabapentin","Gabapentin","Neurontin","25480","gabapentinoid anticonvulsant",2,"neuropathic_pain",None,
  [("Neuropathic pain","300 mg nightly","900-1800 mg daily in 3 doses","3600 mg daily")]),
 ("metformin","Metformin","Glucophage","6809","biguanide antidiabetic",1,"type2_diabetes",None,
  [("Type 2 diabetes","500 mg twice daily","1000 mg twice daily","2000 mg daily"),("eGFR 30-44","500 mg daily","500 mg twice daily","1000 mg daily")]),
 ("iohexol","Iohexol","Omnipaque","5457","iodinated contrast medium",2,None,None,
  [("CT contrast","per imaging protocol","per imaging protocol","per imaging protocol")]),
 ("enoxaparin","Enoxaparin","Lovenox","67108","low molecular weight heparin",2,"dvt",None,
  [("Deep vein thrombosis","1 mg/kg twice daily","1 mg/kg twice daily","1.5 mg/kg daily"),("CrCl below 30","1 mg/kg once daily","1 mg/kg once daily","1 mg/kg daily")]),
]
D = {d[0]: d for d in DRUGS}
COND = {  # id: (name, icd10, synonyms)
 "atrial_fibrillation":("Atrial fibrillation","I48.91",["AF","AFib"]),
 "hyperlipidemia":("Hyperlipidemia","E78.5",[]),
 "gerd":("Gastroesophageal reflux disease","K21.9",["GERD"]),
 "coronary_artery_disease":("Coronary artery disease","I25.10",["CAD"]),
 "major_depressive_disorder":("Major depressive disorder","F32.9",["MDD"]),
 "hypertension":("Hypertension","I10",["high blood pressure"]),
 "type2_diabetes":("Type 2 diabetes mellitus","E11.9",["T2DM","type 2 diabetes"]),
 "candidiasis":("Candidiasis","B37.9",[]),
 "community_acquired_pneumonia":("Community-acquired pneumonia","J18.9",["CAP"]),
 "heart_failure":("Heart failure","I50.9",[]),
 "neuropathic_pain":("Neuropathic pain","G62.9",["polyneuropathy"]),
 "chronic_pain":("Chronic pain","G89.29",[]),
 "dvt":("Deep vein thrombosis","I82.409",["DVT"]),
 "low_back_pain":("Low back pain","M54.50",[]),
 "renal_impairment":("Renal impairment","N18.30",["CKD","chronic kidney disease","renal insufficiency","eGFR","CrCl","kidney impairment"]),
}
PROC = {
 "echocardiography":("Transthoracic echocardiogram","93306",["echocardiogram","echo"]),
 "cardiac_catheterization":("Cardiac catheterization","93458",["cardiac cath","coronary angiography"]),
 "ambulatory_bp_monitoring":("Ambulatory blood pressure monitoring","93784",["ABPM"]),
 "cgm":("Continuous glucose monitoring","95251",["CGM"]),
 "mri_lumbar_spine":("MRI lumbar spine","72148",["lumbar MRI"]),
}
ENZ = {"cyp2c9":"CYP2C9","cyp2c19":"CYP2C19","cyp2d6":"CYP2D6","cyp3a4":"CYP3A4"}
INHIB = [("fluconazole","cyp2c9","moderate"),("fluconazole","cyp3a4","moderate"),("fluconazole","cyp2c19","strong"),
         ("clarithromycin","cyp3a4","strong"),("omeprazole","cyp2c19","moderate"),("fluoxetine","cyp2d6","strong")]
SUBSTR = [("warfarin","cyp2c9","primary"),("warfarin","cyp3a4","secondary"),("simvastatin","cyp3a4","primary"),
          ("atorvastatin","cyp3a4","primary"),("apixaban","cyp3a4","primary"),("clopidogrel","cyp2c19","primary (prodrug activation)"),
          ("metoprolol","cyp2d6","primary"),("tramadol","cyp2d6","primary (prodrug activation)"),("tramadol","cyp3a4","secondary")]
# a, b, severity, mechanism, management
DDI = [
 ("clarithromycin","simvastatin","Contraindicated","CYP3A4 inhibition raises simvastatin exposure (rhabdomyolysis)","Do not co-prescribe; suspend simvastatin during clarithromycin course"),
 ("omeprazole","clopidogrel","Contraindicated","CYP2C19 inhibition blocks clopidogrel activation","Switch to a non-CYP2C19 acid suppressant"),
 ("fluoxetine","tramadol","Contraindicated","CYP2D6 inhibition reduces tramadol activation; serotonin syndrome risk","Choose a non-opioid alternative"),
 ("metformin","iohexol","Contraindicated","Contrast nephropathy with eGFR below 30 risks lactic acidosis","Hold metformin 48 hours around contrast when eGFR is below 30"),
 ("fluconazole","warfarin","Major","CYP2C9 inhibition raises warfarin exposure","Reduce warfarin dose 30-50 percent and check INR within 3 days"),
 ("clarithromycin","apixaban","Major","CYP3A4 inhibition raises apixaban exposure","Reduce apixaban dose by 50 percent for the antibiotic course"),
 ("fluoxetine","metoprolol","Major","CYP2D6 inhibition raises metoprolol exposure (bradycardia)","Halve metoprolol dose and monitor heart rate"),
 ("fluconazole","simvastatin","Major","CYP3A4 inhibition raises simvastatin exposure","Cap simvastatin at 20 mg nightly"),
 ("clarithromycin","atorvastatin","Major","CYP3A4 inhibition raises atorvastatin exposure","Cap atorvastatin at 20 mg daily"),
]
RENAL = [
 ("metformin","eGFR 30-44","Maximum 1000 mg daily","eGFR below 30: contraindicated"),
 ("apixaban","CrCl 15-29","2.5 mg twice daily","CrCl below 15: avoid"),
 ("digoxin","CrCl below 50","0.125 mg daily","CrCl below 30: 0.0625 mg daily"),
 ("gabapentin","CrCl 30-59","200-700 mg twice daily","CrCl 15-29: 200-700 mg once daily"),
 ("enoxaparin","CrCl below 30","1 mg/kg once daily","Monitor anti-Xa"),
 ("simvastatin","CrCl below 30","Start 5 mg, maximum 10 mg nightly","Review every 3 months"),
 ("lisinopril","CrCl 10-30","Start 5 mg daily","Monitor potassium"),
 ("tramadol","CrCl below 30","Every 12 hours, maximum 200 mg daily","Avoid extended release"),
 ("fluconazole","CrCl 50 or below","Reduce dose by 50 percent after loading dose","Single doses unchanged"),
]
PA = [  # id, name, applies [entity ids], icd cond, cpt procs, criteria
 ("PA-ANTICOAG-01","Anticoagulant prior authorization",["apixaban"],["atrial_fibrillation"],[],"Documented non-valvular AF; CrCl at least 15 mL/min; CHA2DS2-VASc score 2 or more; warfarin trial or INR instability documented"),
 ("PA-CARDIAC-02","Echocardiography prior authorization",["echocardiography"],["atrial_fibrillation","heart_failure"],["echocardiography"],"New AF or heart failure diagnosis; no echo in past 12 months"),
 ("PA-CARDIAC-03","Cardiac catheterization prior authorization",["cardiac_catheterization"],["coronary_artery_disease"],["cardiac_catheterization"],"Positive stress test or unstable angina; cardiology consult note"),
 ("PA-DIABETES-04","Continuous glucose monitoring prior authorization",["cgm"],["type2_diabetes"],["cgm"],"Insulin therapy with three or more daily injections; documented hypoglycemia"),
 ("PA-OPIOID-05","Opioid duration prior authorization",["tramadol"],["chronic_pain"],[],"Therapy beyond 7 days; pain agreement signed; PDMP check logged"),
 ("PA-IMAGING-06","Advanced imaging prior authorization",["mri_lumbar_spine"],["low_back_pain"],["mri_lumbar_spine"],"Six weeks of conservative therapy failed; red-flag symptoms absent or documented"),
 ("PA-HTN-07","Ambulatory blood pressure monitoring prior authorization",["ambulatory_bp_monitoring"],["hypertension"],["ambulatory_bp_monitoring"],"Suspected white-coat hypertension; two clinic readings above 140/90"),
]
SOPS = [  # id, slug, name, desc
 ("SOP-PRIV-01","min_necessary","Minimum Necessary Standard","limits PHI use and disclosure to the minimum needed for the task"),
 ("SOP-PRIV-02","phi_redaction","PHI Redaction Procedure","requires removal of the 18 Safe Harbor identifiers before text reaches any language model"),
 ("SOP-PRIV-03","audit_logging","Access Audit Logging","requires logging every PHI access and retaining audit logs for 6 years"),
 ("SOP-PRIV-04","breach_notification","Breach Notification Procedure","requires notifying affected individuals within 60 days of discovering a breach"),
 ("SOP-PRIV-05","payer_disclosure","Payer Disclosure for Prior Authorization","limits prior authorization submissions to the minimum necessary clinical data"),
 ("SOP-PRIV-06","disha_consent","DISHA Consent Management","requires an explicit digital consent artifact before health data is shared"),
 ("SOP-PRIV-07","data_retention","Data Retention and Localisation","requires clinical records retained 7 years on in-country storage"),
 ("SOP-PRIV-08","patient_access","Patient Access Request Procedure","requires fulfilling patient record access requests within 72 hours"),
]
REGS = [("hipaa","HIPAA",["Health Insurance Portability and Accountability Act","45 CFR 164"]),
        ("disha","DISHA",["Digital Information Security in Healthcare Act"])]
POLICIES_EXTRA = [("RDP-01","rdp_01","Renal Dosing Policy","sets drug dose adjustments by eGFR and CrCl band")]

def pid(rule): return "policy:" + rule.lower().replace("-", "_")
def sid(rule): return rule

def registry():
    R = []
    for d in DRUGS:
        did, g, b, rx, cls, tier, cond, pa, _ = d
        codes = [f"rxnorm:{rx}"] + ([f"icd10:{COND[cond][1]}"] if False else [])
        R.append({"id": f"drug:{did}", "type": "Drug", "name": g, "synonyms": [b], "codes": codes,
                  "description": f"{g} (brand {b}, RxNorm {rx}) is a {cls} on formulary tier {tier}."})
    for k, (n, icd, syn) in COND.items():
        R.append({"id": f"condition:{k}", "type": "Condition", "name": n, "synonyms": syn, "codes": [f"icd10:{icd}"],
                  "description": f"{n} (ICD-10 {icd})."})
    for k, (n, cpt, syn) in PROC.items():
        R.append({"id": f"procedure:{k}", "type": "Procedure", "name": n, "synonyms": syn, "codes": [f"cpt:{cpt}"],
                  "description": f"{n} (CPT {cpt}), a procedure subject to payer rules."})
    for k, n in ENZ.items():
        R.append({"id": f"enzyme:{k}", "type": "Enzyme", "name": n, "synonyms": [],"codes": [],
                  "description": f"{n} is a cytochrome P450 drug-metabolising enzyme."})
    for rid, n, applies, icd, cpt, crit in PA:
        R.append({"id": pid(rid), "type": "Policy", "name": rid, "synonyms": [n], "codes": [],
                  "description": f"{rid} ({n}). Criteria: {crit}."})
    R.append({"id": "policy:rdp_01", "type": "Policy", "name": "RDP-01", "synonyms": ["Renal Dosing Policy", "renal dosing adjustment policy"], "codes": [],
              "description": "RDP-01 Renal Dosing Policy sets drug dose adjustments by eGFR and CrCl band."})
    R.append({"id": "policy:pa_beta_01", "type": "Policy", "name": "PA-BETA-01", "synonyms": ["Beta antifungal prior authorization"], "codes": [],
              "description": "PA-BETA-01 is a hospital_beta local prior authorization rule for systemic antifungals."})
    for rid, slug, n, desc in SOPS:
        R.append({"id": f"sop:{slug}", "type": "SOP", "name": rid, "synonyms": [n], "codes": [], "description": f"{rid} {n} {desc}."})
    for k, n, syn in REGS:
        R.append({"id": f"reg:{k}", "type": "Regulation", "name": n, "synonyms": syn, "codes": [],
                  "description": f"{n} is the privacy regulation governing protected health data."})
    R.append({"id": "lab:inr", "type": "Lab", "name": "INR", "synonyms": ["international normalized ratio"], "codes": [],
              "description": "INR (international normalized ratio) is the lab used to monitor warfarin."})
    return R

def dn(i): return D[i][1]
def drug_label(i): return f"{D[i][1]} ({D[i][2]})"
def table(head, rows):
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(map(str, r)) + " |" for r in rows])

def drug_section(did):
    _, g, b, rx, cls, tier, cond, pa, doses = D[did]
    s = [f"## {g} ({b})", ""]
    p = f"{g} (brand {b}; RxNorm {rx}) is a {cls} on formulary tier {tier}."
    if cond: p += f" {g} treats {COND[cond][0].lower()} (ICD-10 {COND[cond][1]})."
    enz = [ENZ[e] for d, e, r in SUBSTR if d == did]
    if enz: p += f" {g} is metabolised by {' and '.join(enz)}."
    inh = [ENZ[e] for d, e, r in INHIB if d == did]
    if inh: p += f" {g} inhibits {' and '.join(inh)}."
    if pa: p += f" {g} requires prior authorization under {pa}."
    if any(r[0] == did for r in RENAL): p += f" {g} requires dose adjustment in renal impairment."
    if did == "warfarin": p += " Warfarin is monitored with INR."
    s += [p, "", table(["Indication", "Starting dose", "Usual dose", "Maximum dose"], doses), ""]
    ci = [x for x in DDI if did in x[:2] and x[2] == "Contraindicated"]
    mj = [x for x in DDI if did in x[:2] and x[2] == "Major"]
    w = []
    for a, bb, *_ in ci: w.append(f"{g} is contraindicated with {dn(bb if a == did else a)}.")
    for a, bb, *_ in mj: w.append(f"{g} has a major interaction with {dn(bb if a == did else a)}.")
    if not w: w.append("No absolute drug contraindications; review the DDI matrix before adding CYP inhibitors.")
    s.append("> **Warning - Contraindication:** " + " ".join(w))
    return "\n".join(s)

def formulary(title, intro, ids):
    return f"# {title}\n\n{intro}\n\n" + "\n\n".join(drug_section(i) for i in ids) + "\n"

DOCS = {}
DOCS["formulary_cardiovascular.md"] = formulary("Cardiovascular Formulary (Synthetic)",
  "Synthetic formulary for cardiovascular agents. Dosage tables are always read together with the warning beneath them.",
  ["warfarin","apixaban","digoxin","metoprolol","lisinopril","simvastatin","atorvastatin","clopidogrel"])
DOCS["formulary_anti_infective_cns_gi.md"] = formulary("Anti-infective, CNS and GI Formulary (Synthetic)",
  "Synthetic formulary for anti-infective, CNS and gastrointestinal agents.",
  ["fluconazole","clarithromycin","omeprazole","fluoxetine","tramadol"])
DOCS["formulary_endocrine_pain_other.md"] = formulary("Endocrine, Neuropathic Pain and Anticoagulant Formulary (Synthetic)",
  "Synthetic formulary for metformin, gabapentin, enoxaparin and contrast media.",
  ["metformin","gabapentin","enoxaparin","iohexol"])

DOCS["cyp450_inhibition_table.md"] = "# CYP450 Inhibition Reference (Synthetic)\n\n## Inhibitor table\n\nDrugs on the formulary that inhibit cytochrome P450 enzymes.\n\n" + \
 table(["Inhibitor", "Enzyme", "Strength"], [(drug_label(d), ENZ[e], s) for d, e, s in INHIB]) + \
 "\n\n> **Warning:** Co-prescribing an inhibitor with a substrate of the same enzyme raises substrate exposure. Check the DDI matrix.\n\n" \
 "## Clinical notes\n\nClarithromycin inhibits CYP3A4 and is the strongest CYP3A4 inhibitor on formulary. Fluconazole inhibits CYP2C9, CYP2C19 and CYP3A4. Fluoxetine inhibits CYP2D6. Omeprazole inhibits CYP2C19.\n"
DOCS["cyp450_substrate_table.md"] = "# CYP450 Substrate Reference (Synthetic)\n\n## Substrate table\n\nDrugs on the formulary and the enzymes that metabolise them.\n\n" + \
 table(["Drug", "Enzyme", "Role"], [(drug_label(d), ENZ[e], r) for d, e, r in SUBSTR]) + \
 "\n\n> **Warning:** Substrates of an inhibited enzyme need dose review. Digoxin, metformin and enoxaparin are cleared renally rather than by CYP enzymes.\n"
DOCS["ddi_contraindication_matrix.md"] = "# Drug-Drug Contraindication Matrix (Synthetic)\n\n## Contraindicated and major pairs\n\n" + \
 table(["Drug A", "Drug B", "Severity", "Mechanism", "Management"], [(drug_label(a), drug_label(b), s, m, g) for a, b, s, m, g in DDI]) + \
 "\n\n> **Warning:** Severity Contraindicated means the pair must not be co-prescribed. Severity Major means dose change and monitoring are mandatory.\n"
DOCS["renal_dosing_policy.md"] = "# Renal Dosing Adjustment Policy RDP-01 (Synthetic)\n\n## Scope\n\n" \
 "Dose adjustments for renal impairment are governed by Renal Dosing Policy RDP-01. Pharmacists apply RDP-01 using the most recent eGFR or CrCl.\n\n" \
 "## Dose adjustment table\n\n" + table(["Drug", "Threshold", "Adjustment", "Note"], [(drug_label(d), t, a, n) for d, t, a, n in RENAL]) + \
 "\n\n> **Warning:** Metformin is contraindicated below eGFR 30. Apixaban requires dose adjustment at CrCl 15-29 and should be avoided below 15.\n\n" \
 "## Escalation\n\nIf renal function changes during therapy, repeat the check within 7 days and document the adjustment.\n"
rows = lambda ids: [(r[0], ", ".join(drug_label(a) if a in D else PROC[a][0] for a in r[2]), ", ".join(f"{COND[c][1]}" for c in r[3]) or "-", ", ".join(PROC[c][1] for c in r[4]) or "-", r[5]) for r in PA if r[0] in ids]
PAH = ["Rule ID", "Applies to", "ICD-10", "CPT", "Criteria"]
DOCS["prior_auth_cardiac_anticoag.md"] = "# Prior Authorization Rules: Cardiac and Anticoagulant (Synthetic)\n\n## Rule table\n\n" + \
 table(PAH, rows(["PA-ANTICOAG-01", "PA-CARDIAC-02", "PA-CARDIAC-03", "PA-HTN-07"])) + \
 "\n\n> **Warning:** Eliquis claims without an ICD-10 code of I48.91 on the request are denied. Payer submissions are governed by SOP-PRIV-05.\n\n" \
 "## Submission\n\nSubmit prior authorization within 2 business days. Urgent cardiac catheterization requests receive a decision within 24 hours.\n"
DOCS["prior_auth_diabetes_opioid_imaging.md"] = "# Prior Authorization Rules: Diabetes, Opioid and Imaging (Synthetic)\n\n## Rule table\n\n" + \
 table(PAH, rows(["PA-DIABETES-04", "PA-OPIOID-05", "PA-IMAGING-06"])) + \
 "\n\n> **Warning:** Continuous glucose monitoring for patients on metformin alone is denied. Submissions under PA-DIABETES-04, PA-OPIOID-05 and PA-IMAGING-06 are governed by SOP-PRIV-05.\n"
icd = [(COND[k][1], "ICD-10-CM", COND[k][0]) for k in COND]
cpt = [(v[1], "CPT", v[0]) for v in PROC.values()]
DOCS["icd10_cpt_code_reference.md"] = "# ICD-10 and CPT Code Reference (Synthetic)\n\n## ICD-10-CM codes\n\n" + table(["Code", "System", "Description"], icd) + \
 "\n\n## CPT codes\n\n" + table(["Code", "System", "Description"], cpt) + "\n\n## RxNorm codes\n\n" + \
 table(["Code", "System", "Description"], [(d[3], "RxNorm", f"{d[1]} ({d[2]})") for d in DRUGS]) + "\n"
DOCS["hipaa_privacy_sop.md"] = """# HIPAA Privacy Standard Operating Procedures (Synthetic)

## Purpose

These procedures implement HIPAA for the clinical knowledge platform. SOP-PRIV-01 through SOP-PRIV-05 are governed by HIPAA.

## Minimum necessary (SOP-PRIV-01)

SOP-PRIV-01 is governed by HIPAA. Staff and systems may use only the minimum PHI needed for the task.

## PHI redaction before model use (SOP-PRIV-02)

SOP-PRIV-02 is governed by HIPAA. Remove the 18 Safe Harbor identifiers before text reaches any language model.

| Identifier class | Replacement token |
|---|---|
| Names | [REDACTED_NAME] |
| Dates except year | [REDACTED_DATE] |
| Medical record numbers | [REDACTED_MRN] |
| Phone numbers | [REDACTED_PHONE] |

> **Warning:** Redaction failures must be reported to the privacy officer the same day.

## Access audit logging (SOP-PRIV-03)

SOP-PRIV-03 is governed by HIPAA. Every PHI access is logged and audit logs are retained for 6 years.

## Payer disclosure for prior authorization (SOP-PRIV-05)

Prior authorization submissions under PA-ANTICOAG-01, PA-CARDIAC-02, PA-CARDIAC-03, PA-DIABETES-04, PA-OPIOID-05, PA-IMAGING-06 and PA-HTN-07 are governed by SOP-PRIV-05. SOP-PRIV-05 is governed by HIPAA. Send only the minimum necessary clinical data to the payer.
"""
DOCS["disha_consent_sop.md"] = """# DISHA Consent and Data Handling SOPs (Synthetic)

## Consent management (SOP-PRIV-06)

SOP-PRIV-06 is governed by DISHA. An explicit digital consent artifact is required before health data is shared. Patients may revoke consent at any time and revocation takes effect within 24 hours.

## Retention and localisation (SOP-PRIV-07)

SOP-PRIV-07 is governed by DISHA. Clinical records are retained for 7 years on in-country storage.

## Patient access (SOP-PRIV-08)

SOP-PRIV-08 is governed by DISHA. Patient record access requests are fulfilled within 72 hours.

| Request type | Deadline |
|---|---|
| Record access | 72 hours |
| Consent revocation | 24 hours |
| Correction request | 15 days |
"""
DOCS["breach_response_sop.md"] = """# Breach Response SOP (Synthetic)

## Notification timeline (SOP-PRIV-04)

SOP-PRIV-04 is governed by HIPAA. Affected individuals must be notified within 60 days of discovering a breach. Breaches affecting 500 or more individuals are reported to the regulator at the same time.

| Step | Owner | Deadline |
|---|---|---|
| Contain incident | Security lead | 1 hour |
| Privacy officer assessment | Privacy officer | 72 hours |
| Individual notification | Compliance | 60 days |

> **Warning:** Do not delay notification to complete the investigation.

## Audit trail

The audit trail supporting a breach review comes from SOP-PRIV-03 logs retained for 6 years.
"""
DOCS["clinical_pathway_afib_anticoagulation.md"] = """# Clinical Pathway: Atrial Fibrillation Anticoagulation (Synthetic)

## Choosing an anticoagulant

Atrial fibrillation (ICD-10 I48.91) is treated with warfarin or apixaban. Warfarin is monitored with INR. Apixaban requires prior authorization under PA-ANTICOAG-01.

## Antibiotic and antifungal cautions

Clarithromycin inhibits CYP3A4, which metabolises apixaban, so apixaban dose must be reduced during clarithromycin therapy. Fluconazole inhibits CYP2C9, which metabolises warfarin, so INR must be checked within 3 days.

## Imaging

A transthoracic echocardiogram (CPT 93306) for new atrial fibrillation requires prior authorization under PA-CARDIAC-02.

> **Warning:** In renal impairment apixaban requires dose adjustment under RDP-01.
"""
DOCS["beta_local_formulary_addendum.md"] = """# Hospital Beta Local Formulary Addendum (Synthetic)

## Fluconazole local rule

At hospital_beta, fluconazole (Diflucan) requires prior authorization under PA-BETA-01. Fluconazole inhibits CYP2C19.

| Indication | Dose | Approval window |
|---|---|---|
| Candidiasis | 100-200 mg daily | 14 days |

> **Warning:** Fluconazole is contraindicated with simvastatin at hospital_beta regardless of dose.
"""

def fhir():
    mk = []
    for did in ["apixaban", "fluconazole", "warfarin", "metformin"]:
        d = D[did]
        e = {"resourceType": "MedicationKnowledge", "id": f"mk-{did}",
             "code": {"coding": [{"system": "http://www.nlm.nih.gov/research/umls/rxnorm", "code": d[3], "display": d[1]}]},
             "synonym": [d[2]], "medicineClassification": [{"classification": [{"text": d[4]}]}]}
        if d[6]: e["indicationGuideline"] = [{"indication": [{"text": f"{COND[d[6]][0]} ICD-10 {COND[d[6]][1]}"}]}]
        e["monographNote"] = " ".join(x for x in [
            *(f"{d[1]} inhibits {ENZ[en]}." for dd, en, _ in INHIB if dd == did),
            *(f"{d[1]} is metabolised by {ENZ[en]}." for dd, en, _ in SUBSTR if dd == did),
            *(f"{d[1]} is contraindicated with {dn(b if a == did else a)}." for a, b, s, *_ in DDI if did in (a, b) and s == "Contraindicated")])
        mk.append({"resource": e})
    pd = [{"resource": {"resourceType": "PlanDefinition", "id": r[0].lower(), "title": r[0], "description": r[1],
           "action": [{"description": f"{', '.join(drug_label(a) if a in D else PROC[a][0] for a in r[2])} requires prior authorization under {r[0]}. Criteria: {r[5]}."}]}} for r in PA[:4]]
    return {"resourceType": "Bundle", "type": "collection", "entry": mk}, {"resourceType": "Bundle", "type": "collection", "entry": pd}

if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for n, t in DOCS.items(): (OUT / n).write_text(t)
    a, b = fhir()
    (OUT / "fhir_medication_knowledge.json").write_text(json.dumps(a, indent=2))
    (OUT / "fhir_pa_plan_definitions.json").write_text(json.dumps(b, indent=2))
    (OUT / "terminology_registry.json").write_text(json.dumps(registry(), indent=2))
    print(len(DOCS) + 2, "docs + registry written to", OUT)
