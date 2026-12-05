import type { GEdge, GNode, GraphData, Tenant } from '../types';

// Curated core (synthetic, no PHI). Ids follow TYPE:slug.
const core: GNode[] = [
  { id: 'DRUG:warfarin', name: 'Warfarin', type: 'Drug' },
  { id: 'DRUG:ciprofloxacin', name: 'Ciprofloxacin', type: 'Drug' },
  { id: 'DRUG:metformin', name: 'Metformin', type: 'Drug' },
  { id: 'DRUG:adalimumab', name: 'Adalimumab (Humira)', type: 'Drug' },
  { id: 'DRUG:lisinopril', name: 'Lisinopril', type: 'Drug' },
  { id: 'DRUG:amiodarone', name: 'Amiodarone', type: 'Drug' },
  { id: 'DRUG:apixaban', name: 'Apixaban', type: 'Drug' },
  { id: 'DRUG:fluconazole', name: 'Fluconazole', type: 'Drug' },
  { id: 'DRUG:ibuprofen', name: 'Ibuprofen', type: 'Drug' },
  { id: 'DRUG:methotrexate', name: 'Methotrexate', type: 'Drug' },
  { id: 'COND:rheumatoid_arthritis', name: 'Rheumatoid arthritis (M06.9)', type: 'Condition' },
  { id: 'COND:ckd3', name: 'Chronic kidney disease, stage 3 (N18.30)', type: 'Condition' },
  { id: 'COND:afib', name: 'Atrial fibrillation (I48.91)', type: 'Condition' },
  { id: 'COND:t2dm', name: 'Type 2 diabetes mellitus (E11.9)', type: 'Condition' },
  { id: 'COND:uti', name: 'Urinary tract infection (N39.0)', type: 'Condition' },
  { id: 'COND:hypertension', name: 'Essential hypertension (I10)', type: 'Condition' },
  { id: 'LAB:inr', name: 'INR', type: 'Lab' },
  { id: 'LAB:egfr', name: 'eGFR', type: 'Lab' },
  { id: 'LAB:tb_screen', name: 'Tuberculosis screening (IGRA)', type: 'Lab' },
  { id: 'LAB:hba1c', name: 'HbA1c', type: 'Lab' },
  { id: 'PROC:infusion', name: 'Biologic infusion therapy', type: 'Procedure' },
  { id: 'PROC:echo', name: 'Echocardiogram', type: 'Procedure' },
  { id: 'POL:aetna_pa_biologics', name: 'Payer policy PA-BIO-017', type: 'Policy' },
  { id: 'POL:step_therapy', name: 'Step therapy requirement', type: 'Policy' },
  { id: 'GUIDE:acr_ra_2021', name: 'ACR RA guideline 2021', type: 'Guideline' },
  { id: 'GUIDE:kdigo_ckd', name: 'KDIGO CKD guideline', type: 'Guideline' },
  { id: 'GUIDE:chest_antithrombotic', name: 'Antithrombotic therapy guideline', type: 'Guideline' },
  { id: 'CLASS:fluoroquinolone', name: 'Fluoroquinolone antibiotics', type: 'DrugClass' },
  { id: 'CLASS:tnf', name: 'TNF inhibitors', type: 'DrugClass' },
  { id: 'CLASS:anticoagulant', name: 'Anticoagulants', type: 'DrugClass' },
  { id: 'CLASS:nsaid', name: 'NSAIDs', type: 'DrugClass' },
  { id: 'SYM:bleeding', name: 'Elevated bleeding risk', type: 'Finding' },
  { id: 'SYM:lactic', name: 'Lactic acidosis risk', type: 'Finding' },
  { id: 'SYM:hyperkalemia', name: 'Hyperkalemia', type: 'Finding' },
];
const coreEdges: [string, string, string][] = [
  ['DRUG:ciprofloxacin', 'interacts_with', 'DRUG:warfarin'],
  ['DRUG:ciprofloxacin', 'is_a', 'CLASS:fluoroquinolone'],
  ['DRUG:ciprofloxacin', 'treats', 'COND:uti'],
  ['DRUG:warfarin', 'is_a', 'CLASS:anticoagulant'],
  ['DRUG:apixaban', 'is_a', 'CLASS:anticoagulant'],
  ['DRUG:warfarin', 'indicated_for', 'COND:afib'],
  ['DRUG:warfarin', 'monitored_by', 'LAB:inr'],
  ['DRUG:warfarin', 'increases_risk_of', 'SYM:bleeding'],
  ['DRUG:ciprofloxacin', 'potentiates', 'SYM:bleeding'],
  ['DRUG:amiodarone', 'interacts_with', 'DRUG:warfarin'],
  ['DRUG:fluconazole', 'interacts_with', 'DRUG:warfarin'],
  ['DRUG:ibuprofen', 'is_a', 'CLASS:nsaid'],
  ['CLASS:nsaid', 'interacts_with', 'CLASS:anticoagulant'],
  ['DRUG:ibuprofen', 'contraindicated_in', 'COND:ckd3'],
  ['DRUG:metformin', 'treats', 'COND:t2dm'],
  ['DRUG:metformin', 'dose_adjusted_for', 'COND:ckd3'],
  ['DRUG:metformin', 'increases_risk_of', 'SYM:lactic'],
  ['COND:ckd3', 'measured_by', 'LAB:egfr'],
  ['COND:t2dm', 'monitored_by', 'LAB:hba1c'],
  ['GUIDE:kdigo_ckd', 'recommends_for', 'COND:ckd3'],
  ['GUIDE:kdigo_ckd', 'cites', 'DRUG:metformin'],
  ['DRUG:lisinopril', 'treats', 'COND:hypertension'],
  ['DRUG:lisinopril', 'increases_risk_of', 'SYM:hyperkalemia'],
  ['COND:ckd3', 'amplifies', 'SYM:hyperkalemia'],
  ['DRUG:adalimumab', 'is_a', 'CLASS:tnf'],
  ['DRUG:adalimumab', 'treats', 'COND:rheumatoid_arthritis'],
  ['DRUG:methotrexate', 'treats', 'COND:rheumatoid_arthritis'],
  ['DRUG:adalimumab', 'requires_test', 'LAB:tb_screen'],
  ['DRUG:adalimumab', 'administered_via', 'PROC:infusion'],
  ['POL:aetna_pa_biologics', 'governs', 'DRUG:adalimumab'],
  ['POL:aetna_pa_biologics', 'requires', 'POL:step_therapy'],
  ['POL:step_therapy', 'requires_trial_of', 'DRUG:methotrexate'],
  ['POL:aetna_pa_biologics', 'requires_test', 'LAB:tb_screen'],
  ['GUIDE:acr_ra_2021', 'recommends_for', 'COND:rheumatoid_arthritis'],
  ['GUIDE:chest_antithrombotic', 'recommends_for', 'COND:afib'],
  ['COND:afib', 'assessed_by', 'PROC:echo'],
];

