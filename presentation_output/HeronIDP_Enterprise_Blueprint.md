# HeronIDP – Enterprise Loan Intelligence and Audit Platform: Blueprint

**Status:** planning document. Nothing in this document has been implemented. Application code, database, configuration, Docker and Git state were not changed to produce it.

**Verification levels used:**
- **Verified (code):** the implementation was read in the repository and the path is cited.
- **Verified (runtime):** exercised in this environment. Limited to what is stated below.
- **Not verified:** present in code, but not run or confirmed.
- **Not implemented:** no code found.
- **External:** needs a system outside this repository.

---

## Part 1: Current system, as found in the repository

### 1.1 Architecture

| Layer | Component | Location | Level |
|---|---|---|---|
| UI | Streamlit case workspace (about 8,500 lines) | `app_v3_themed.py` | Verified (code); runtime verified in a development-mode run |
| API | FastAPI service | `src/api/main.py` | Verified (code); runtime not verified |
| API | Findings workflow routes | `src/api/finding_workflow.py` | Verified (code); runtime not verified |
| API | Health and metrics | `src/api/ops_endpoints.py`, `src/api/health.py` | Verified (code); runtime not verified |
| Data | PostgreSQL, SQLAlchemy models | `src/db/models.py`, `src/db/session.py`, `migrations/` | Verified (code); schema verified read-only on the application database |
| Storage | Encrypted vault and object store | `src/storage/backend.py`, `src/security/document_crypto.py` | Verified (code); mixed encrypted and plaintext content in the existing vault |
| Background | Celery app, OCR task, outbox publisher | `src/workers/celery_app.py`, `src/workers/tasks.py`, `src/workers/outbox_publisher.py` | Verified (code); not run. The outbox publisher has no production caller |
| Identity | Keycloak OIDC and RBAC | `src/security/auth.py`, `src/security/rbac.py` | Verified (code); not verified against a live Keycloak. Local runs used a development bypass |
| Malware | ClamAV client | `src/security/malware_scan.py` | Verified (code); ClamAV container healthy when running |
| AI | Ask Heron AI, audit explainer | `src/llm/audit_explainer.py`, `src/rag/` | Partially implemented; not verified end to end |

### 1.2 Capability classification

