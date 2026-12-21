# HeronIDP Multi-Agent Architecture (Phase 2)

Status: **Removed.** The agent layer, the orchestrator, the Conductor adapter and their tests were deleted after the architecture review. The audit hash chain lives in `src/security/audit_chain.py`.

Historical status: implemented as a demo layer in `src/agents/`. Not verified against live Keycloak, ClamAV, Redis or a Keycloak Admin API in this repository's runs. Rollback: delete `src/agents/` and `tests/agents/`; no existing file was changed.

## 1. Architecture diagram

```mermaid
flowchart TB
    U[Caller: Streamlit / API / CLI] -->|bearer token + request| O[Orchestrator]
    O -->|1 validate_token| AUTH[Authentication]
    O -->|2 check_access: permission + org scope| AZ[Authorization]
    O -->|3 sensitive? approval gate| AP[(Approval store<br/>single-use, payload-bound,<br/>requester != approver)]
    O -->|4 dispatch, retry if retryable| AG

    subgraph AG[Specialist agents - call only through the Orchestrator]
        ID[Identity Management]
        DOC[Document Management]
        OCR[OCR Processing]
        DB[Database Management]
        BK[Backup & Recovery]
        MON[Monitoring & Health]
        WIN[Windows Deployment]
        TLS[TLS & Domain]
        RPT[Reporting]
        NTF[Notification]
    end

    O -->|every outcome| AUD[(Security & Audit<br/>hash-chained trail)]
    O -->|workflow result| NTF
    ID -->|Keycloak Admin API| KC[(Keycloak)]
    DOC --> ST[(Storage: local / S3)]
    OCR --> DOC
    DB --> PG[(PostgreSQL)]
    BK --> PG
    BK --> VAULT[(Document vault)]
    MON --> PG
    MON --> REDIS[(Redis)]
    MON --> CEL[(Celery)]
    MON --> KC
```

Rules shown by the diagram:
- Agents have no references to each other and no access to the orchestrator. Circular delegation is impossible by construction.
- Workflows are validated before running: unknown steps, duplicate ids and dependency cycles are rejected, and dependents of a failed step are skipped.
- Every call passes Authentication, then Authorization, then (for sensitive actions) the approval gate. A denied or pending call never reaches an agent.

## 2. Responsibility matrix

| Agent | Responsibility | Wraps existing code | Writes state? | Sensitive actions (human approval) |
|---|---|---|---|---|
| Orchestrator | Routing, pipeline, approvals, retries, workflows | new | audit + approval store | decides approvals (SYSTEM_ADMIN, not requester) |
| Authentication | Validate bearer tokens, sessions, logout deny-list, login config | `src/security/auth.py` | in-memory revocation list | none |
| Authorization | RBAC and org-scope decisions (fail closed) | `src/security/rbac.py` | none | none |
| Identity Management | Provision, deprovision (disable), reactivate, change role | Keycloak Admin API (new client) | identity provider | provision, deprovision, reactivate, change_role |
| Document Management | Validate, malware-scan, hash, store, retrieve with integrity check | `src/security/malware_scan.py`, `src/storage/` | storage + registry | none |
| OCR Processing | Extract text and fields; quality assessment; job status | `src/document_processing/`, `src/documents/pdf_quality.py` | job table (in memory) | none |
| Database Management | Availability, schema vs head, integrity, counts, migration | `alembic`, SQLAlchemy | migrations only | run_migration |
| Backup & Recovery | Document backups, verification, staging restore, DB backup | `scripts/backup_documents.py`, `scripts/db_backup.py` | backup and staging dirs | restore_documents, restore_database |
| Monitoring & Health | Probe API, Redis, Celery, PostgreSQL, Keycloak; failure counters; alerts | `src/api/ops_endpoints.py` logic | in-memory counters | none |
| Windows Deployment | Service, scheduled task, loopback port, config-name checks | `ops/windows/*.ps1` (read-only) | none | none |
| TLS & Domain | Endpoint trust/expiry/hostname, PEM inspection, Caddyfile checks | `Caddyfile.production`, `cryptography` | none | none |
| Reporting | Operational, identity, document, OCR, audit and MIS summaries | `src/reporting/mis.py` | none | none |
| Notification | Approved channels only (log, file, allow-listed https webhook), scrubbed | new | outbox file | none |
| Security & Audit | Append-only hash-chained trail, query, verify, anomaly rules, redaction | `src/security/audit_logger.py`, `redaction.py` | audit trail | none |

