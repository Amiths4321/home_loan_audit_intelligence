# HeronIDP - Production Readiness Final Report
Date: 2026-12-15. Skipped or unexecuted items are marked **NOT VERIFIED**, never PASS.

## A. Executive verdict
**NOT PRODUCTION READY**

The software, schema, migration tooling and container deployment are in good shape and tested (167 tests pass; 14/14 candidate-database checks pass). Go-live is blocked by items that need people or systems outside this repository: Keycloak secret rotation, a real domain and TLS certificate, external penetration and load testing, approved RPO/RTO, and legal/compliance sign-off. After those and the operator cut-over, the verdict can become "PRODUCTION READY AFTER OPERATOR CUTOVER".

## B. Completed remediation
- PostgreSQL only; no SQLite fallback; production settings validator (https Keycloak issuer/JWKS required).
- Versioned Alembic chain to head `c3d41a7e9b10`; `alembic check` clean on a freshly migrated database; production runs no DDL.
- Least-privilege DB roles `heron_migrator` (owner/DDL) and `heron_app` (DML only), SCRAM-SHA-256.
- Audit integrity: immutable history triggers; shared `audit_events`; report-query fix.
- Document security: encryption at rest (Fernet), size/type/content checks, **malware scan module (ClamAV, fail-closed in production)** wired into API and UI uploads.
- Line-aware borrower extraction with negative tests (11) and real-PDF tests (6); ambiguous or flattened text goes to human review.
- Docker: non-root image, one-shot migrate service, healthchecks, `/data` volume, backup service, edge proxy (profile `edge`), ClamAV (profile `scan`).
- Backups: dump + restore drill under least privilege, optional encryption, SHA-256 files, retention; document-object backup with manifest; health probe script.
- Cleanup: backups, `.bak`/patch files, zips, stale folders, 0-byte certs, logs removed.
- Operator documents: `ops/PRODUCTION_RUNBOOK.md` (cut-over and honest rollback semantics), `ops/KEYCLOAK_AND_TLS.md`, `ops/OPERATIONS_PLANS.md`.

## C. Database migration evidence
| Item | Result |
|---|---|
| Candidate database (never-used name) | `heronidp_candidate_20261215b`, built by `scripts/migrate_to_clean_db.py` with `alembic upgrade head` |
| Verification (`scripts/verify_candidate_db.py`, read-only) | **14/14 PASS**: alembic head; `alembic check` no drift; no SQLite index names; PK on every table; constraints validated; FKs 7 = 7; expected indexes; no orphans; every source row present unchanged; 3 archive-only cases imported (audit_cases, case_document_versions, audit_events); referenced files exist; SHA-256 verified for 7 files |
| Source `heronidp_migrated` | unchanged (audit_cases 1, audit_events 20, branches 2, loan_records 1, loan_documents 1, case_document_versions 3) |
| SQLite archive | read-only; SHA-256 prefix `00bdc46ba3b44dde` unchanged across runs |
| Repeat-import protection | script refuses an existing target (exit 2) - tested in `tests/test_clean_migration.py` |
| Notes | Case `fd53fab1` exists in both archive and PostgreSQL with different attributes; the live PostgreSQL version was kept. Stored file paths are absolute Windows paths - must be re-mapped for container storage (NOT VERIFIED in containers). |
| Cut-over | **Not performed.** `.env` still points at `heronidp_migrated`; the operator switches it per runbook section 4. |
Disposable intermediates `heronidp_clean` and `heronidp_candidate_20261215` were left on the local server; drop them when convenient.

## D. Security evidence
- SCRAM-SHA-256 (container deployment, real password-authenticated connections over the compose network): wrong password rejected; no password rejected; superuser without password rejected; correct password connects as `heron_app`. PASS.
- `heron_app` cannot CREATE TABLE or DROP TABLE; can INSERT audit events; UPDATE/DELETE of history raises "History records cannot be changed". PASS.
- Local Windows PostgreSQL still uses `trust` on loopback (system `pg_hba.conf` not edited); procedure documented. **NOT VERIFIED / NOT APPLIED**.
- Malware scanning: 6 tests with a fake clamd (clean, infected, unreachable, unconfigured, garbage reply, dev skip). A real ClamAV/EICAR scan is **NOT VERIFIED**.
- Secret scan: only placeholders in tracked/templated files; real `.env` and `.streamlit/secrets.toml` are gitignored and dockerignored; Keycloak export holds masked secrets. The old values were rotated before this scan, so a search for them specifically was not possible.
- Keycloak client secret rotation: **NOT DONE (needs Keycloak admin)**. App DB password, `SECRET_KEY`, cookie secret were rotated earlier.
- Real Keycloak login against a production realm: **NOT VERIFIED**. `pip-audit`: **NOT VERIFIED** locally (network SSL failure); runs in CI.