| # | Capability | Key evidence (file / function / table / route) | Classification |
|---|---|---|---|
| 1 | Document upload, API | `POST /api/v1/loans/{loan_id}/documents` in `src/api/main.py`; `LoanDocument` table | Implemented but not verified (runtime) |
| 2 | Document upload, dashboard | `scan_upload()`, `scan_uploaded_zip()` in `app_v3_themed.py` | Implemented but not verified (runtime) |
| 3 | ZIP validation | `hh.validate_zip()` in `heron_hardening.py`; `tests/test_heron_hardening.py` | Implemented (unit tests exist; not re-run in this review) |
| 4 | Quarantine and malware scan, API | `src/api/main.py` (quarantine key, `malware_scan.scan_file`) | Implemented but not verified (runtime) |
| 5 | Malware scan, dashboard single-file path | `_protect_upload()` in `app_v3_themed.py` | Implemented but not verified (runtime); ZIP entries not confirmed to pass through it |
| 6 | Supported types | `SUPPORTED_DOCUMENTS = {.pdf, .docx, .txt, .xlsx, .csv}` plus images (`app_v3_themed.py:245`) | Implemented (code); DOCX/XLSX parsing present in `src/documents/extraction.py` but not verified on real files |
| 7 | PDF text extraction | PyMuPDF in `src/documents/extraction.py` (`extract_document_text`) | Implemented but not verified |
| 8 | OCR | Tesseract, `src/document_processing/ocr_extractor.py` | Partially implemented; accuracy not verified; handwriting not supported |
| 9 | Page quality assessment | `src/documents/pdf_quality.py` (`assess_pdf`: READABLE, NEEDS_OCR, PARTIAL, UNREADABLE) | Implemented but not verified |
| 10 | Document classification | `classify_document_text()` in `src/documents/extraction.py` | Partially implemented; accuracy not verified |
| 11 | Field extraction (core and type-specific) | `extract_core_loan_fields`, `extract_sanction_letter_fields`, `extract_agreement_fields`, `extract_repayment_schedule_fields` | Partially implemented |
| 12 | Field review and corrections | Field Review tab; `extraction_corrections`, `field_reviews` tables | Implemented but not verified (runtime) |
| 13 | Cross-document comparison (six fields) | `compute_cross_document_findings()` in `app_v3_themed.py:2062` | Implemented but not verified (runtime); covers borrower, co-borrower, loan amount, rate, tenure, EMI only |
| 14 | Duplicate documents | `find_duplicate_documents()` in `src/documents/pdf_quality.py`; `REJECTED_DUPLICATE` in `src/api/main.py`; `src/folder_scan/discovery.py` | Partially implemented; not verified in use |
| 15 | Missing documents | Evidence rules `EVD-PRE-001` to `004`, `EVD-POST-001` to `003` in `src/audit_engine/evidence_rules.py`; called only from tests | Not connected to uploads |
| 16 | Structured loan rules | `src/audit_engine/rule_engine.py` (`PRE-001` to `009`, `POST-001` to `004`) operating on loan rows; LTV, FOIR in `loan_calc.py` | Implemented but not connected to uploaded documents in the current dashboard |
| 17 | Reconciliation (bank account mapping) | `src/verification/document_reconciliation.py` | Partially implemented; needs a bank-supplied account mapping |
| 18 | Findings lifecycle | `src/findings/service.py`, `state_machine.py`, `review_store.py`, `integrity.py`; routes create, triage, resubmit, evidence, supersede, responses, review, history, integrity | Implemented but not verified (runtime) |
| 19 | Maker-checker | Findings review route and state machine | Implemented but not verified; role enforcement not verified |
| 20 | Permissions | `src/security/rbac.py` (roles, org levels, permissions) | Implemented in code; enforcement at runtime not verified |
| 21 | Authentication | `src/security/auth.py` (bearer token validation) | Implemented in code; not verified against Keycloak; development bypass used locally |
| 22 | Audit trail | `src/security/audit_logger.py`, `audit_chain.py`, `src/reporting/audit_history.py`; `audit_events` table (22 rows in the application database) | Implemented but not verified (integrity check not run) |
| 23 | Failed-login reporting | Query in `src/reporting/audit_history.py` | Partially implemented; no alerting found |
| 24 | Encryption | AES-256-GCM in `document_crypto.py`; Fernet in `data_encryption.py` and `db_backup.py` | Implemented; key management not in place (key in user environment, no escrow) |
| 25 | Reports and exports | `src/reporting/mis.py`, `exports.py`, `report_generator.py` | Partially implemented; exports not verified |
| 26 | Monitoring | `src/monitoring/inventory.py`, `ops_endpoints.py` | Partially implemented; no monitoring data pipeline in operation |
| 27 | Backup and restore | `scripts/db_backup.py`, `backup_documents.py`, `db_restore_check.py` | Implemented in code; scheduled task broken; no restore verified in this environment |
| 28 | Tests | 50 test files under `tests/`; earlier reports cite 167 and 290 passing tests | Implemented (not re-run in this review) |
| 29 | Logging | `src/logging_setup.py` | Partially implemented; not reviewed in depth |
| 30 | Executive dashboard | None beyond case tabs and MIS reports | Not implemented |
| 31 | Risk scoring and early warning | None | Not implemented |
| 32 | Security incident monitoring, session management | None found | Not implemented |
| 33 | SLA tracking, task assignment, escalation | None found | Not implemented |

### 1.3 Existing security and operational gaps

1. **Repository state:** a Git merge is in progress with 34 unresolved paths. Nothing is committed.
2. **Database access:** the application connects as the `postgres` superuser. A least-privilege role exists in `ops/db_roles.sql` but is not in use.
3. **Keys:** `HERON_DATA_KEY` is held in the Windows user environment in plain text. No escrow yet.
4. **Vault:** a mix of encrypted and plaintext documents.
5. **Backups:** the scheduled task points at a missing script. The only database dump is unencrypted and has not been restored.
6. **Access:** a sandbox group had write access to the project. Its root entry is removed; read access through the Desktop remains.
7. **Authentication:** Keycloak sign-in not verified; local runs used a development bypass.
8. **Test evidence:** the test suite was not re-run for this review.

---

## Part 2: Five enterprise modules

Each module reuses the existing services. None requires a separate application.

### Module 1: Enterprise Document Intelligence

**Purpose:** turn a loan file into classified, extracted, cross-checked evidence, with a human making every decision.

