# Indian Home Loan Audit Agent: coverage assessment (technical and regulatory)

**Status:** assessment only. No application code was changed to produce this report.
**Basis:** the requirement list supplied in the assessment request. The full specification document was not available to the assessor, so requirement IDs follow the request's section numbers.
**Assessment date:** 22 December 2026 (environment date).
**Production readiness:** NOT READY.

## Status key

| Status | Meaning |
|---|---|
| COMPLETE AND VERIFIED | Implemented, integrated, and test-executed with passing results |
| IMPLEMENTED BUT UNVERIFIED | Code exists; not executed end to end |
| PARTIALLY IMPLEMENTED | Some elements exist; material parts missing |
| NOT IMPLEMENTED | No functional implementation found |
| BLOCKED | Verification prevented by a dependency |
| REGULATORY VERIFY | Legal interpretation or source needs authoritative confirmation |

Regulatory finding classes (per the request): PASS, VIOLATION (verified binding rule breached), OBSERVATION (draft or proposed), VERIFY (conflicting or unresolved).

## Method

1. Searched source, configuration, migrations and tests for each topic (counts below).
2. Opened the relevant modules and read the functions that matter.
3. Checked test coverage by name and by the full-suite run: 871 passed, 0 failed, on the isolated database.
4. Checked regulatory sources with web search. Primary RBI and government texts were not all opened; each item states what was confirmed.

Topic search counts (source files / test files): jurisdiction 0/0; lender type 0/0; governing law 0/0; prepayment or foreclosure 2/1 (calculator only); Key Facts Statement 0/0; rate reset 1/1 (calculator only); benchmark 2/0; spread 9/1 (not rate-reset logic); single point of contact 0/0; penal 2/0; balance transfer 0/0; credit report 2/0 (classifier label only); DPDP or consent 3/0 (not DPDP logic); PAN and Aadhaar 65/14 (substring noise; no masking functions); audit run 4/0 (table definition, no run logic); tool call 0 hits; model fallback 0 hits.

## 1. India-only scope and jurisdiction

| ID | Requirement | Implementation | File / function / table | Test evidence | Status | Gap / next action |
|---|---|---|---|---|---|---|
| 1.1 | Supports Indian borrowers and lenders only | Not present. No borrower country, residency or lender jurisdiction field | none (0 hits for jurisdiction) | none | NOT IMPLEMENTED | Add jurisdiction fields to the case model; enforce in backend |
| 1.2 | Identifies lender type (bank, NBFC, HFC, co-operative bank) | Not present | none | none | NOT IMPLEMENTED | Add lender-type enum and validation |
| 1.3 | Records applicable Indian governing law | Not present | none | none | NOT IMPLEMENTED | Add governing-law field |
| 1.4 | Identifies foreign borrowers, lenders or governing law | Not present | none | none | NOT IMPLEMENTED | Add detection and flags |
| 1.5 | Stops automated conclusions and escalates out-of-scope cases | Not present | none | none | NOT IMPLEMENTED | Add escalation gate before any rule runs |
| 1.6 | Records the reason for escalation | Not present | none | none | NOT IMPLEMENTED | Add reason field and history |
| 1.7 | Preserves jurisdiction decision in audit history | Audit events exist for findings and roles, not for jurisdiction | generic audit tables | none | NOT IMPLEMENTED | Record jurisdiction decision as an audit event |

## 2. Loan input and evidence coverage

Upload, classification and OCR exist for the general document pipeline (`src/documents/extraction.py`, `document_pipeline.py`). Recognised classifier types include: Repayment / Servicing, Sanction Letter, Property / Collateral, Credit Report, Legal / Agreement, plus identity, income and bank types. Required-document missing detection is implemented and tested (`tests/test_income_and_required_documents.py`, passing in the full run).