## E. PDF extraction results
Real sample documents (decrypted in memory), plus synthetic reportlab PDFs in tests.
| Field | Sanction letter | Agreement | Schedule | Cross-document |
|---|---|---|---|---|
| Borrower / co-borrower | Aarav Mehta / Nisha Mehta (p1, 0.90) | same | same | Consistent |
| Loan amount | INR 6,000,000 | INR 6,000,000 | INR 6,000,000 (via "opening principal") | Consistent |
| Interest rate | 8.50% | 8.50% | - | Consistent |
| Tenure | 240 months | 240 months | - | Consistent |
| EMI | INR 52,069 | INR 52,069 | - | Consistent |
Negative cases (lender, signatory, witness, adjacent column, legal clause, conflicting or missing names, contradictory capacity, flattened text) are covered by `tests/test_name_extraction_negative.py` - PASS. Accuracy on a larger or scanned corpus is **NOT VERIFIED** (only 3 real documents available).

## F. Infrastructure and operations
| Area | Status |
|---|---|
| Compose stack (postgres 17, redis, migrate, api, worker, ui) | Ran: migrate OK, `/ready` 200, api and ui healthy |
| Backup + restore drill under least privilege | PASS: "backup ok" then "restore check ok: 25 tables" |
| Backup encryption + sha256 + retention | PASS (local run with a generated key); automated scheduling **NOT CONFIGURED** |
| Document-object backup + manifest + tamper detection | PASS (unit tests) |
| Reverse proxy (`Caddyfile.production`) | Config parses; serving with a real certificate **NOT VERIFIED** |
| Monitoring probe / alert rules | Probe tested; alerting system **NOT CONFIGURED** |
| ClamAV service | Defined in compose (profile `scan`); not started here - **NOT VERIFIED** |
| RPO/RTO | Worksheet provided; values **not approved** |
| Penetration test, load test | Plans written; **NOT EXECUTED** |
| Compliance evidence pack | Technical evidence listed; **sign-off not obtained** |

## G. Remaining blockers
- **Software:** map stored absolute file paths for container storage; real-corpus extraction accuracy; no WAL/PITR.
- **Infrastructure:** production domain, TLS certificate, production database host, ClamAV running, monitoring/alerting and backup scheduling, off-site encrypted backup storage.
- **Administrator:** rotate the Keycloak client secret; configure the production realm per `ops/KEYCLOAK_AND_TLS.md`; apply SCRAM on any non-container PostgreSQL; back up `HERON_DATA_KEY` and `HERON_BACKUP_KEY` separately.
- **External security testing:** penetration test and load test.
- **Legal/compliance:** regulatory mapping, retention periods, DPIA, approval of RPO/RTO.

## H. Final cut-over instructions
Follow `ops/PRODUCTION_RUNBOOK.md` section 4: back up and verify the source; stop services; re-run `verify_candidate_db.py` and require 14/14; switch `DATABASE_URL` to the candidate under the `heron_app` role; start the API, check `/ready` and `alembic check`; start worker and UI; test one real login and one existing case. The first write is the point of no return; rolling back after that loses the new writes unless reconciled. Do not cut over until the blockers in G are cleared.

## Update 2026-12-15 (gap closure)
See `ops/GAP_REGISTER.md`. Added: PDF quality module, party extraction/reconciliation, findings record model, loan calculation engine, audit dashboard + export, `/health/live`, `/health/ready`, `/metrics`, JSON logging + ELK profile, document-version comparison and immutable version history (revision `d7a2f4c18e55`).
**Schema head is now `d7a2f4c18e55`.** The candidate database `heronidp_candidate_20261215b` is at `c3d41a7e9b10` and must be upgraded (`alembic upgrade head`, additive) before cut-over; `verify_candidate_db.py` will report "not at head" until then. Verdict is unchanged: **NOT PRODUCTION READY**.

## Test summary
Earlier full suite: 167 passed. Latest full suite (2026-12-15, stub Redis because Docker/Redis was unavailable): 290 passed, 1 failed (`test_ready_fails_when_storage_down_or_broker_unreachable`, an artefact of the stub Redis answering ping; it passes alone without the stub), 0 skipped. Compose backup/restore drill: PASS. Candidate DB: 14/14.