## 3. Permission matrix

Users act through the Orchestrator with their own role. Agents act with the permission shown; "Internal" means only the Orchestrator may call it.

| Agent / action | Required permission | Scope check | Notes |
|---|---|---|---|
| authentication: validate, check_session, logout, login_config | none (public) | none | token never echoed |
| authz: check_access | Internal | none | only the Orchestrator asks |
| authz: my_permissions | any authenticated user | none | own permissions only |
| authz: describe_role | SYSTEM_ADMIN | none | |
| identity: provision / deprovision / reactivate / change_role | SYSTEM_ADMIN | none | sensitive; approver must differ from requester |
| identity: get_user, list_users, plan_provision | SYSTEM_ADMIN | none | |
| document: store_document | UPLOAD_DOCUMENT | branch of payload | branch maker and regional auditor |
| document: retrieve / get_metadata / list | VIEW_BRANCH | stored branch of document | scope from registry, not payload |
| ocr: process_document, assess_quality | VIEW_BRANCH | stored branch of document | |
| ocr: get_status, list_failures | SYSTEM_ADMIN | none | |
| database: availability, schema, integrity, counts, plan | SYSTEM_ADMIN | none | read-only |
| database: run_migration | SYSTEM_ADMIN | none | sensitive |
| backup: run_document_backup, verify, list, plan | SYSTEM_ADMIN | none | names only, no paths |
| backup: restore_documents, restore_database | SYSTEM_ADMIN | none | sensitive; staging only for documents |
| monitoring: all | SYSTEM_ADMIN | none | |
| windows: all | SYSTEM_ADMIN | none | names validated, loopback only |
| tls: all | SYSTEM_ADMIN | none | allow-listed hosts only |
| reporting: operational, identity, audit, ocr | VIEW_NATIONAL | none | |
| reporting: document, finding MIS | VIEW_REGION | none | |
| notify: send, list_channels | SYSTEM_ADMIN | none | |
| notify: emit_event, audit: record_event, authz: check_access | Internal | none | |
| audit: query, verify, detect_suspicious | SYSTEM_ADMIN | none | |
| audit: redact | any authenticated user | none | |

Note on the matrix: the existing RBAC gives BRANCH_MAKER no SYSTEM_ADMIN, and only NATIONAL_ADMIN and HERON_DEVELOPER hold it. The approval rule also requires a different SYSTEM_ADMIN user from the requester, so a single admin cannot provision and approve their own change.

## 4. Communication protocol

- Every call is a typed envelope: `status` (`ok`, `denied`, `invalid`, `pending_approval`, `failed`, `skipped`), `request_id`, `correlation_id`, `agent`, `action`, and either `output` or `error {code, message}`.
- Inputs and outputs are Pydantic models with `extra="forbid"`. Unexpected fields are rejected, and error messages list field names only, never values.
- Errors are stable codes. Only `retryable` codes are retried, with exponential backoff, up to 2 retries.
- Exceptions are wrapped as `internal_error` with the exception class name only.

## 5. Known limits

- Identity provider: `KeycloakAdminProvider` is written against the Keycloak Admin REST API but is not verified against a live server. The demo uses `InMemoryIdentityProvider`.
- Approval store and revocation list are in memory. A process restart loses pending approvals and logout revocations. Production needs a database table for both.
- The audit trail is hash-chained and tamper-evident, not tamper-proof. Production must ship it to a central log platform.
- OCR job tracking is in memory and resets on restart.
- The Streamlit monolith and the FastAPI routes still call the existing code directly. Agents are not yet used by the UI or API.