| Capability | Current state | Gap / requirement |
|---|---|---|
| Multi-format ingestion (PDF, DOCX, XLSX, CSV, TXT, images) | Implemented (code) | Verify each format on real files |
| ZIP package processing | Dashboard: yes; API: stored as one file | API must unpack through the same validator, with each entry quarantined |
| Scanned PDF and image OCR | Partial (Tesseract) | Accuracy measurement; handwriting not supported |
| Document classification | Partial | Confidence score per document; human confirmation below threshold |
| Field-level confidence | Not implemented as a stored value | Store confidence per field; show it in Field Review |
| Cross-document verification | Six fields | Extend to salary and other fields, with approved field list |
| Completeness and missing-document checks | Evidence rules not wired | Wire to uploads; define per-product checklist |
| Duplicate detection | Partial (SHA-256, PDF page duplicates) | Store duplicate links; show in case |
| Handwriting, red-ink and correction review | Not implemented | Requires a separate capability or human review; see §2.1.1 |
| Evidence reference for each finding | Partial (source page and evidence text in findings) | Make mandatory for every automated finding |
| Human verification of low-confidence extraction | Field Review exists | Route low-confidence fields to a verification queue |
| Document version history | `case_document_versions` table | Show in UI; verify |
| Document-level audit trail | Audit events exist | Record each view, download and correction against the document |

#### 2.1.1 Handwriting and annotations

Handwriting and red-ink review is **not implemented**. Treat it as a human-review task. The system should flag a page for review when it has low OCR readability (existing `pdf_quality` verdicts) and record the reviewer's decision. Automatic handwriting recognition would need a separate evaluation, a validated test set, and approval before use.

#### 2.1.2 Document types

| Document | Expected evidence | Current support |
|---|---|---|
| Loan application | Application form | Classification present |
| PAN and identity | PAN and identity proof (KYC) | Not verified; identifiers must be masked in the UI |
| Aadhaar or other permitted KYC | Only the permitted form | Requires a policy decision on what may be stored |
| Salary slips | Income evidence | Not in the six-field comparison |
| Bank statements | Salary credits | Not in the rules |
| Form 16 and ITR | Tax income evidence | Not in the rules |
| Employment verification | Employer confirmation | Partial (classification) |
| Property valuation | Valuation report | Evidence rule `EVD-PRE-003` (not wired) |
| Legal verification | Legal opinion | Evidence rule `EVD-PRE-002` (not wired) |
| Technical inspection | Inspection report | Not in rules |
| Sanction letter | Sanction terms | Field extractor present |
| Loan agreement | Agreed terms | Field extractor present |

Identity and account identifiers must be masked wherever they appear, and must never be displayed in full in a screen, export or report.

**Automated detection vs human verification:** every automated result carries a status of *detected*, and only a reviewer can set *verified*. The system must never mark a document as verified on its own.

### Module 2: Loan Risk and Early Warning System

**Principle:** a transparent, rule-based risk engine that supports review. It does not approve or reject loans, and it is not an opaque AI scoring model.

**Thresholds:** every numeric threshold below is a **configurable placeholder**. Values are to be set and approved by the bank's risk team. None is assumed here.

| Indicator | Required input | Business logic (summary) | Severity | Evidence required | Alert trigger | Human review |
|---|---|---|---|---|---|---|
| Income inconsistency | Income from application and salary slips | Difference between declared and documented income beyond threshold | High | Both source pages | Threshold `[to be set]` | Required |
| Salary discrepancy | Salary slips and bank credits | Credits vs stated salary beyond threshold | High | Statement page and slip | Threshold `[to be set]` | Required |
| Bank statement anomaly | Statement transactions | Unexplained gaps or irregular credits (rule to be defined) | Medium | Statement page | Rule `[to be defined]` | Required |
| EMI affordability | Income, existing EMI, proposed EMI | FOIR against a bank limit | High | Calculation inputs | FOIR above `[bank limit]` | Required |
| Loan amount and tenure consistency | Sanction and agreement | Values match across documents | High | Both documents | Any mismatch | Required |
| Missing or expired documents | Checklist and document dates | Required item absent or outside validity | High | Checklist row | Absent or expired `[validity period to be set]` | Required |
| Employment exception | Employment verification | Verification not received or not confirmed | High | Verification page | Not confirmed | Required |
| Valuation and legal exception | Valuation and legal documents | Missing, unsigned or outside validity | High | Document page | Missing or invalid | Required |
| Policy deviation | Policy table (configurable) | Loan terms outside policy | Critical | Policy reference and terms | Outside `[policy]` | Required with reason |
| High-risk audit finding | Findings | Any finding with severity High or Critical | Critical | Finding evidence | Severity | Required |

