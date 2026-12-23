# Changelog

## Step 1: regulatory rule registry and prepayment rules (2026-12-23)

Status: complete for Step 1. Regulatory status of every rule is VERIFY. Production readiness: NOT READY.

### Added
- `config/regulatory_rules.json`: versioned rule registry. Each rule has an ID, name, document reference, official source URL, clause, publication and effective dates, supersession date, lender, borrower and loan-type applicability, purpose conditions, status, version, severity, evidence requirements, last verification date, and approver fields.
- `src/regulatory/registry.py`: loads and validates the registry. It refuses unknown statuses, supersession dates before the effective date, duplicate IDs, missing fields, and any ACTIVE rule without an approver. A rule may confirm a violation only when it is ACTIVE, approved, and in effect on the audit date.
- `src/regulatory/prepayment.py`: rules PP-01 to PP-11 for RBI/2025-26/64 (Pre-payment Charges on Loans) Directions, 2025. Covers the 1 January 2026 boundary, lender scope, the individual floating-rate rule, business-loan limits, hybrid loans by phase on the prepayment date, lock-in, fixed-rate charges, disclosure, earlier waivers, lender-initiated prepayment, and pre-2026 loans with retrospective charges.
- `tests/test_regulatory_registry.py` (9 tests) and `tests/test_regulatory_prepayment.py` (31 tests), covering boundary dates, hybrid phases, business and non-business loans, individual and non-individual borrowers, missing and invalid inputs, and the rule that VERIFY cannot produce a confirmed violation.

### Changed
- `src/regulatory/prepayment.py` (previously a draft): rule metadata now comes from the registry. A breach is reported as VIOLATION only for an activated, approved rule. Otherwise it is reported as VERIFY and the result states what is unresolved. Invalid inputs raise `FactsError`. The fixed-rate phase now records that the floating-rate rule does not apply.
- `src/regulatory/__init__.py`: package docstring.

### Not changed
- Generic loan checks (`src/audit_engine/rule_engine.py`), evidence rules, loan calculations, findings service, database schema, and the least-privilege database role. Regression: `tests/test_rule_engine.py`, `tests/test_evidence_rules.py`, `tests/test_loan_calc.py` pass together with the new tests (89 passed in total).

### Not done (needs approval)
- No database migration. The registry is configuration only, which meets the versioning requirement for this step.
- No activation of any rule. Activation needs a named human approver and the official source verified.

## Step 1 correction round (2026-12-23)

Responds to the NOT APPROVED review. All rules remain VERIFY. No rule was activated. No database change.

### Changed
- Missing lock-in date: a lock-in with no prepayment date now returns VERIFY (INSUFFICIENT_EVIDENCE), never PASS.
- PP-10: effective date removed (it was not in the source). PP-10 cannot be activated without a verified effective date.
- PP-11: relabelled as a policy-consistency check (kind POLICY_CONSISTENCY). It reports OBSERVATION, never VIOLATION.
- Lender subtype: required and explicit. Ambiguous or unsupported values are refused. HFC and Local Area Bank are UNVERIFIED_SCOPE (VERIFY, not enforceable).
- MSE: non-individual business loans need an MSE status and, if MSE, a documented evidence reference. Otherwise VERIFY.
- Missing inputs: external status VERIFY, internal reason code INSUFFICIENT_EVIDENCE.
- last_verification_date: null for all rules. A reviewer has not yet checked the official text. Registry rejects dates before publication, in the future, or unparseable.
- Registry: ACTIVE requires approver, verification date and verified effective date. Rule kind must be REGULATORY or POLICY_CONSISTENCY.

### Added
- `docs/compliance/APPROVAL_RECORD_DESIGN.md` (design, for review).
- `docs/compliance/proposed_migration_regulatory_approvals.sql` (review only; not in migrations/; not run).

### Tests
- 118 passed: registry, prepayment and regression suites (`pytest tests/test_regulatory_registry.py tests/test_regulatory_prepayment.py tests/test_rule_engine.py tests/test_evidence_rules.py tests/test_loan_calc.py tests/test_crossdoc.py`).

## Step 2 (partial): masking and KFS comparison (2026-12-23)