| ID | Input | Upload | Classification | OCR and extraction | Structured storage | Evidence reference | Page trace | Missing detection | Human correction | Audit history | Status |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 2.1 | Sanction letter | Yes | Yes (Sanction Letter) | Core fields (amount, rate, tenure) | Extracted-details table; confidence table (Stage 2) | Yes (excerpt) | Yes | Yes (required list) | Partial (field review exists; classification correction does not) | Yes | PARTIALLY IMPLEMENTED: used by cross-document rules, not by RBI rules |
| 2.2 | Loan agreement | Yes | Yes (Legal / Agreement) | Terms not verified | Not structured | Not verified | Not verified | Not in required list | Partial | Yes | PARTIALLY IMPLEMENTED |
| 2.3 | Key Facts Statement (KFS) | Upload only (general) | No KFS type | No | No | No | No | No | No | Generic | NOT IMPLEMENTED |
| 2.4 | Rate-reset history | No document path | No | No | Calculator argument only (`build_schedule` rate_resets) | No | No | No | No | No | PARTIALLY IMPLEMENTED: calculator only |
| 2.5 | Repayment schedule | Yes (xlsx and PDF tables) | Yes (Repayment / Servicing) | Yes (`extract_schedule_table_rows`) | Extracted rows | Yes | Yes | Yes | Partial | Yes | IMPLEMENTED BUT UNVERIFIED for the full pipeline; calculation compare covered by `tests/test_loan_calc.py` |
| 2.6 | Prepayment and foreclosure history | No document path | No | No | Calculator functions only (`prepayment_impact`, `foreclosure_amount`) | No | No | No | No | No | PARTIALLY IMPLEMENTED: math only, tested |
| 2.7 | Fee and charge ledger | No document path | No | No | `processing_fee` calculation only | No | No | No | No | No | PARTIALLY IMPLEMENTED: math only |
| 2.8 | Credit-report pulls and report dates | Yes | Yes (Credit Report label) | Dates and scores not extracted | No | Excerpt only | No | Not in required list | No | Generic | PARTIALLY IMPLEMENTED: classified only |
| 2.9 | Borrower consent records | No | No | No | No | No | No | No | No | No | NOT IMPLEMENTED |
| 2.10 | Borrower change requests | No | No | No | No | No | No | No | No | No | NOT IMPLEMENTED |

## 3. RBI prepayment and foreclosure checks

The calculator (`src/audit_engine/loan_calc.py`) computes EMI, schedules, prepayment impact and foreclosure amounts, and has tests (`tests/test_loan_calc.py`). No rule engine applies the RBI directions. No code reads sanction date, renewal date, loan purpose, borrower category and rate type together.

| ID | Requirement | Implementation | Status | Gap / next action |
|---|---|---|---|---|
| 3.1 | Sanction and renewal date handling | None for RBI | NOT IMPLEMENTED | Add dates to case; apply effective-date rule |
| 3.2 | Effective-date selection | None | NOT IMPLEMENTED | Rule table with effective dates |
| 3.3 | Individual borrower identification | None | NOT IMPLEMENTED | Add borrower category field |
| 3.4 | Floating, fixed and hybrid classification | None (calculator takes a rate, no type) | NOT IMPLEMENTED | Add rate-type field and extraction |
| 3.5 | Business vs non-business purpose | None | NOT IMPLEMENTED | Add purpose field |
| 3.6 | Floating-rate exemption for eligible individual non-business loans sanctioned or renewed on or after 1 Jan 2026 | None | NOT IMPLEMENTED; REGULATORY VERIFY (R1) | Implement after R1 is verified from the primary circular |
| 3.7 | Detection of prohibited foreclosure or prepayment charges | None | NOT IMPLEMENTED | Rule using 3.1 to 3.6 |
| 3.8 | Detection of prohibited lock-in periods | None | NOT IMPLEMENTED | Extract lock-in terms; add rule |
| 3.9 | Fixed-rate charge disclosure checks | None | NOT IMPLEMENTED | Disclosure comparison |
| 3.10 | Hybrid loan treatment by rate type at prepayment | None | NOT IMPLEMENTED | Depends on 3.4 |
| 3.11 | Retrospective charge detection | None | NOT IMPLEMENTED | Compare charges with payment history |
| 3.12 | Sanction-letter and agreement disclosure comparison | Cross-document field comparison exists for other fields | NOT IMPLEMENTED for these terms | Add charge fields to comparison |
| 3.13 | Earlier rules for loans before the effective date | None | NOT IMPLEMENTED | Depends on 3.1 and 3.2 |

