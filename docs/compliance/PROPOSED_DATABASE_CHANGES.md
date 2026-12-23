# Proposed database changes (review only, not applied)

**Status:** proposal. Nothing in this document has been run against any database. Each table below
is currently kept in an append-only file in the demo. Moving them into the database needs your approval.

**Rules that apply to all of them**
- Append-only, using the existing `heron_block_change()` trigger, so no UPDATE or DELETE is possible.
- The application role gets SELECT and INSERT only. No change to the existing least-privilege role.
- Borrower identifiers are stored as salted hashes, never as raw values.
- Migrations follow the existing Alembic pattern, each with a guarded downgrade.

## 1. Regulatory rule approvals (`regulatory_rule_approvals`)
Full SQL: `docs/compliance/proposed_migration_regulatory_approvals.sql`.
Replaces editing `config/regulatory_rules.json` to activate a rule. Each approval records the approver,
role, source document, the date the primary text was checked, the decision, previous and new status,
and a rationale of at least 20 characters.

## 2. Consent events (`consent_events`)
| Column | Type | Notes |
|---|---|---|
| event_id | VARCHAR(36) PK | |
| borrower_hash | CHAR(64) | salted SHA-256, never the raw ID |
| purpose | VARCHAR(40) | CHECK in LOAN_AUDIT, DOCUMENT_PROCESSING, MODEL_ASSISTANCE |
| event_type | VARCHAR(20) | CHECK in CONSENT_GRANTED, CONSENT_WITHDRAWN |
| source | TEXT | non-blank for grants |
| notice_version | VARCHAR(40) | required for grants |
| recorded_at | TIMESTAMPTZ | default now() |

Index on (borrower_hash, purpose, recorded_at). Current consent is the latest event per borrower and purpose.

## 3. Notice versions (`notice_versions`)
notice_version PK, text_sha256 CHAR(64), published_on DATE, approved_by VARCHAR(120). The text itself is
stored in the file store, so that the hash can be checked.

## 4. Audit runs (`audit_runs_steps`)
The `audit_runs` table already exists in the raw DDL. This adds one row per step: run_id, step_name,
status (OK or FAILED), attempts (1 or 2), input_sha256, output_summary, error, model_id, started_at,
finished_at. CHECK attempts between 1 and 2. Failed steps are never deleted.

## 5. Draft approvals (`draft_approvals`)
approval_id PK, draft_kind, loan_reference_masked, text_sha256 CHAR(64), approver_user_id, approver_role,
rationale (at least 10 characters), approved_at. Export requires a row whose hash matches the text exactly.

## 6. Saved reports (`saved_reports`)
report_sha256 PK, audit_run_id, loan_reference_masked, generated_at, body JSONB. Body holds only the masked
report. A CHECK requires report_sha256 to be 64 characters.

## Retention
Consent and approval rows are not deleted by the retention job (Step 6). Retention settings for
audit-run steps and saved reports are set in `config/governance.json` and need a business decision on
period before any deletion job runs against the database.

## Decisions needed before any of this is applied
1. Approve the six tables above, or change them.
2. Confirm who holds REGULATORY_APPROVER and REVIEWER roles in production.
3. Confirm retention periods for audit-run steps and saved reports.
4. Confirm the salt for borrower hashes is stored outside the database and rotated under a documented process.
5. Confirm the migration order: approvals first (it gates the rules), then consent, then the rest.