### Added
- `src/security/masking.py`: masks PAN, Aadhaar, account numbers, Indian mobile numbers and email addresses, showing only the last four characters or digits. Generic numbers and amounts are left alone (account numbers need a keyword before them).
- `src/documents/kfs.py`: finds loan amount, interest rate, tenure and EMI in KFS text, with the character span of each value. Compares them with the sanction letter and the agreement. A mismatch is VERIFY, never a violation. Checks the KFS date against the sanction date.
- `tests/test_masking.py` (8 tests) and `tests/test_kfs.py` (9 tests), all synthetic.

### Not done in Step 2
- Masking is not yet applied to stored extraction output, findings or reports. Wiring it in changes stored data and needs approval.
- KFS extraction is wired to no pipeline or screen. Only four figures are parsed.
- Penal charges, fees, dates and parties are not extracted.
- Property documents and DOCX inputs are not handled by the new code.
- Character spans are provided by the KFS parser only. The general extraction pipeline keeps page references, not spans.
- No database change.

## Step 2 (demo follow-up): masking in the extraction view (2026-12-23)
- `mask_frame` added to `src/security/masking.py`. The extraction table's Value and Evidence columns are masked in the on-screen table and in the CSV download. Stored data is unchanged. Test added (9 masking tests in total).
- Per-role check passes for all five demo roles.

## Step 2 (follow-up): loan terms extraction (2026-12-23)
- `src/documents/terms.py`: extracts penal charge percentage, processing fee (percentage or amount), sanction, disbursement and agreement dates (parsed; never guessed), and borrower and lender names. Each value carries its character span. Missing terms are absent. Tests: `tests/test_terms_extraction.py` (8 tests, synthetic).
- Not done: co-borrower, property details, board-policy comparison, and wiring into the upload pipeline.

## Step 2 (follow-up): property documents and DOCX (2026-12-23)
- `src/documents/property.py`: extracts property type, valuation amount and date, address, and title-deed reference, each with its character span. Address is personal-location data: callers must mask it before display.
- DOCX: the existing `extract_document_text` reads paragraphs and tables. Verified by a test that builds a DOCX and reads it back (`tests/test_property_and_docx.py`, 5 tests).
- Not done: LTV calculation against the loan amount, and wiring into the upload pipeline.

## Step 2 (wired): loan and property terms panel (2026-12-23)
- `src/ui/terms_panel.py`: read-only panel in the Documents section listing penal charges, fees, dates, parties, property terms and KFS figures, with masked values, source offsets and status VERIFY. Borrower names show first letters only, as in the case header. Tests: `tests/test_terms_panel.py` (5 tests).
- Not done: the KFS-to-sanction and KFS-to-agreement comparison is not yet shown in the panel; LTV is not calculated.

## Step 3 (core): audit run record and agent workflow (2026-12-23)
- `src/agents/audit_run.py`: append-only audit-run log (`data/audit_runs/<run>.jsonl`, no database change). Each step records name, status, attempts, timestamps, model ID, and an input hash (never raw values). The loan reference is masked in the log.
- Retry: at most one retry per step. A failure is recorded and the other checks continue. Failed steps are listed when the run finishes.
- Reviewer: adds flags only. It cannot change a result (tested).
- Drafts: marked DRAFT, cannot be exported until a named approver approves (tested).
- Tests: `tests/test_audit_run.py` (9 tests).
- Not done: the planner is a fixed order, not a decision-making agent. No language model is called. Steps 4 to 8 are not started.

## Step 6 (demo): governance and privacy controls (2026-12-23)
- `src/governance/governance.py`: consent grants and withdrawals as append-only events (source, timestamp, purpose, notice version). Borrower IDs stored as salted SHA-256 hashes. Processing needs current consent for the purpose. Model access to borrower data requires approved retention terms in config. DPDP milestones are reported as VERIFY. A VIOLATION that could lead to borrower action requires human review. Retention job is dry-run by default and never touches consent records.
- `config/governance.json`: retention period, approved models (none), DPDP milestones (VERIFY).
- Tests: `tests/test_governance.py` (14 tests).
- Not done: database tables for consent and notices (a migration will be proposed for review), notice-version screens, and a privacy notice text. Borrower salt defaults to a demo value and must be set via HERON_GOV_SALT outside the demo.