The request asks that the rule engine use sanction date, renewal date, purpose, category and rate type together. This is absent. A generic prepayment calculation is not compliance coverage, and this report does not treat it as such.

## 4. Interest-rate reset and spread checks

| ID | Requirement | Implementation | Status | Gap / next action |
|---|---|---|---|---|
| 4.1 | Identifies floating-rate loans | None | NOT IMPLEMENTED | Rate-type field (3.4) |
| 4.2 | Identifies applicable benchmark | None | NOT IMPLEMENTED | Benchmark field |
| 4.3 | Stores benchmark values and effective dates | None | NOT IMPLEMENTED | New table with source and effective date |
| 4.4 | Compares benchmark with every recorded reset | None | NOT IMPLEMENTED | Depends on 4.2, 4.3 and 2.4 |
| 4.5 | Recalculates EMI and/or tenure after each reset | `build_schedule(rate_resets=...)` recomputes the schedule | IMPLEMENTED BUT UNVERIFIED for reset input from documents; calculation covered by `tests/test_loan_calc.py` | Connect to reset history |
| 4.6 | Detects unexplained EMI increases | `compare_schedule` compares schedule with extracted values (partial) | PARTIALLY IMPLEMENTED | Add rule with explanation check |
| 4.7 | Detects unexplained tenure extensions | Not implemented as a rule | NOT IMPLEMENTED | Add rule |
| 4.8 | Checks borrower notifications and evidence | None | NOT IMPLEMENTED | Notification document type |
| 4.9 | Maintains historical rate and spread | Not persisted | NOT IMPLEMENTED | Rate history table |

Regulatory status of the draft framework (see R2): OBSERVATION. The draft is not binding. Reset rules must not be enforced as violations until final directions are issued.

## 5. Transparency and disclosure

| ID | Requirement | Implementation | Status | Gap / next action |
|---|---|---|---|---|
| 5.1 | KFS provided before sanction | None | NOT IMPLEMENTED | Needs KFS input (2.3) |
| 5.2 | KFS figures match sanction letter | Not for KFS | NOT IMPLEMENTED | Depends on 2.3 |
| 5.3 | KFS figures match loan agreement | Not for KFS | NOT IMPLEMENTED | Depends on 2.3 |
| 5.4 | Applicable fees and charges disclosed | Not checked | NOT IMPLEMENTED | Fee comparison |
| 5.5 | Single point of contact identified | None | NOT IMPLEMENTED; REGULATORY VERIFY (R8) | Verify basis first |
| 5.6 | Exact basis for the SPOC requirement verified | Not verified | REGULATORY VERIFY (R8) | Authoritative source needed |
| 5.7 | Penal charges disclosed | "penal" appears in 2 source files, not as this rule | NOT IMPLEMENTED | Extract penal-charge terms |
| 5.8 | Penal charges applied prospectively | None | NOT IMPLEMENTED | Rule on dates |
| 5.9 | Penal charges match board-approved policy | No policy data | NOT IMPLEMENTED | Needs policy input |
| 5.10 | Balance-transfer charges comply | None (0 hits) | NOT IMPLEMENTED; REGULATORY VERIFY (R9) | Verify rule first |
| 5.11 | Outgoing lender releases property documents within timeline | None (0 hits) | NOT IMPLEMENTED; REGULATORY VERIFY (R9) | Verify timeline first |

## 6. Credit reporting