**Required features:** configurable thresholds with an approval record; early-warning alerts; risk history and trend analysis; reviewer override that **requires a written reason** and is logged; explanation and evidence for every alert.

**Constraints:** the engine records and explains. A reviewer decides. No lending decision is taken automatically.

### Module 3: Identity and Security Monitoring

**Current base:** RBAC in `rbac.py`, bearer-token checks in `auth.py`, audit events, and a failed-login query in `audit_history.py`. Live Keycloak behaviour is not verified.

| Capability | Current state | Requirement |
|---|---|---|
| Secure authentication | Keycloak OIDC code present; not verified live | Verify against Keycloak; remove the development bypass from any shared environment |
| RBAC | Implemented in code | Enforce in the API for every route, not only the UI |
| User and group management | Keycloak | Managed in Keycloak; the app reads claims only |
| Maker-checker segregation | Findings state machine | Backend must reject a checker who is the maker of the same item |
| Privileged user monitoring | Not implemented | Track administrator actions |
| Login history and failed-login alerts | Query only | Store login events; alert on threshold `[to be set]` |
| Suspicious access monitoring | Not implemented | Rules: unusual volume of document access, off-hours access |
| Session management | Not verified | Idle timeout, revocation (a logout deny-list exists in `auth.py`; verify) |
| Document access and download history | Partial | Record every view and download with user and time |
| Export activity | Partial | Record every export |
| Administrative activity log | Audit events | Separate view for administrators |
| Security incident dashboard | Not implemented | Build on audit events |
| Access review and certification | Not implemented | Periodic report of users, roles and organisations; reviewer sign-off |

**Enforced in the backend, not only the UI:**
- Every API route checks authentication and the role's permission.
- Loan and branch scope is checked on every read and write.
- Maker-checker separation is checked on approval.
- Document download is authorised per document.
- Exports are authorised and logged.
- Overrides require a reason and are logged.
- Audit records cannot be changed through the application.

A button hidden in the Streamlit interface is not a control.

### Module 4: Loan Operations Workflow Automation

**Current base:** findings state machine and history. No task assignment, SLA, escalation or reminders are implemented.

| Stage | Owner | Current state | Requirement |
|---|---|---|---|
| File intake | Branch maker | Partial | Create case from upload, with branch and product |
| Document collection | Branch maker | Partial | Checklist per product, with outstanding items |
| Document verification | Auditor | Partial | Field review and confirmation |
| Audit review | Auditor | Partial | Findings raised |
| Risk assessment | Auditor | Not implemented | Module 2 output |
| Finding assignment | Supervisor | Not implemented | Assign owner and due date |
| Maker response | Maker | Implemented in code | Response with evidence |
| Checker approval | Checker | Implemented in code | Approve or return, with reason |
| Escalation | System | Not implemented | Rule-based, configurable |
| Rework and resubmission | Maker | Implemented in code | Resubmit with history |
| SLA monitoring | System | Not implemented | Due dates per stage (values to be set by the bank) |
| Reminders | System | Not implemented | Requires a notification channel (external) |
| Reassignment | Supervisor | Not implemented | Reassign with reason |
| Closure and archival | Checker | Not implemented | Closure rules and retention period (to be decided) |
| Complete history | System | Partial | Every transition timestamped and attributed |

**Configurable:** stages, owners, permissions per stage, escalation rules, approval reasons, SLA durations.

**Backend-enforced:** the approval endpoint must verify the caller's role, scope, and that the caller is not the maker. Frontend state alone is not an approval.

### Module 5: Executive Audit Intelligence Dashboard

Every metric needs a stated source and calculation. Operational and credit-risk indicators are shown on separate pages.

**Operational KPIs**

| Metric | Source | Calculation | Current state |
|---|---|---|---|
| Loan files processed | `loan_records`, `audit_cases` | Count of cases in period | Data model exists; no dashboard |
| Pending files | `audit_cases` status | Count not closed | Not implemented as a metric |
| Completed audits | `audit_cases` status | Count closed in period | Not implemented |
| Average turnaround | Case timestamps | Closed minus opened, mean | Timestamps not verified |
| SLA breaches | Due dates and state | Count past due | Not implemented |
| Pending maker-checker queue | Findings state | Count awaiting response or review | Not implemented as a view |
| Branch and product performance | Case branch and product | Counts and turnaround per group | Not implemented |
| Monthly trend | Case dates | Counts per month | Not implemented |
| Operational bottlenecks | Stage durations | Time spent per stage | Not implemented |
| User activity | `audit_events` | Count per user | Partially available in audit trail |

