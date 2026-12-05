# HIPAA Privacy Standard Operating Procedures (Synthetic)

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