| ID | Requirement | Implementation | Status | Gap / next action |
|---|---|---|---|---|
| 6.1 | Stores credit-report dates | No | NOT IMPLEMENTED | Add report-date field |
| 6.2 | Records source of each report | No | NOT IMPLEMENTED | Add source field |
| 6.3 | Records score date used in audit | No | NOT IMPLEMENTED | Add score-date field |
| 6.4 | Identifies stale credit information | No | NOT IMPLEMENTED | Staleness rule (audit evidence, not violation) |
| 6.5 | Weekly reporting requirement after verifying effective date | No | NOT IMPLEMENTED; REGULATORY VERIFY (R10) | Verify before implementing |
| 6.6 | Adverse entries remaining after closure | No | NOT IMPLEMENTED | Needs closure date (6.7) |
| 6.7 | Loan closure date recorded | No | NOT IMPLEMENTED | Add field |
| 6.8 | Discrepancy between closure record and credit status | No | NOT IMPLEMENTED | Depends on 6.6 and 6.7 |
| 6.9 | Findings with evidence references | Generic findings support evidence references | PARTIALLY IMPLEMENTED (mechanism only) | Add credit-specific rules |

## 7. DPDP Act and Rules

| ID | Requirement | Implementation | Status | Gap / next action |
|---|---|---|---|---|
| 7.1 | Borrower privacy notices | None | NOT IMPLEMENTED | Notice document type and check |
| 7.2 | Description of collected personal data | None | NOT IMPLEMENTED | Data inventory |
| 7.3 | Purpose of collection | None | NOT IMPLEMENTED | Purpose register |
| 7.4 | Consent withdrawal information | None | NOT IMPLEMENTED | Depends on 2.9 |
| 7.5 | Consent record storage | None | NOT IMPLEMENTED | Consent table |
| 7.6 | Consent source and timestamp | None | NOT IMPLEMENTED | Consent table |
| 7.7 | Consent retrieval and production | None | NOT IMPLEMENTED | Depends on 7.5 |
| 7.8 | Data minimisation | Not reviewed as a control | NOT IMPLEMENTED | Review fields stored |
| 7.9 | Retention and deletion controls | Audit trail is append-only by design; no retention or deletion schedule | NOT IMPLEMENTED | Retention policy and job |
| 7.10 | Sensitive information redaction in findings | Not for findings | NOT IMPLEMENTED | Redaction in finding text |
| 7.11 | PAN masking | No masking function found | NOT IMPLEMENTED | Add masking |
| 7.12 | Aadhaar masking | No masking function found | NOT IMPLEMENTED | Add masking |
| 7.13 | Bank account masking | No masking function found | NOT IMPLEMENTED | Add masking |
| 7.14 | Contact-detail masking | No masking function found | NOT IMPLEMENTED | Add masking |
| 7.15 | Last-four-digit display where appropriate | None | NOT IMPLEMENTED | Add display rule |
| 7.16 | Minimisation in logs and exports | Structured logs exist (`src/logging_setup.py`); personal-data content not verified | IMPLEMENTED BUT UNVERIFIED | Audit log fields |
| 7.17 | Controls against sending borrower data to external AI | AI explainer posts to a configured OLLAMA_URL; no control on data sent or destination | PARTIALLY IMPLEMENTED (configuration only) | Add allowlist and redaction before any external call |

Borrower-name masking exists in the case header (first letter shown, rest replaced). It is a display rule only and is not one of 7.11 to 7.15.

## 8. Agent state, audit runs and tool logging