## Step 7 (demo): security (2026-12-23)
- `src/security/upload_validation.py`: extension allowlist, size limit, file-name path checks, and file-signature checks (contents must match the extension). Approver check: only the REGULATORY_APPROVER role may approve a rule. Tests: `tests/test_security_step7.py` (10 tests).
- Verified existing controls: the API already checks uploads against their magic bytes, enforces the size limit, and runs a malware scan. Document encryption (AES-GCM) and JSON field encryption exist.
- Not done: wiring the new validator into the API (duplicates the existing check); encrypting stored extraction snapshots (changes stored data); an approval API (approvals are still edited in config, not recorded).
- Flag: `docs/demo/DEMO_CREDENTIALS.md` contains demo passwords in the repository. Recommend moving it out of the repository.

## Step 8 (demo): per-loan report and portfolio summary (2026-12-23)
- `src/reporting/loan_audit_report.py`: builds a per-loan report (masked loan reference, sanction date, rate type, rule set, findings table with ID, check, status, reason code, evidence reference, rule reference, effective date, human-review flag, audit-run ID, timestamp), renders it as Markdown with the "not a legal conclusion" disclaimer, and summarises a portfolio by status and rule, listing every item needing human review. Tests: `tests/test_loan_audit_report.py` (7 tests).
- Effective dates are shown as not verified until the registry holds a verified date.
- Not done: the report is not in the Streamlit UI or the export buttons; reports are not stored; the database-backed audit-history tests need TEST_DATABASE_URL and were not run in this session's check.

## Step 4 (demo): advisory analytics (2026-12-23)
- `src/advisory/advisory.py`: robust outlier flags for fee ledgers (median and MAD), EMI jump flags (default over 20%), a transparent advisory risk score with declared weights (model version and training description recorded), and a fairness report of flag rates per permitted group. Protected characteristics (gender, religion, caste, age and similar) are refused.
- Every output is labelled ADVISORY and is a separate type from a rule result. None changes a rule result.
- Training: none in the demo. Weights are declared, and the only data is a synthetic description. No borrower data is used.
- Tests: `tests/test_advisory.py` (13 tests).
- Not done: a learned model; training on real borrower data (needs approval of the data scope); wiring into the screens.

## Step 5 (demo): drafts with human sign-off (2026-12-23)
- `src/drafting/drafts.py`: three draft kinds (finding summary, reviewer note, borrower notice). Drafts are built only from rule results, with each sentence taken from the result's own explanation. Each draft cites rule IDs and evidence references and carries the "not a legal conclusion" disclaimer. A number that appears in no source is refused.
- Borrower notices describe every open item (VIOLATION, VERIFY or OBSERVATION) only as "under review", and mask the loan reference.
- Export is blocked until a named approver with a reviewer role approves that exact text. Approval is bound to the text's SHA-256 and recorded in an append-only log. Any edit after approval blocks export.
- Tests: `tests/test_drafts.py` (10 tests).
- Not done: a language model (drafting is template-based, deliberately); screens and send/export buttons; a borrower-notice template reviewed by legal.

## Screens: audit report and drafts (2026-12-23)
- `src/ui/audit_report_panel.py`: in the Reports section, a form for synthetic loan facts, the rules run on them, the per-loan report, drafts (finding summary, reviewer note, borrower notice), and approval. Approval needs a reviewer or regulatory approver role, and export appears only after approval of that exact text. Viewers can read the report but cannot approve.
- Tests: `tests/test_audit_report_panel.py` (5 tests, form conversion).
- Not done: the form is manual entry only (no upload-to-facts link); the sanctioned amount is fixed at Rs 50 lakh in the form (demo simplification); the approval button flow was not clicked through in a browser.