**Credit-risk indicators**

| Metric | Source | Calculation | Current state |
|---|---|---|---|
| Critical and high findings | Findings | Count by severity | Severity exists; no dashboard |
| Risk distribution | Module 2 output | Count per risk band | Not implemented |
| Document deficiency trend | Findings by document type | Count per type per month | Not implemented |
| Repeat exceptions | Findings by rule and branch | Same rule across cases | Not implemented |

**Security events:** failed logins and administrative actions, from Module 3.

**Reports:** downloadable management reports; exports must be authorised and logged, and must mask identifiers.

---

## Part 3: Enterprise architecture

### 3.1 Principle

One shared platform with shared services, rather than five separate applications:

- Shared authentication and RBAC.
- Shared document store and processing pipeline.
- Shared findings and workflow engine.
- Shared audit trail.
- Shared reporting.

Each module is a set of screens and rules on top of these services.

### 3.2 Component reuse

| Component | Decision | Note |
|---|---|---|
| Streamlit frontend | Reuse for internal users | Acceptable for internal audit tools; limits on custom UX and scale. Alternatives considered below |
| FastAPI backend | Reuse and extend | Becomes the enforcement point for all permissions |
| PostgreSQL | Reuse | Add a least-privilege role; add views for reporting |
| Document vault | Reuse with redesign | Encrypt all content; separate key custody |
| OCR and extraction | Reuse | Add confidence scoring; keep human review |
| Celery and Redis | Reuse, run and verify | Currently not run; required for scale |
| ClamAV | Reuse | Required on every upload path |
| Keycloak | Reuse | Verify; enforce roles in the API |
| Ollama / Ask Heron AI | Reuse, optional | Use only for explanation, never for decisions |
| Audit chain | Reuse | Verify integrity regularly |
| Reporting | Reuse and extend | Add analytics views |
| Risk engine | New development | Rule-based, configurable |
| Workflow tasks, SLA, escalation | New development | Required for Module 4 |
| Executive dashboard | New development | Required for Module 5 |
| Security monitoring | New development | Builds on audit events |
| External banking integrations | External | Core banking, KYC providers, bureau data: not in the repository |

**Frontend alternatives:** a separate web frontend (for example React) would give better control of layout and access, at the cost of a second codebase and more testing. Recommendation: keep Streamlit for the internal audit workspace now, and consider a separate frontend only if the executive dashboard needs more than Streamlit can provide.

### 3.3 High-level architecture

```mermaid
flowchart LR
  subgraph Users
    MK[Maker]
    CK[Checker]
    AU[Auditor]
    EX[Executive]
    AD[Administrator]
  end
  subgraph Frontend
    UI[Streamlit workspace<br/>and executive dashboard]
  end
  subgraph Backend
    API[FastAPI<br/>enforces authN, RBAC, scope]
    WF[Workflow and findings]
    DI[Document intelligence]
    RK[Risk engine]
    SEC[Security monitoring]
    RPT[Reporting and analytics]
  end
  subgraph Services
    Q[Celery + Redis]
    OCR[OCR: PyMuPDF, Tesseract]
    AV[ClamAV]
    LLM[Ollama - optional explanations]
  end
  subgraph Data
    PG[(PostgreSQL)]
    VAULT[(Encrypted vault)]
    AUD[(Audit chain)]
  end
  KC[Keycloak]
  EXT[External: core banking, KYC, bureau]:::ext

  MK --> UI
  CK --> UI
  AU --> UI
  EX --> UI
  AD --> UI
  UI --> API
  API --> KC
  API --> WF
  API --> DI
  API --> RK
  API --> SEC
  API --> RPT
  DI --> Q
  Q --> OCR
  DI --> AV
  DI --> VAULT
  WF --> PG
  RK --> PG
  SEC --> AUD
  RPT --> PG
  API --> AUD
  LLM -.-> UI
  EXT -.-> API
  classDef ext stroke-dasharray: 4 3
```

### 3.4 Module interaction

```mermaid
flowchart TD
  D1[1. Document intelligence] -->|classified fields, evidence| R2[2. Risk engine]
  D1 -->|missing or duplicate items| W4[4. Workflow]
  R2 -->|alerts with evidence| W4
  W4 -->|findings, decisions| A5[5. Executive dashboard]
  R2 -->|risk distribution| A5
  S3[3. Security monitoring] -->|events| A5
  W4 -->|history| S3
```