function rng(seed: number) {
  let s = seed >>> 0;
  return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296);
}
const fillerNames: Record<string, string[]> = {
  Drug: ['Atorvastatin', 'Amlodipine', 'Omeprazole', 'Levothyroxine', 'Sertraline', 'Gabapentin', 'Losartan', 'Clopidogrel', 'Furosemide', 'Spironolactone', 'Prednisone', 'Azithromycin', 'Doxycycline', 'Insulin glargine', 'Empagliflozin', 'Sitagliptin', 'Rivaroxaban', 'Digoxin', 'Carvedilol', 'Tramadol'],
  Condition: ['Heart failure', 'COPD', 'Asthma', 'Hypothyroidism', 'Major depressive disorder', 'Osteoarthritis', 'Hyperlipidemia', 'Anemia', 'Pneumonia', 'Gout', 'Psoriasis', 'Crohn disease'],
  Lab: ['Serum potassium', 'Creatinine', 'LDL cholesterol', 'TSH', 'Hemoglobin', 'ALT', 'Troponin'],
  Procedure: ['Chest X-ray', 'Colonoscopy', 'Dialysis', 'Spirometry', 'Stress test'],
  Policy: ['Prior auth: imaging', 'Prior auth: specialty drugs', 'Formulary tier 3 rule', 'Quantity limit rule', 'Site-of-care policy'],
  Guideline: ['ADA Standards of Care', 'ACC/AHA HF guideline', 'GOLD COPD report', 'JNC hypertension guideline', 'IDSA UTI guideline'],
  DrugClass: ['Statins', 'ACE inhibitors', 'Beta blockers', 'SGLT2 inhibitors', 'Corticosteroids', 'Macrolides'],
  Finding: ['QT prolongation', 'Hypoglycemia', 'Fluid retention', 'Rhabdomyolysis', 'Serotonin syndrome'],
};
const rels = ['interacts_with', 'treats', 'monitored_by', 'is_a', 'increases_risk_of', 'governs', 'recommends_for', 'cites'];

export function buildGraph(tenant: Tenant, limit = 320): GraphData {
  const seed = tenant === 'hospital_alpha' ? 7 : tenant === 'hospital_beta' ? 19 : 41;
  const r = rng(seed);
  const nodes: GNode[] = core.map((n) => ({ ...n }));
  const edges: GEdge[] = [];
  const add = (h: string, rel: string, t: string, w = 0.5 + r() * 0.5) => {
    if (h !== t) edges.push({ id: `E${edges.length + 1}`, head: h, relation: rel, tail: t, weight: +w.toFixed(2) });
  };
  coreEdges.forEach(([h, rel, t]) => add(h, rel, t, 0.85));
  const target = tenant === 'hospital_gamma' ? 180 : limit;
  let i = 0;
  const types = Object.keys(fillerNames);
  while (nodes.length < target) {
    const type = types[Math.floor(r() * types.length)];
    const pool = fillerNames[type];
    const base = pool[Math.floor(r() * pool.length)];
    const nm = i < 80 ? base : `${base} ${['(oral)', '(IV)', 'cohort B', 'protocol 2', 'variant'][Math.floor(r() * 5)]}`;
    const id = `${type.slice(0, 4).toUpperCase()}:f${i++}`;
    nodes.push({ id, name: nm, type });
    // attach to 1-2 existing nodes, biased toward hubs
    const k = 1 + Math.floor(r() * 2);
    for (let j = 0; j < k; j++) {
      const hubBias = r() < 0.5 ? Math.floor(r() * core.length) : Math.floor(r() * (nodes.length - 1));
      add(id, rels[Math.floor(r() * rels.length)], nodes[hubBias].id);
    }
  }
  const deg = new Map<string, number>();
  edges.forEach((e) => { deg.set(e.head, (deg.get(e.head) ?? 0) + 1); deg.set(e.tail, (deg.get(e.tail) ?? 0) + 1); });
  nodes.forEach((n) => (n.degree = deg.get(n.id) ?? 0));
  return { nodes, edges };
}

export const coreGraph = () => {
  const edges: GEdge[] = coreEdges.map(([h, rel, t], i) => ({ id: `E${i + 1}`, head: h, relation: rel, tail: t, weight: 0.85 }));
  return { nodes: core, edges };
};