| ID | Requirement | Implementation | Status | Gap / next action |
|---|---|---|---|---|
| 8.1 | Unique audit-run ID | `audit_runs` table defined in raw DDL (`heron_pg.py`) | PARTIALLY IMPLEMENTED (table only) | Wire run creation |
| 8.2 | Loan reference per run | Table column only | PARTIALLY IMPLEMENTED | Wire |
| 8.3 | Run start and completion timestamps | Table only | PARTIALLY IMPLEMENTED | Wire |
| 8.4 | Persistent state independent of sessions | Database storage exists; no run-state logic | NOT IMPLEMENTED | Run state machine |
| 8.5 | Explicit run handle between steps | None | NOT IMPLEMENTED | Pass run ID through the pipeline |
| 8.6 | Individual check execution status | None | NOT IMPLEMENTED | Per-check status |
| 8.7 | Tool-call input logging | None | NOT IMPLEMENTED | Tool log table |
| 8.8 | Tool-call output logging | None | NOT IMPLEMENTED | Tool log table |
| 8.9 | Tool-call timestamps | None | NOT IMPLEMENTED | Tool log table |
| 8.10 | Failure recording | Generic error logs only | NOT IMPLEMENTED for checks | Per-check failure record |
| 8.11 | Retry limited to one additional attempt | None | NOT IMPLEMENTED | Retry policy |
| 8.12 | Unaffected checks continue after a failure | None | NOT IMPLEMENTED | Isolation per check |
| 8.13 | Skipped or unavailable checks recorded | Risk assessments record "not configured" (Stage 4) | PARTIALLY IMPLEMENTED (risk only) | Extend to all checks |
| 8.14 | Model identity and approved effort recorded | `OLLAMA_MODEL` environment default; not recorded per run | NOT IMPLEMENTED | Record in run |
| 8.15 | Model fallback recorded | None | NOT IMPLEMENTED | Fallback policy |
| 8.16 | Re-run affected checks after approved fallback | None | NOT IMPLEMENTED | Depends on 8.15 |
| 8.17 | Finding traceable to its audit run | Findings have no run ID | NOT IMPLEMENTED | Add run ID to findings |

## 9. Finding output and human escalation

| ID | Requirement | Implementation | Status | Gap / next action |
|---|---|---|---|---|
| 9.1 | Masked loan reference | Loan reference shown; masking not applied | PARTIALLY IMPLEMENTED | Add masking |
| 9.2 | Sanction date | Not in finding | NOT IMPLEMENTED | Add field |
| 9.3 | Rate type | Not in finding | NOT IMPLEMENTED | Add field |
| 9.4 | Governing rule set used | Not recorded | NOT IMPLEMENTED | Add rule-set reference |
| 9.5 | Finding ID | Yes (findings register) | COMPLETE AND VERIFIED (`tests/test_findings_*`, passing in the full run) | None |
| 9.6 | Check name | Rule ID and description | PARTIALLY IMPLEMENTED | Map to check names |
| 9.7 | Status PASS / VIOLATION / OBSERVATION / VERIFY | Findings use review statuses (pending, accepted, rejected) and severity (Critical to Informational). Not these four statuses | NOT IMPLEMENTED | Add regulatory status |
| 9.8 | Evidence reference | Yes | COMPLETE AND VERIFIED for findings evidence (`tests/test_findings_*`) | None |
| 9.9 | Rule reference and effective date | Not in finding | NOT IMPLEMENTED | Depends on section 10 |
| 9.10 | Explanation | Description and corrective-action fields | PARTIALLY IMPLEMENTED | Map to explanation field |
| 9.11 | Human-review requirement flag | Human sign-off on findings (`requires_human_signoff`, default True) | COMPLETE AND VERIFIED (service default; covered by maker-checker tests) | None |
| 9.12 | Summary counts by status | Counts by severity and review status; not the regulatory status set | PARTIALLY IMPLEMENTED | Depends on 9.7 |
| 9.13 | List of matters requiring human review | Review queues exist (maker-checker) | PARTIALLY IMPLEMENTED | Add regulatory escalation list |
| 9.14 | Escalation: unclear governing rule set | None | NOT IMPLEMENTED | Depends on 1.3 and section 10 |
| 9.15 | Escalation: material VERIFY findings | None | NOT IMPLEMENTED | Depends on 9.7 |
| 9.16 | Escalation: foreign parties or law | None | NOT IMPLEMENTED | Depends on 1.4 |
| 9.17 | Escalation: suspected data-protection breach | None | NOT IMPLEMENTED | Depends on section 7 |
| 9.18 | Escalation: conflicting regulatory sources | None | NOT IMPLEMENTED | Depends on section 10 |
| 9.19 | No final legal conclusion; no automatic approve, reject or modify | Findings require human sign-off; no automatic loan decision; the calculator never edits loan data | COMPLETE AND VERIFIED for the no-automatic-decision rule (maker-checker tests) | Keep report wording |