## Report panel: document prefill and browser approval check (2026-12-23)
- The report form can suggest the sanction date and sanctioned amount from the scanned documents. Each suggestion shows its document and character offsets. The user checks and can change every value.
- Demo role mapping for drafts: auditor is a reviewer, administrator is a regulatory approver. Other roles cannot approve.
- Fix: the report and its drafts stay on screen after any rerun, so approval is not lost.
- Browser check (headless Chrome, demo auditor): report built, draft approved, export shown, no error panels. The approval was written to data/drafts/approvals.jsonl (demo data).
- Tests: 3 added in tests/test_audit_report_panel.py (prefill and role mapping).

## Report panel: subtype, rate type and saved reports (2026-12-23)
- `src/documents/classify_facts.py`: lender subtype and rate type are suggested only when the document states them in words (for example "Small Finance Bank", "floating rate"). A bank name alone gives no suggestion. Conflicting rate statements give none. Each suggestion carries its offsets.
- The report form pre-fills these two fields with their sources, as it does for the sanction date and amount. The user confirms.
- `src/reporting/report_store.py`: saved reports are written once per content hash, with an append-only index, and checked for tampering on load. Only the masked report is saved. The panel has a "Save this report" button.
- Browser check (demo auditor): rules run, draft approved, export shown, report saved, no error panels.
- Tests: `tests/test_classify_facts.py` (5), `tests/test_report_store.py` (3), and 2 more prefill tests in `tests/test_audit_report_panel.py`.
- Not done: subtypes and rates are not inferred where the document is silent; a subtype still needs a person to confirm it.

## Governance tables (approved): migration e5f6a7b8c9d0 (2026-12-23)
- Six append-only tables: regulatory_rule_approvals, consent_events, notice_versions, audit_run_steps, draft_approvals, saved_reports. Checks enforce decision and status values, non-blank sources and rationales, hashes of 64 characters, and that a consent grant needs a source and a notice version. Application role: SELECT and INSERT only.
- Tested on the isolated container: upgrade, UPDATE and DELETE refused, blank consent source refused, clean-migration and schema tests pass (11 tests).
- Applied to the demo database after a backup (C:\HeronIDP_Secure_Backups\pre_governance_tables). Verified: all six tables present, head e5f6a7b8c9d0.
- Defaults used for decisions not stated: roles as mapped in the report panel (auditor = reviewer, admin = regulatory approver); retention periods undecided, so no deletion job runs against these tables; salt for borrower hashes still read from HERON_GOV_SALT.
- Not done: the code still writes to the file stores. Switching the stores to these tables is the next step.

## Stores moved to the database (2026-12-23)
- `src/db/governance_store.py`: database versions of the consent store, draft approval log, saved-report store and audit-run step recording. INSERT and SELECT only.
- The Reports panel uses the database when reachable (shown on screen as "Storage: database"), otherwise the file stores.
- Tests: `tests/test_governance_db.py` (6 tests, run on the isolated container; skipped without ENTERPRISE_TEST_DATABASE_URL). All six pass.
- Browser check on the demo with the app's own role: draft approved, report saved; demo database now holds 1 draft approval and 1 saved report (checked with the app connection).
- Not done: consent is not yet wired into any screen; audit-run steps are not yet written to the database by the agent workflow (only the store exists); the regulatory-rule approvals table is not yet written by any code path.

## Consent screen, audit-step database sink, regulatory decision record (2026-12-23)
- Consent panel in Document intelligence: grants and withdrawals with source and notice version. Screen shows only a short hash prefix. Uses the database when reachable.
- Audit runs: optional database connection writes each step to `audit_run_steps` as well as the log file.
- Regulatory decisions: `record_rule_approval` writes to `regulatory_rule_approvals`. Only the regulatory-approver role may record one; ACTIVATE needs the source check date and a verified effective date. The registry does NOT read these records yet, so recording a decision cannot make a rule enforceable.
- Tests: `tests/test_governance_db.py` now 10 tests, all passing on the isolated container.
- Not done: a screen for recording regulatory decisions; the registry reading approvals from the database (deliberately deferred until primary sources are verified).

