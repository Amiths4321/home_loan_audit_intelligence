# 02 – Current System Assessment

**Basis:** repository inspection (read-only), plus the runtime checks recorded in this document. Nothing was changed.
**Classification key:** Verified (runtime) · Implemented, not verified · Partial · Not implemented · External.

## 1. Architecture as found

| Layer | Component | Location | Classification |
|---|---|---|---|
| UI | Streamlit case workspace | `app_v3_themed.py` (about 8,500 lines) | Implemented; runtime verified in a development-mode run only |
| API | FastAPI service | `src/api/main.py` | Implemented, not verified at runtime (not running) |
| API | Findings routes | `src/api/finding_workflow.py` | Implemented, not verified at runtime |
| API | Health and metrics | `src/api/ops_endpoints.py` | Implemented, not verified at runtime |
| Data | PostgreSQL, SQLAlchemy, Alembic | `src/db/`, `migrations/` | Verified (read-only) on the application database |
| Storage | Document vault, encryption | `src/storage/backend.py`, `src/security/document_crypto.py` | Implemented; vault contains mixed encrypted and plaintext files |
| Background | Celery, OCR task | `src/workers/celery_app.py`, `src/workers/tasks.py` | Implemented, not run |
| Background | Outbox publisher | `src/workers/outbox_publisher.py` | Implemented; no production caller |
| Identity | Keycloak OIDC, RBAC | `src/security/auth.py`, `src/security/rbac.py` | Implemented, not verified against live Keycloak |
| Malware | ClamAV client | `src/security/malware_scan.py` | Implemented; container reported healthy when running |
| AI | Ask Heron AI, explainer | `src/llm/audit_explainer.py`, `src/rag/` | Partial; not verified end to end |

## 2. Capability assessment

| # | Capability | Evidence | Classification |
|---|---|---|---|
| 1 | Upload (API) | `POST /api/v1/loans/{loan_id}/documents`; `LoanDocument` | Implemented, not verified |
| 2 | Upload (dashboard) | `scan_upload()`, `scan_uploaded_zip()` in `app_v3_themed.py` | Implemented, not verified |
| 3 | ZIP validation | `validate_zip()` in `heron_hardening.py`; unit tests | Implemented (unit tests; not re-run here) |
| 4 | Quarantine and hashing (API) | `src/api/main.py`; `QUARANTINED` status; SHA-256 recorded | Implemented, not verified |
| 5 | Malware scan (API) | `malware_scan.scan_file`; fails closed when scanner unavailable | Implemented, not verified |
| 6 | Malware scan (dashboard) | `_protect_upload()`; ZIP entries not confirmed to pass through it | Partial |
| 7 | Supported types | `SUPPORTED_DOCUMENTS` = PDF, DOCX, TXT, XLSX, CSV, plus images | Implemented; parsing not verified on real files |
| 8 | Text extraction | PyMuPDF in `src/documents/extraction.py` | Implemented, not verified |
| 9 | OCR | Tesseract in `src/document_processing/ocr_extractor.py` | Partial; accuracy not measured; no handwriting |
| 10 | Page quality | `src/documents/pdf_quality.py` `assess_pdf()` | Implemented, not verified |
| 11 | Classification | `classify_document_text()` in `extraction.py` | Partial; accuracy not measured |
| 12 | Field extraction | `extract_core_loan_fields`, sanction, agreement, repayment extractors | Partial |
| 13 | Field review and corrections | Field Review tab; `extraction_corrections`, `field_reviews` | Implemented, not verified |
| 14 | Cross-document comparison | `compute_cross_document_findings()` (`app_v3_themed.py:2062`); six fields | Implemented, not verified; salary not included |
| 15 | Duplicate detection | `find_duplicate_documents()` in `pdf_quality.py`; `REJECTED_DUPLICATE` in API; `src/folder_scan/discovery.py` | Partial |
| 16 | Missing-document rules | `EVD-PRE-001..004`, `EVD-POST-001..003` in `evidence_rules.py`; called only from tests | Not connected to uploads |
| 17 | Loan rules | `src/audit_engine/rule_engine.py` (`PRE-001..009`, `POST-001..004`); LTV and FOIR in `loan_calc.py` | Implemented; not connected to uploaded documents |
| 18 | Bank-account reconciliation | `src/verification/document_reconciliation.py` | Partial; needs bank-supplied mapping |
| 19 | Findings lifecycle | `src/findings/service.py`, `state_machine.py`, `integrity.py`; routes for create, triage, resubmit, evidence, supersede, respond, review, history, integrity | Implemented, not verified |
| 20 | Maker-checker | Findings review route and state machine | Implemented; role enforcement not verified |
| 21 | Roles and permissions | `src/security/rbac.py` | Implemented in code; runtime enforcement not verified |
| 22 | Audit trail | `audit_logger.py`, `audit_chain.py`, `audit_history.py`; `audit_events` table | Implemented; integrity check not run |
| 23 | Failed-login reporting | Query in `src/reporting/audit_history.py` | Partial; no alerting |
| 24 | Encryption | AES-256-GCM (`document_crypto.py`); Fernet (`data_encryption.py`, `db_backup.py`) | Implemented; key custody not in place |
| 25 | Reports and exports | `src/reporting/mis.py`, `exports.py` | Partial; exports not verified |
| 26 | Monitoring | `src/monitoring/inventory.py`, `ops_endpoints.py` | Partial |
| 27 | Backup and restore | `scripts/db_backup.py`, `backup_documents.py`, `db_restore_check.py` | Implemented; scheduled task broken; no restore verified |
| 28 | Tests | 50 test files in `tests/`; earlier reports cite 167 and 290 passing | Implemented; **not re-run for this assessment** |
| 29 | Risk scoring, early warning | None | Not implemented |
| 30 | Workflow tasks, SLA, escalation, reminders | None | Not implemented |
| 31 | Executive dashboard | Case tabs and MIS reports only | Not implemented |
| 32 | Security monitoring and incident dashboard | None beyond audit data | Not implemented |
| 33 | Access review and certification | None | Not implemented |
| 34 | Notifications | None | External (needs a channel) |