## 10. Regulatory source and rule management

| ID | Requirement | Implementation | Status | Gap / next action |
|---|---|---|---|---|
| 10.1 | Rule ID and description | Configuration keys only (`config/cross_document_rules.json`, `config/risk_thresholds.json`) | NOT IMPLEMENTED for regulatory rules | Regulatory rule table |
| 10.2 | Regulatory source | Not recorded | NOT IMPLEMENTED | Add source field |
| 10.3 | Official source URL | Not recorded | NOT IMPLEMENTED | Add URL field |
| 10.4 | Publication date | Not recorded | NOT IMPLEMENTED | Add field |
| 10.5 | Effective date | Not recorded for regulatory rules | NOT IMPLEMENTED | Add field |
| 10.6 | Expiry or supersession | Not recorded | NOT IMPLEMENTED | Add field |
| 10.7 | Jurisdiction and applicability | Not recorded | NOT IMPLEMENTED | Add field |
| 10.8 | Verification status | Not recorded | NOT IMPLEMENTED | Add field |
| 10.9 | Draft / final distinction | Not recorded | NOT IMPLEMENTED | Add field |
| 10.10 | Rule version | Configuration `_note` text only | NOT IMPLEMENTED | Add version |
| 10.11 | Last verification date and reviewer approval | `_set_by` text only | NOT IMPLEMENTED | Add approval record |
| 10.12 | Change history | Configuration files are not versioned in the database | NOT IMPLEMENTED | Versioned rule table |

Current limitation: the two threshold values (70% and 50%) were supplied in chat and are recorded only as demo values in a JSON file. They are not a regulatory rule.

## Regulatory verification log

Sources checked on 22 December 2026 by web search. Primary texts were not all opened, so each item states what was confirmed.

| ID | Item | Finding | Source | Class |
|---|---|---|---|---|
| R1 | RBI Pre-payment Charges on Loans Directions, 2025 | Issued 2 July 2025. Apply to loans sanctioned or renewed on or after 1 January 2026. Individuals with non-business floating-rate loans may not be charged prepayment fees, irrespective of source of funds, with no minimum lock-in. For dual or special-rate loans the rule applies only when the loan is floating at prepayment. Business and MSE loans have separate thresholds. | RBI circular index (Id=12878) and circular "circularonforeclosurecharges02072025" on website.rbi.org.in; secondary commentary (taxmann.com) | VERIFY: primary circular located in search but not opened. Effective-date and exemption wording must be confirmed from the circular before any rule is written |
| R2 | RBI draft Interest Rates on Loans and Advances Directions, 2026 | Draft published 12 August 2026; comments due 11 September 2026. Floating-rate reset periodicity up to three months, locked for the loan's life. Spread is a markup over benchmark, excluding fees. Benchmark, reset periodicity and reset date must appear in the agreement. | RBI draft text (Id=5143) and consultation page C2R/2026-27/504; press release prid=63355 | OBSERVATION: draft, not binding. The request's "1 April 2027" implementation date and "three-year spread freeze" were not confirmed by the text seen |
| R3 | RBI spread-lock removal in 2025 | Conflicting information in the request; not resolved | none confirmed | VERIFY |
| R4 | DPDP Rules notified November 2025; Rules 1, 2, 17 to 21 in force on notification | Confirmed by secondary sources and a PIB document dated November 2025 | static.pib.gov.in (November 2025 PDF); secondary analyses | PASS for the notified dates; VERIFY for the rest |
| R5 | DPDP Rule 4, consent managers, around 13 November 2026 | Sources agree on about one year after the enforcement notification, but disagree on the exact day | secondary (egov.eletsonline.com, taxmann and others). Official Gazette not opened | VERIFY |
| R6 | DPDP core obligations, around 13 May 2027 | Sources say about 18 months after notification. Not confirmed from the Gazette | secondary | VERIFY |
| R7 | Data Protection Board status | Not confirmed | not searched in detail | VERIFY |
| R8 | Single point of contact requirement | Not verified | not searched | VERIFY |
| R9 | Balance-transfer charge rule and property-document release timeline | Not verified | not searched | VERIFY |
| R10 | Weekly credit-reporting requirement and effective date | Not verified | not searched | VERIFY |