### 3.5 Document processing flow

```mermaid
flowchart TD
  U[Upload: PDF, DOCX, XLSX, CSV, TXT, image, ZIP] --> V[Validate type, signature, size, archive safety]
  V -->|reject| X[Rejected, logged]
  V --> Q1[Quarantine, SHA-256]
  Q1 --> M[ClamAV scan, fail closed]
  M -->|infected| X
  M --> U2[Unpack ZIP entries, each validated and quarantined]
  U2 --> P[Read text layer or OCR]
  P --> QA[Quality verdict per page]
  QA -->|low readability| H[Human review queue]
  QA --> C[Classify document, confidence]
  C -->|low confidence| H
  C --> F[Extract fields with confidence and page reference]
  F --> RC[Cross-document and completeness checks]
  RC --> FD[Findings with evidence]
  H --> FD
  FD --> MC[Maker-checker workflow]
```

### 3.6 Loan audit and risk flow

```mermaid
flowchart LR
  F1[Verified fields] --> E1[Rule evaluation: configurable thresholds]
  E1 --> A1{Alert?}
  A1 -->|no| OK[Recorded as passed]
  A1 -->|yes| EV[Alert with evidence references]
  EV --> RV[Auditor review]
  RV -->|accept| FI[Finding]
  RV -->|override with reason| LG[Logged override]
  FI --> MK[Maker response]
```

### 3.7 Maker-checker flow

```mermaid
sequenceDiagram
  participant Maker
  participant API
  participant Checker
  participant Audit
  Maker->>API: Respond to finding with evidence
  API->>Audit: Record response
  API->>Checker: Task in pending queue
  Checker->>API: Approve or return with reason
  API->>API: Reject if checker is the maker
  API->>Audit: Record decision and reason
  API-->>Maker: Returned for rework, if returned
```

### 3.8 Authentication and authorisation flow

```mermaid
sequenceDiagram
  participant User
  participant UI as Streamlit
  participant KC as Keycloak
  participant API as FastAPI
  participant DB as PostgreSQL
  User->>UI: Open workspace
  UI->>KC: Sign in (OIDC)
  KC-->>UI: Token
  UI->>API: Request with token
  API->>API: Validate token (signature, issuer, audience, lifetime)
  API->>DB: Load roles and organisation scope
  API->>API: Check permission and scope for this resource
  API-->>UI: Data or denial
```

### 3.9 Data flow and integration

- **Inside the platform:** upload → vault → OCR → fields → findings → workflow → reports, all recorded in the audit chain.
- **External (not in the repository):** core banking for loan master data; KYC providers for identity checks; credit bureau data for risk indicators; a notification channel for reminders. Each needs its own design, contract, data-protection review and approval before use.
- **Outbound data:** reports and exports only, masked and logged.

---

## Part 4: Recommended phases

| Phase | Objective | Exit criteria |
|---|---|---|
| 0 | Stabilise: resolve the Git merge, restore the scheduled backup, move the key out of the user environment | Clean repository; verified backup; key in a secure store |
| 1 | Verify the current system: run the test suite, run the workflow end to end on synthetic data in an isolated environment | Documented results; known defects logged |
| 2 | Security foundation: least-privilege database role, backend enforcement of RBAC and maker-checker, Keycloak verified | Access tests pass; no UI-only controls |
| 3 | Document intelligence: ZIP unpacking in the API, confidence scores, duplicate and completeness checks, human review queue | Accuracy measured on the agreed test set |
| 4 | Workflow: task assignment, SLA, escalation, reassignment | Workflow tests pass |
| 5 | Risk engine: configurable indicators, alerts, overrides with reason | Thresholds approved by the risk team |
| 6 | Executive dashboard and security monitoring | Each metric has a verified source and calculation |
| 7 | Operational assurance: restore drills, monitoring, access certification, compliance sign-off | Signed off by the bank |

Each phase requires approval before it starts.

---

## Part 5: Decisions needed from the bank

1. Risk thresholds, policy limits and SLA durations. The engine cannot be configured until these are set.
2. Which identity documents may be stored and displayed, and how they are masked.
3. Data-retention periods and archival rules.
4. Whether external integrations (core banking, KYC, bureau) are in scope, and who owns them.
5. The approved list of document types for each loan product.
6. Who approves overrides and exceptions.
7. Whether the executive dashboard may use Streamlit or needs a separate frontend.

No part of this blueprint should be presented as production-ready. Status is as verified in the repository and the runs described in this document.