## Rate-reset and credit-report rules (code only, not activated)
- `src/regulatory/rate_and_credit.py`: RR-01 to RR-05 (reset and repo-linked rate checks), SL-01 (spread-lock conflict; both readings shown), CR-01 to CR-03 (credit-report rules; CR-03 applies from 2026-07-01 and returns VERIFY when scope is unknown), DR-01 and DR-02 (DRAFT; OBSERVATION only; off by default in `config/draft_rule_switches.json`).
- `config/regulatory_rules.json` now has 21 rules, all VERIFY or DRAFT. `config/repo_rate.json` has no rate (`rate_pct` null), so repo-linked checks return VERIFY until a rate is entered.
- `tests/test_rate_and_credit.py`: 16 tests, passing.
- Not done: wiring these results into the findings or report screens.

## Snapshot encryption check
- Stored case snapshots (`audit_cases.snapshot_json`) are written through `_protect_text` and read through `_unprotect_text`. These encrypt with Fernet when `HERON_DATA_KEY` is set and keep legacy plaintext readable. No schema change.
- Uploaded documents were already encrypted on write when the key is set.
- `documents_json` holds only file names, stored names, byte counts and SHA-256 hashes, not extracted text.
- The demo environment has no `HERON_DATA_KEY` configured, so demo snapshots are stored as plaintext. Production configuration already requires the key. Setting a key for the demo is a decision for the user, because losing a key makes stored data unreadable.
- `tests/test_snapshot_encryption.py`: 4 tests, passing (synthetic key generated in the test).

## Registry test tightening (task 1)
- `tests/test_regulatory_registry.py`: replaced the loose "VERIFY or DRAFT" check with explicit checks: DRAFT rules are exactly DR-01 and DR-02; all other rules are VERIFY; ACTIVE rules must equal the allow-list in `config/active_rule_allowlist.json` (empty). Added a test that the draft switches default to off.
- `tests/test_regulatory_prepayment.py`: each rule's status is checked explicitly (DRAFT for DR-01/DR-02, VERIFY otherwise).
- New file `config/active_rule_allowlist.json` (no entries).

## Demo encryption key guidance (task 2)
- `src/security/data_encryption.py`: `demo_key_warning(environ)` returns a warning when `HERON_AUTH_MODE=demo` and `HERON_DATA_KEY` is unset or blank. The app shows it at startup. No key value is read into the message.
- `app_v3_themed.py` `main()`: shows the warning.
- `.env.example`: commented placeholder only (no key). `README.md`: how to set the key in the git-ignored `.env`, and the exact Postgres test command.
- `tests/test_demo_key_warning.py`: 5 tests (warning cases, legacy plaintext read with a key set, using a synthetic key).

## Repo-rate loader (task 3)
- `config/repo_rate.json`: field `as_of` renamed to `effective_date` (value still null; no rate entered). Placeholder only.
- `src/regulatory/rate_and_credit.py`: `load_repo_rate` never raises. Missing file, missing value or effective date, malformed JSON or values, and out-of-range rates (<=0 or >30) set `load_error`. `repo_rate_check` returns VERIFY with a reason for each. Stale date returns VERIFY (STALE_REFERENCE). A valid, current value returns PASS.
- `tests/test_repo_rate_loader.py`: 7 tests (missing file, missing value, missing date, stale, valid, malformed cases, shipped file unset).
- `tests/test_rate_and_credit.py`: field name updated.

## Rate and credit results shown in the report (task 4)
- `src/regulatory/rate_and_credit_display.py` (new): labels "Pending verification" (VERIFY), "Draft rule, not enforced" (DR-01/DR-02, with "(observation only)" when an observation is shown), and "Computed; rule pending verification" (other non-VERIFY results). `summary_line` gives "Rate and credit checks: N pending verification, N draft, 0 firm results." A result is firm only when its rule is ACTIVE; no rule is ACTIVE, so no result is firm.
- `src/reporting/loan_audit_report.py`: `build_loan_report` adds `rate_credit` (defaults to every rule as "not run"), with `rate_credit_rows` and `rate_credit_summary`. `render_markdown` adds a "Rate and credit checks" table. Existing findings and counts are unchanged.
- `src/ui/audit_report_panel.py`: rule-set label corrected (it said "all rules VERIFY").
- Not done: a separate findings-screen table. Rate and credit results appear in the report only.
- `tests/test_rate_credit_display.py`: 10 tests (each status, draft labels, summary format, report content).