The request's 13 November 2026 consent-manager milestone and 13 May 2027 obligation milestone must be checked against the Gazette before any legal violation is raised.

## A. Overall coverage

Numbered requirements assessed: 1.1 to 1.7 (7); 2.1 to 2.10 (10 inputs, each with sub-checks); 3.1 to 3.13 (13); 4.1 to 4.9 (9); 5.1 to 5.11 (11); 6.1 to 6.9 (9); 7.1 to 7.17 (17); 8.1 to 8.17 (17); 9.1 to 9.19 (19); 10.1 to 10.12 (12). Total: 124 numbered requirements, plus regulatory items R1 to R10.

| Status | Numbered requirements (approximate; rows above are authoritative) |
|---|---|
| COMPLETE AND VERIFIED | 3 (9.5, 9.8, 9.11), plus 9.19 |
| IMPLEMENTED BUT UNVERIFIED | 4 (2.5, 4.5, 7.16, and the repayment-schedule path) |
| PARTIALLY IMPLEMENTED | About 22 |
| NOT IMPLEMENTED | About 91 |
| BLOCKED | 0 |
| REGULATORY VERIFY | 10 items (R1 to R10), plus REGULATORY VERIFY tags on 3.6, 5.5, 5.10, 5.11 and 6.5 |

## B. Fully implemented requirements, with evidence

- **Finding ID, evidence reference, no automatic decision (9.5, 9.8, 9.19):** findings register and evidence (`src/findings/service.py`, `src/api/finding_workflow.py`). Tests: `tests/test_findings_maker_checker_live.py` (11 passing), `tests/test_findings_http_e2e.py` (passing); full suite 871 passing on the isolated database.
- **Human sign-off on findings (9.11):** `requires_human_signoff` defaults to True in `src/findings/service.py`; covered by maker-checker tests.
- **EMI, schedule, prepayment impact, foreclosure amount (calculator; part of 3.x and 4.5):** `src/audit_engine/loan_calc.py`; tests in `tests/test_loan_calc.py` passing in the full run. These do not implement RBI rules.
- **Missing required-document detection (2.x):** `_required_document_findings` in `app_v3_themed.py`; tests passing.

## C. Partial and missing requirements

- **Section 1 (jurisdiction):** nothing exists. Needs fields, a backend gate, escalation and audit entries.
- **Section 2 (inputs):** sanction letter and repayment schedule are the strongest. KFS, fee ledger, prepayment history, consent records and change requests are missing as document types or structured data. Rate-reset history exists only as a calculator argument.
- **Section 3 (RBI prepayment):** no rule engine. The calculator is not connected to any regulatory rule.
- **Section 4 (rate reset):** no benchmark storage, no historical rate table, no unexplained-increase rule.
- **Section 5 (transparency):** no KFS, penal-charge, single-point-of-contact, balance-transfer or property-release checks.
- **Section 6 (credit reporting):** no dates, sources, closure or staleness logic.
- **Section 7 (DPDP):** only borrower-name masking. No PAN, Aadhaar, account or contact masking; no consent records; no retention or deletion; no control on external AI calls.
- **Section 8 (agent state):** an `audit_runs` table exists, but no code creates or updates runs. No tool-call logs, retries, per-check status or model fallback.
- **Section 9 (findings output):** findings lack the regulatory status set, sanction date, rate type, rule reference and effective date. Regulatory escalation does not exist.
- **Section 10 (rule management):** regulatory rules are not stored. Only demo configuration values exist.

## D. Regulatory verification gaps

