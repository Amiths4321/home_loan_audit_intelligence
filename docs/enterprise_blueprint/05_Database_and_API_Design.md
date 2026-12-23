# 05 – Database and API Design

**Status:** proposal. No migrations or tables were created. Existing tables are noted; new ones are proposals.

## 1. Existing tables (verified in the application database, read-only)

| Table | Rows (at check) | Purpose |
|---|---|---|
| `audit_cases` | 2 | Audit cases |
| `audit_events` | 22 | Audit trail |
| `branches` | 2 | Branch hierarchy |
| `loan_records` | 1 | Loan records |
| `loan_documents` | 1 | Documents with ingestion status |
| `background_jobs`, `job_outbox` | 0 | Job tracking and outbox |
| `audit_findings`, `audit_exceptions`, `finding_evidence`, `manual_findings` | 0 | Findings |
| `field_reviews`, `field_assignments`, `extraction_corrections` | 0 | Field review |
| `access_log` | 0 | Access log |
| `report_versions`, `report_reconciliation`, `report_followup_items` | 0 | Reports |
| `audit_rule_versions`, `rule_reviews`, `audit_runs` | 0 | Rule versions and runs |
| `repayment_reconciliation`, `case_document_versions`, `workspace_settings`, `schema_version` | 0 | Supporting |

Thirteen foreign keys exist. Counts are as recorded in this assessment, not re-verified.

## 2. Proposed entities and relationships

| Entity | Key fields | Relationships | Status |
|---|---|---|---|
| `users` | id, external_subject (Keycloak), display_name, status | many-to-many roles; belongs to organisation | Existing data via Keycloak; local mirror proposed |
| `roles`, `permissions`, `role_permissions` | role, permission code | many-to-many | Partly in `rbac.py`; table proposed |
| `user_roles` | user_id, role_id, org_unit_id, valid_from, valid_to | scope per assignment | Proposed |
| `org_units` | id, level (head office, zonal, regional, branch), parent_id | hierarchy | `branches` exists; generalise |
| `loan_applications` | id, org_unit_id, product, status, opened_at, closed_at | has many documents, cases | `loan_records` exists |
| `borrowers` | id, masked_name, relation (applicant or co-applicant) | belongs to application | Proposed; personal data minimised |
| `documents` | id, application_id, type, sha256, size, status, storage_ref, version | has versions, pages, fields | `loan_documents` exists |
| `document_versions` | id, document_id, version_no, sha256, created_at | belongs to document | `case_document_versions` exists |
| `document_pages` | id, document_id, page_no, readability, quality_verdict | has fields | Proposed |
| `extracted_fields` | id, document_id, page_id, field_code, value_encrypted, confidence, status (detected, needs review, verified, rejected) | evidence link | `field_reviews` partly covers |
| `evidence_refs` | id, finding_id, document_id, page_no, excerpt_ref | many per finding | `finding_evidence` exists |
| `audit_rules` | id, code, version, definition, active, approved_by, approved_at | versioned | `audit_rule_versions` exists |
| `audit_results` | id, rule_version_id, application_id, outcome, inputs_ref, run_id | per run | `audit_runs` exists; results proposed |
| `findings` | id, application_id, rule_id, severity, status, owner_user_id, due_at | has responses, history, evidence | `audit_findings` / `manual_findings` exist |
| `finding_responses` | id, finding_id, author_id, body, created_at | belongs to finding | Proposed; service exists |
| `approvals` | id, finding_id, decider_id, decision, reason, decided_at | maker not equal decider | Proposed; service exists |
| `risk_indicators` | id, code, version, thresholds (configurable), owner, approved | versioned | Proposed |
| `risk_assessments` | id, application_id, indicator_id, value, band, evidence_refs, computed_at | per application | Proposed |
| `risk_overrides` | id, assessment_id, actor_id, reason, created_at | belongs to assessment | Proposed |
| `workflow_tasks` | id, application_id, stage, owner_user_id, status, due_at, assigned_by | belongs to application | Proposed |
| `workflow_transitions` | id, task_id, from_state, to_state, actor_id, reason, at | history | Proposed |
| `sla_events` | id, task_id, type (due, breach, escalation), at | | Proposed |
| `security_events` | id, type, actor_id, ip_ref, resource, outcome, at | | Proposed; derived from audit |
| `audit_history` | existing `audit_events` with hash chain | | Existing |
| `notifications` | id, recipient_id, kind, status, sent_at | | Proposed; needs an external channel |
| `reports` | id, kind, parameters, generated_by, generated_at, file_ref, sha256 | | `report_versions` exists |

**Constraints to design in:**
- Foreign keys everywhere; unique keys on (application, document, sha256) where duplicates are rejected.
- Maker and decider stored separately; a database check prevents equality.
- `audit_events` append-only at the database level (trigger refusing UPDATE and DELETE, as already designed elsewhere in the repository).
- Personal data columns encrypted or masked; no full identifier stored in plain text.