## 3. Rechecked security and operational findings

Rechecked read-only on the date of this assessment (2026-12-22):

| Item | Current state | Status |
|---|---|---|
| Database access | Application connects as `postgres` superuser | Open. Least-privilege role in `ops/db_roles.sql` not in use |
| `HERON_DATA_KEY` | Set in the **user** environment, not Machine; plain text | Open (P0). Not moved to a secure store |
| Key escrow | None established | Open |
| Backup task | `HeronIDP_PostgreSQL_Backup` Ready; action points to `C:\HeronIDP\scripts\backup_heronidp.ps1`, which does not exist | Open (broken) |
| Restore | No database or vault restore verified | Open |
| Backup encryption | Only dump on disk is unencrypted; `HERON_BACKUP_KEY` not set | Open |
| Vault content | Mixed plaintext and encrypted objects | Open |
| Sandbox access to project root | Explicit `CodexSandboxUsers` entry removed; inherited read via the Desktop entry remains | Partly closed |
| Unresolved SIDs | Two unresolved SIDs with Modify on the project; explicit write and delete on `.agents` | Open; not resolved |
| Service account `svc-heronidp` | Exists; no folder permissions granted | Open; rights not verified |
| Git state | Merge in progress; 34 unmerged paths; nothing committed | Open |
| Keycloak sign-in | Code present; local runs used a development bypass; live Keycloak not reached | Not verified |
| Production TLS | Local certificate only | Not in place |

## 4. What is genuinely strong

- Clear separation of validation, scanning, quarantine and registration in the API path.
- Encryption design for documents (AES-256-GCM, authenticated) is sound on paper.
- Findings model has a state machine, history and an integrity mechanism.
- Audit design is append-only in intent, with hash-chaining code.
- Backup scripts include verification and a restore-check script, which is the right shape.

## 5. Principal gaps (summary)

1. Operational evidence: the core workflow has not been run end to end on a test set.
2. Enforcement: backend-enforced RBAC, scope and maker-checker separation are not proven.
3. Data protection: key custody, vault consistency and database privilege.
4. Recovery: no proven backup and restore.
5. Coverage: automated rules do not yet read uploaded documents beyond six fields.
6. Enterprise features: workflow tasks, risk engine, dashboards and security monitoring do not exist.

## 6. Assumptions and unknowns

- The test suite still passes on the current code. Not re-run.
- Keycloak configuration matches `auth.py` expectations. Not verified.
- ClamAV scanning of real files works as coded. Not verified.
- OCR accuracy is acceptable for the document types. Not measured.