1. R1: the effective-date and exemption wording of the Pre-payment Charges Directions, 2025 (primary circular not yet opened).
2. R2: the final status of the draft interest-rate directions, and the 1 April 2027 implementation date and three-year spread freeze named in the request.
3. R3: the 2025 spread-lock removal, on which the sources conflict.
4. R5 and R6: the exact Gazette dates for the consent-manager and core DPDP obligations.
5. R7: Data Protection Board status.
6. R8: the basis of the single-point-of-contact requirement.
7. R9: balance-transfer charges and property-document release timelines.
8. R10: the weekly credit-reporting requirement and its scope.

## E. Critical security and data-protection gaps

1. No masking of PAN, Aadhaar, account numbers or contact details (7.11 to 7.15). Documents containing these may be stored and displayed.
2. No consent records (2.9, 7.5 to 7.7). The application cannot show a lawful basis for processing.
3. No retention or deletion controls (7.9). Stored personal data has no lifecycle.
4. External AI calls are not controlled (7.17). The explainer posts to a configured URL; nothing enforces an allowlist or redaction.
5. No tool logs (8.7 to 8.9). There is no record of what data each step used.
6. Audit run IDs are not used (8.1 to 8.5, 8.17). Findings cannot be traced to a run.
7. API authorization is verified by the P0.1 matrix, and the findings register enforces maker-checker. UI-only restrictions are not relied on for API access.

## F. Priority implementation roadmap (for approval; not started)

**P0: data protection, unauthorised access, audit correctness**
- Masking for PAN, Aadhaar, account numbers and contact details, with last-four display (7.11 to 7.15).
- Consent record table and retrieval (2.9, 7.5 to 7.7).
- Redaction and an allowlist before any external AI call (7.17).
- Audit runs in use, with run IDs on findings, and tool logs that carry no personal data (8.1 to 8.9, 8.17).

**P1: core RBI audit rules and evidence traceability**
- Jurisdiction and lender-type gate with escalation (1.1 to 1.7, 9.14, 9.16).
- Regulatory rule table with source, dates, status, version and approval (10.1 to 10.12), seeded only after R1 is verified from the primary circular.
- Loan facts needed by the RBI rules: sanction date, renewal date, rate type, purpose, borrower category (3.1 to 3.5, 4.1).
- Prepayment and foreclosure checks (3.6 to 3.13), after R1.
- Key Facts Statement input and comparison (2.3, 5.1 to 5.4).

**P2: credit reporting, transparency, workflow and reporting**
- Rate-reset history, benchmark storage and reset checks (4.2 to 4.9). The draft is OBSERVATION until final.
- Penal-charge, single-point-of-contact, balance-transfer and property-release checks, each after its verification (5.5 to 5.11).
- Credit-report dates, sources, score dates, closure and staleness (6.1 to 6.8). Stale evidence and violations stay separate.
- Finding status set PASS / VIOLATION / OBSERVATION / VERIFY, and the regulatory escalation list (9.7, 9.12 to 9.18).

**P3: enhancements and usability**
- Borrower change-request intake (2.10).
- Readable regulatory reference pages in the UI.

## G. Final readiness decision

| Area | Assessment |
|---|---|
| Indian home-loan audit coverage | NOT READY. Jurisdiction, most inputs and most checks are missing |
| RBI regulatory rule coverage | NOT READY. No RBI rule is implemented; the primary circular has not been verified |
| DPDP and data-protection coverage | NOT READY. Only borrower-name masking exists; consent, retention and external-AI controls are missing |
| Evidence and audit-trail completeness | PARTIAL. Findings evidence and the audit trail are sound for what exists; run IDs and tool logs are missing |
| Human-review and escalation readiness | PARTIAL. Maker-checker and sign-off work; regulatory escalation does not exist |
| End-to-end demonstration readiness | PARTIAL. The demo runs with synthetic data for the cross-document and workflow features, not for RBI or DPDP checks |
| Production readiness | NOT READY |

No regulatory compliance is claimed. The application is a technical prototype for cross-document and workflow checks on synthetic data.