## 3. Database access model
- Application role: no DDL, no superuser, row-scoped through application checks.
- Migration role: separate, used only for migrations.
- Reporting role: read-only views.
- Backup role: read-only, separate credential, rotated.

Current state: the application connects as `postgres` (superuser). Must change before any wider use.

## 4. API design

All routes under `/api/v1`. All require a bearer token except health checks. Errors use a common envelope. Every write records an audit event.

### 4.1 Common envelope

```json
{
  "data": {},
  "meta": { "request_id": "req_01", "page": 1, "page_size": 50, "total": 120 },
  "errors": []
}
```

### 4.2 Document intelligence

| Method | Route | Purpose | Example response (illustrative, no real data) |
|---|---|---|---|
| POST | `/applications/{id}/documents` | Upload (existing route, extend to ZIP unpacking) | `{"data":{"document_id":"doc_001","status":"QUARANTINED","sha256":"<hash>"}}` |
| GET | `/documents/{id}` | Metadata and status | `{"data":{"document_id":"doc_001","type":"SANCTION_LETTER","status":"DETECTED","version":2}}` |
| GET | `/documents/{id}/fields` | Extracted fields with confidence | `{"data":[{"field":"loan_amount","value":"<masked>","confidence":0.91,"page":2,"status":"NEEDS_REVIEW"}]}` |
| PATCH | `/documents/{id}/fields/{field_id}` | Reviewer verifies or corrects; reason required when correcting | `{"data":{"status":"VERIFIED","verified_by":"usr_12"}}` |
| GET | `/documents/{id}/pages/{n}/evidence` | Page reference for a finding | `{"data":{"page":2,"excerpt_ref":"ev_889"}}` |
| GET | `/applications/{id}/completeness` | Checklist status | `{"data":{"required":12,"present":10,"missing":["bank_statement_6m"]}}` |
| GET | `/documents/{id}/versions` | Version history | `{"data":[{"version":1,"sha256":"<hash>"}]}` |
| GET | `/documents/{id}/access-log` | Views and downloads | `{"data":[{"actor":"usr_12","action":"VIEW","at":"2026-12-22T10:00:00Z"}]}` |

### 4.3 Risk

| Method | Route | Purpose |
|---|---|---|
| GET | `/risk/indicators` | List indicators and thresholds (read by all reviewers) |
| PUT | `/risk/indicators/{code}` | Change threshold (approver only; creates a new version) |
| GET | `/applications/{id}/risk` | Assessment with explanation and evidence |
| POST | `/applications/{id}/risk/overrides` | Override; `reason` mandatory |
| GET | `/risk/alerts?status=open` | Early-warning alerts |

Example override request:

```json
{ "assessment_id": "ra_201", "reason": "Income confirmed by employer letter, page 3 of document doc_044." }
```

### 4.4 Findings and maker-checker

| Method | Route | Purpose |
|---|---|---|
| POST | `/findings` | Create (existing route) |
| POST | `/findings/{id}/responses` | Maker response (existing route) |
| POST | `/findings/{id}/review` | Checker decision (existing route); API refuses if caller equals maker |
| GET | `/findings/{id}/history` | Full history (existing) |
| GET | `/findings/{id}/integrity` | Integrity check (existing) |
| GET | `/queues/checker` | Pending checker queue |

Example review request:

```json
{ "decision": "RETURNED", "reason": "Evidence on page 2 does not show the signature." }
```

### 4.5 Workflow

| Method | Route | Purpose |
|---|---|---|
| POST | `/applications/{id}/tasks` | Create task with owner and due date |
| PATCH | `/tasks/{id}` | Reassign, change due date; reason required |
| POST | `/tasks/{id}/transitions` | Move stage; reason where required |
| GET | `/tasks?owner=me&status=open` | My tasks |
| GET | `/sla/breaches` | Tasks past due |

### 4.6 Identity and security

| Method | Route | Purpose |
|---|---|---|
| GET | `/me` | Current user, roles, scope (existing) |
| GET | `/security/events` | Security events, filtered |
| GET | `/security/login-history` | Logins by user |
| GET | `/admin/audit` | Administrative activity (admin only) |
| GET | `/access-reviews` | Review packs |
| POST | `/access-reviews/{id}/sign-off` | Reviewer sign-off |

### 4.7 Dashboard and reports

| Method | Route | Purpose |
|---|---|---|
| GET | `/dashboard/operational` | Operational KPIs (definitions in `03`) |
| GET | `/dashboard/risk` | Credit-risk indicators |
| POST | `/reports` | Generate report; returns job id |
| GET | `/reports/{id}` | Status and download reference; download is authorised and logged |

### 4.8 Health (existing)
`GET /health`, `GET /ready`, `GET /health/live`, `GET /health/ready`, `GET /metrics`. Metrics and readiness must not expose secrets or case data.

## 5. Conventions
- Pagination on every list.
- Filters are whitelisted; no free-form SQL.
- Idempotency key on POST for uploads and approvals.
- Timestamps in UTC.
- Personal identifiers masked by default; unmasking requires a permission and is logged.
