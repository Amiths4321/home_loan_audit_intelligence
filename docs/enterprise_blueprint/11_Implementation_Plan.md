# 11 – Implementation Plan and Status

**Status (updated):**

| Item | Status |
|---|---|
| Stage 1 – executive KPI logic (`src/analytics/kpis.py`) | **Implemented and tested** (unit tests; no database) |
| Stage 1 – read-only loaders (`src/analytics/loader.py`) | **Implemented and tested against an isolated database** (`tests/test_analytics_loaders_live.py`, 4 pass, including a check that the loader session cannot write). Also run read-only against the application database earlier |
| Stage 1 – executive dashboard screen (`src/ui/exec_dashboard.py`) | **Implemented and wired** as the "Executive overview" section; view tests pass with Streamlit's test runner. Security panel moved to "Identity and security". **Not visually checked in a browser** |
| Stage 1 – navigation restructure to the ten sections | **Implemented** (`src/ui/nav.py`: ten sections in blueprint order with role access, tested in `tests/test_navigation_sections.py`). Tabs now show one per section the role may see. Full app run under Streamlit's test harness for admin, auditor, maker, checker and viewer: 0 exceptions. Risk monitoring and Administration screens added (risk monitoring states that no thresholds are set). **Browser check (headless Chrome, Playwright, `scripts`-free script in the session scratchpad):** all five demo roles sign in, see exactly their sections, and open each one with 0 error panels. Checked without an open case; case-level actions were not exercised in the browser |
| Stage 2 – document intelligence additions | **Complete.** Completeness and confidence bands (`src/documents/intelligence.py`). Confidence and evidence excerpt stored per case, document and field (migrations `b2c3d4e5f6a7`, `c3d4e5f6a7b8`, applied to the demo database). Duplicate-file links recorded per case in `case_duplicate_links` (migration `c3d4e5f6a7b8`); the older global table is left unchanged. App role can read and write all three tables (checked). Tested on the isolated database: 19 Stage 2 tests pass. **Not checked:** the Save buttons in the browser (no scan on the demo case) |
| Stage 3 – maker-checker segregation rule (`src/workflow/segregation.py`) | **Implemented and tested** as pure logic. The database already has constraints that refuse self-review |
| Stage 3 – tasks, SLA, escalation, queue | **Complete** (owner's decision, recorded). Migration `a7c3e91d2b44` applied to the demo database. Service, API and work-queue screen built with case-scope and owner checks, and close action. Maker-checker queue screen (awaiting response / awaiting decision, read-only). Tested on the isolated database (21 API and service tests, 3 queue tests). Browser check of all sections for all five roles: 0 error panels. **Dropped by owner, not done:** browser test of case-level actions; live end-to-end run on the demo database (would leave permanent rows) |
| Stage 4 – risk indicators (`src/risk/engine.py`, `src/risk/store.py`, `src/risk/inputs.py`) | **Implemented; thresholds pending.** Assessments, open alerts and reasoned overrides stored in the existing append-only tables (15 persistence tests pass on the isolated database). Data-mismatch now fed from the extraction table for six comparison fields (5 tests). Risk monitoring screen evaluates the case and lists open alerts. **Open (business decision):** income-discrepancy and obligation-ratio thresholds are not set, so those two report "not configured" |
| Stage 5 – security monitoring (`src/security/monitoring.py`, `src/security/security_events.py`) | **Complete (demo).** Failed sign-in alert: 5 failures within 15 minutes for one user (`config/security_thresholds.json`; owner-supplied demo values, policy confirmation pending), with the alert shown in the Identity and security section. Role changes recorded as audit events by `scripts/change_demo_roles.py`; the command writes the audit event before it changes roles. Security events reviewed with a required reason (migration `d4e5f6a7b8c9`, applied to the demo database; append-only). Route-permission matrix covers the workflow routes (56 pass). Tests: 13 monitoring/alert + 5 live review + 3 role-change. **Not checked:** a real role change on the demo database (not run); alert and review sections in the browser with real events |
| P2 – move data key out of user environment | **Blocked pending approval** (key custody) |
| P3 – least-privilege database role | **Blocked pending approval** (database access) |
| P4 – backup repair and restore test | **Blocked pending approval** (touches backups and data) |
| P5 – re-encrypt plaintext vault | **Blocked pending approval**; not planned |
| P6 – resolve Git merge | Not planned; will not be done without your instruction |

The plan below is unchanged except where the status above says otherwise.

## 1. Starting state (verified 22 December 2026)

| Item | State |
|---|---|
| Git branch | `main`, HEAD `5c5f899 Initial commit` |
| Merge | In progress; 34 unmerged paths; zero conflict markers left in text files (resolved to the local side earlier, not staged) |
| Modified | `app_v3_themed.py`, `requirements-optional.txt`, `config/settings.py` (AA) |
| Untracked | `docs/security/PHASE1_ACL_CHECKPOINT.md`, `docs/enterprise_blueprint/`, `misc.txt` |
| Test suite | 50 test files; not re-run in this planning step |
| Runtime | Streamlit on 8503 (development bypass); Redis and ClamAV containers up; Keycloak container up on internal 8080 only |

## 2. Feature-to-file map

| Module | Feature | Files to change or create | Reuse | New |
|---|---|---|---|---|
| Shell | Navigation with the ten sections | `app_v3_themed.py` (`render_navigation`, `NAV_MENUS`); new `src/ui/nav.py` | Existing sidebar | Section structure, role-based visibility |
| Shell | Shared components (status badge, KPI tile, empty state) | new `src/ui/components.py` | `src/ui/theme.py` | Components |
| Exec | Dashboard foundation | new `src/analytics/kpis.py`, new `src/ui/exec_dashboard.py` | `audit_cases`, `audit_findings`, `audit_events` | Read-only queries with source documented |
| Docs | Document intelligence | `src/documents/extraction.py`, `src/documents/pdf_quality.py`; `app_v3_themed.py` Field Review | Existing extractors, quality verdicts, six-field comparison | Confidence fields; completeness rules per product; API ZIP unpacking |
| Docs | Missing and duplicate | `src/audit_engine/evidence_rules.py` (connect); `pdf_quality.find_duplicate_documents` | Evidence rules; duplicate finder | Wiring to uploads; stored duplicate links (migration) |
| Risk | Configurable rules | new `src/risk/rules.py`, `src/risk/config.py`, `config/risk_rules.yaml` | `rule_engine.py` pattern | Indicator model; thresholds marked "to be approved" |
| Risk | Alerts, overrides, history | new `src/risk/service.py`; new routes in `src/api/risk.py` | Findings service patterns | Alert and override tables (migration) |
| Identity | Access monitoring, login views | `src/reporting/audit_history.py`; new `src/security/monitoring.py` | `audit_events` | Views; no alerting without a channel |
| Identity | Backend enforcement | `src/api/main.py`; `src/security/rbac.py` | Existing `require` checks | Route coverage tests |
| Workflow | Tasks, SLA, escalation | new `src/workflow/tasks.py`, `src/workflow/sla.py`; `src/api/workflow.py` | Findings state machine | Task and transition tables (migration) |
| Workflow | Maker-checker queue | `src/findings/service.py`; `src/api/finding_workflow.py`; UI in `app_v3_themed.py` | Review route | Queue view; maker-equals-checker refusal tests |
| Reports | Management reports | `src/reporting/mis.py`, `exports.py` | MIS | Analytics views |

## 3. Proposed stages

| Stage | Content | Tests | Protected? |
|---|---|---|---|
| 1 | Navigation, shared components, executive dashboard from existing tables | UI helper unit tests; KPI query tests against an isolated database | No (no schema change) |
| 2 | Document intelligence: confidence fields, completeness and duplicate links, evidence references | Unit tests with synthetic fixtures; extraction regression | Schema change needs approval |
| 3 | Workflow tasks, SLA, maker-checker queue, refusal of self-approval | API and state tests; role tests | Schema change needs approval |
| 4 | Risk rules, alerts, overrides with reason | Rule tests (positive and negative); override tests | Schema change needs approval; thresholds need business approval |
| 5 | Identity and security monitoring views; backend enforcement audit | Route-permission matrix tests; login-view tests | No schema change for views |
| 6 | Integration, documentation, blueprint status update | Full test run in isolated database | — |

## 4. Safety constraints for every stage
- Test database: a new isolated database only. Never `heronidp_migrated`.
- Test storage: a new empty folder outside `data\vault`.
- Fixtures: synthetic only. No real documents are uploaded or scanned.
- No change to `.env`, credentials, keys, the Git merge state, or any existing file in `backups/` or `docs/security/`.
- Existing routes and screens are preserved; any removal is documented and approved first.

## 5. Protected operations that need your approval

| # | Operation | Why it is protected | What I would do |
|---|---|---|---|
| P1 | New database tables for stages 2 to 4 (Alembic migration) | Changes schema | Write the migration; run it only against a new test database; present the SQL for review before any run against the application database |
| P2 | Move `HERON_DATA_KEY` out of the user environment | Key custody | Written procedure only; you perform the move |
| P3 | Least-privilege database role for the application | Changes database access | Prepare the role script; you apply it |
| P4 | Repair the scheduled backup and run a restore test | Touches backups and data | Prepare the repaired task definition and a restore plan on an isolated database; you approve the run |
| P5 | Re-encrypt or move plaintext vault files | Touches borrower documents | Not planned in this work; separate approval |
| P6 | Resolve the Git merge or stage files | Repository state | Not planned; I will not do this |

## 6. Known risks to delivery
- The Git merge is open, so diffs for `app_v3_themed.py` and `config/settings.py` are mixed with merge state. Please advise whether to commit the local side before coding.
- `app_v3_themed.py` is about 8,500 lines. Stage 1 changes will be kept to helper modules and a narrow navigation change.
- Streamlit cannot be screenshotted headlessly in this environment, so screenshots need your browser or an approved capture method.
- The live Keycloak sign-in is unverified; the dashboard will keep the development bypass in local runs only and will say so on screen.

## 7. Decisions needed before Stage 1

1. Approve Stage 1 as scoped above (no schema change).
2. Confirm how to treat the open Git merge while coding (proceed on the working tree without staging, as planned).
3. Confirm the risk-threshold owner (for stage 4) and the SLA owner (for stage 3).
4. Approve or defer P1 to P4.

## 8. Outcome after "approved all"

| Item | Result |
|---|---|
| P1 migration (`f1a2b3c4d5e6`) | Written; SQL generated offline; **applied to an isolated PostgreSQL 17 test database** (container `heronidp-test-pg`, port 5436, now stopped). Full chain reaches head; schema tests pass (6); downgrade refuses while rows exist (tested). **Not applied to the application database** |
| P2 key move out of user environment | **Not performed.** Needs named custodians and a secure-store decision; the key value must not be handled by this workflow. A runbook is still needed |
| P3 least-privilege roles | New script `ops/db_roles_enterprise.sql` (passwords as run-time parameters; no owner change; append-only tables not updatable). **Tested on the test database**: runtime role can insert and read audit events, cannot update them, cannot create tables. **Not applied to the application database.** The application still connects as `postgres`; switching needs a `.env` change, which is not made here |
| P4 backup and restore | **Restore test run into a separate test database** from the existing dump: restore completed with no errors; 26 tables restored; row counts match the application database for every table with data. **Scheduled task not repaired**: the encryption key (`HERON_BACKUP_KEY`) is not set, and the repair needs the key decision |
| P5 re-encrypt plaintext vault | Not performed; not planned |
| P6 resolve Git merge | Not performed |

### Tests run
- New unit tests (KPIs, dashboard view, security monitoring, risk engine, segregation): 46 pass.
- Schema tests against the isolated test database: 6 pass.
- Existing full test suite: not run (most tests need a database; running it would create databases on the application server).

### Waiting on you
1. Review `migrations/versions/f1a2b3c4d5e6_enterprise_workflow_risk_duplicates.py` and `ops/db_roles_enterprise.sql`, then confirm whether to apply the migration to the application database.
2. Name the two key custodians and the secure store; then the key move can be documented as a procedure.
3. Confirm the `.env` switch to the new application role, and generate its password yourself.
4. Decide the encryption-key position for backups; then the scheduled backup repair can follow.

## 9. Status update: P0 security items (verified in this session)

| Item | Status | Evidence |
|---|---|---|
| P0.1 Role enforcement on every API route | Complete for tested routes | `tests/test_api_route_permissions.py`, `tests/test_api_demo_authorization.py` (51 pass). Viewer is a read-only role (`VIEWER` in `src/security/rbac.py`). `/ready` is public by design (reports database status only). |
| P0.2 Maker-checker enforcement | Complete for tested paths | `tests/test_findings_maker_checker_live.py` (11 pass). Creator cannot decide on own finding (fixed: now covers RETURN as well as CLOSE and REOPEN in `src/findings/service.py`). Rejection, return and resubmission tested. Runs are rolled back; no demo records changed. |
| P0.3 Vault encryption | Complete for existing files and new writes | Storage facade encrypts on write and decrypts on read (`src/storage/backend.py`, `tests/test_storage_encryption.py`, 6 pass). Eight plaintext files encrypted by `scripts/encrypt_existing_documents.py --apply`; backup in `C:\HeronIDP_Secure_Backups\pre_vault_encryption\20261222T082939Z`. Verified: 0 plaintext left; 18 encrypted files match backup hashes; both readers return originals. API temporary upload folder is removed in a `finally` block. |
| P0.4 HTTPS test failure | Not started | `tests/test_settings_hardening.py::test_production_requires_https_idp` |
| P3 Browser checks | Blocked | Streamlit pages cannot be rendered headlessly in this environment. Needs a visible browser session. |

Known limitations kept visible: viewer API access is read-only; the 19 database-backed tests and two backup tests still need database-creation rights; handwritten salary figures are unreadable; the root `env.py` has a pre-existing syntax error.