## Migration head merge (approved)
- Found two Alembic heads: `74eccc0eddd4` (background jobs and outbox, parent `1b693c0176ef`) and `e5f6a7b8c9d0` (governance tables). `alembic upgrade head` refuses to run with two heads.
- Added `migrations/versions/a9b8c7d6e5f4_merge_background_jobs_and_governance.py`: a merge revision with no DDL and no data change. Single head is now `a9b8c7d6e5f4`.
- `tests/test_ops_endpoints.py`: expected head updated to `a9b8c7d6e5f4`.
- NOT applied to any database. Applying it needs the migrator credentials, which were not used here. The offline check (`alembic heads`) shows one head.

## Rate and credit section on the findings screen (task 1)
- `src/ui/rate_credit_section.py` (new): `section_model()` uses only `rate_and_credit_display` (rows and summary). `render_rate_credit_section()` shows the table (rule, status, label, reason) and the summary line.
- `app_v3_themed.py` findings tab: section added after the reconciliation tab.
- `tests/test_rate_credit_findings_section.py`: 6 tests, identical rows and summary between findings screen and report, "not run" with no inputs, draft and pending labels.

## Browser check of findings and report screens (task 2)
- Ran the app in demo mode on port 8505 (my own instance; stopped afterwards). Signed in as the demo auditor. Read the page text with Playwright; screenshots saved but not inspected by eye.
- Findings tab, no case open: rate and credit section renders; every rule shows its label and "Not run: ..." reason; summary "9 pending verification, 2 draft, 0 firm results."
- Reports tab, facts submitted (synthetic defaults, lender subtype selected): same rows and summary. The facts form has no rate or credit inputs, so results cannot change from "not run" in the app.
- Not done: a visual inspection, a run with rate or credit inputs supplied (no input path exists in the UI).

## Migration graph check and test status (verification round)
- `alembic heads` reports one head: `a9b8c7d6e5f4` (merge of `74eccc0eddd4` and `e5f6a7b8c9d0`). Checked from the revision files; no database connection was used by this check.
- Expected head in `tests/test_ops_endpoints.py` is `a9b8c7d6e5f4`. No other test, README or doc holds the old head as the expected value. Remaining `e5f6a7b8c9d0` mentions are history and table-origin comments in `migrations/env.py`, which are correct.
- Development database revision: reported by the user as `a9b8c7d6e5f4`. Not re-verified in this round (no connection made here).
- Postgres schema test `test_schema_check_on_real_postgres`: PENDING. Needs the isolated test container and the test password; the user will run it per the README.
- Demo permission matrix (`tests/test_api_permission_matrix.py`, 107 cases): ERROR, not a code failure. The stored password for `demo_admin` does not match `docs/demo/DEMO_CREDENTIALS.md`, so demo-login returns 401. Other four demo users match. Open: decide whether to re-sync the admin password (not changed here).
- `data/demo_users.json` was modified at 11:43 on 2026-12-23 by a process not identified in this round. Open: confirm whether it was intentional.

## Firm results gated on the allow-list; findings-screen tests (this round)
- `src/regulatory/rate_and_credit_display.py`: `is_firm()` now also requires the rule id to be in `config/active_rule_allowlist.json` (read via `allowed_active_ids()`; a missing or unreadable file means nothing is firm). `summary_line()` uses the same gate. DR-01 and DR-02 are never firm.
- Existing test `test_firm_only_when_rule_is_active_and_not_draft` failed on the new gate (it assumed an ACTIVE rule is firm). Rewritten to pass the allow-list explicitly. Failure shown before the fix.
- Added tests: allow-list gating, shipped allow-list empty, missing file, DR rules never firm even when allowlisted and ACTIVE.
- `tests/test_rate_credit_findings_section.py`: DR-01/DR-02 render only as "Draft rule, not enforced" (6 draft across 2 rules x 3 statuses, 0 firm); with no inputs all 11 rules show "not run".
- Browser check (own instance on port 8506, stopped afterwards): findings tab, no case open, shows the same labels and summary "9 pending verification, 2 draft, 0 firm results." with "Not run" reasons. With inputs: not checked, because no rate or credit input path exists in the UI.
