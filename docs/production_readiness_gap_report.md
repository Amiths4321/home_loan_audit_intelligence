# HeronIDP production-readiness gap report

**Inspection date:** 2026-12-09  
**Scope:** Existing Streamlit entry point, FastAPI API, Keycloak/JWT/RBAC, SQLAlchemy/Alembic, storage/OCR/worker paths, tests, deployment files, and operations material. No production secrets or customer documents were opened. The pytest suite uses synthetic identities and temporary/in-memory databases.

## Current baseline

- The application has a custom Keycloak Authorization Code + PKCE flow, a state-bound browser cookie, Redis-backed one-time transactions, RS256/JWKS validation, issuer/audience/expiry checks, and a local Keycloak logout redirect.
- The API has `/api/v1` routes, role and organization scoped loan queries, maker/checker finding routes, upload size/type/signature checks, generated storage keys, SHA-256 hashes, temporary-file cleanup, database-backed audit events, and a transactional OCR outbox.
- PostgreSQL is required by production settings validation. SQLAlchemy has `pool_pre_ping`; Alembic migrations exist. Local and S3-compatible document backends exist.
- OCR output is marked for human review. Evidence rules do not treat OCR confidence as approval.
- The existing test suite passed **92 tests** on 2026-12-09. This does not establish deployment readiness or validate external services.

## Prioritized gaps

### P0 — close before any real borrower data or production deployment

1. **Container build context can include sensitive artifacts.** `.dockerignore` excludes some local secrets and directories, but currently allows `docs/` PDFs/archives, reports, logs, `heron_storage_objects/`, and the root database dump into `COPY . .`. The root `Dockerfile` and `docker-compose.production.yml` are empty; the development Compose file still has placeholder module names.
2. **No malware scan gate.** Uploads are placed in quarantine and immediately represented by a queued OCR job. The worker processes the object without a malware scan result. `evidence_rules.py` requires a clean scan result before evidence can count as verified, but that does not stop the worker from parsing an unscanned file.
3. **At-rest encryption is incomplete.** The Streamlit app has Fernet protection for selected local case payloads and checks for a data key in production. This does not encrypt the API database or the local document backend. The S3 backend does not request server-side encryption. Disk/database/object-store encryption and key custody therefore remain deployment controls.
4. **Backup/restore is not implemented by the named SQL runbook.** `sql/30_backup_restore_runbook (3).sql` only inventories PostgreSQL RLS state. No executable backup/restore script, encryption step, retention enforcement, or current safe restore drill is present in the active scripts.
5. **The offline legacy document pipeline can persist raw extracted text and full extracted identifiers.** `src/documents/document_pipeline.py` writes OCR text and extracted fields to CSV and prints filenames. It is separate from the API worker path, but it needs a production-use guard and safe handling policy.

### P1 — application and operational hardening

1. `ObservabilityMiddleware` and `log_security_event` exist but are not registered/called by the API. The middleware currently logs raw URL paths, which may contain loan identifiers.
2. `/health` is a static process response; `/ready` checks only the database. Neither checks document storage. The separate `src/api/health.py` route is not included.
3. OpenAPI/docs routes are enabled regardless of environment. Default FastAPI request-validation responses can echo invalid input values.
4. API error responses are not normalized by a centralized handler. CORS origins are configurable and required in production; no API rate limiter is present.
5. Database pooling uses SQLAlchemy defaults and lacks explicit pool and connection timeout settings.
6. The operations checks have reliability/privacy issues: the weekly check can print every stored document path; its `PROJECT_ROOT` handling does not import `os`; the daily check measures `document_storage_path`, while the active storage facade may use a different root.
7. The README links to `docs/operations.md`, which is missing. The incident runbook and handover notes exist, but backup encryption, retention, production certificate issuance, firewall policy, and rollback of the current migration chain need a consolidated, deployment-specific procedure.
8. The configurable Ollama explainer can send loan references and finding descriptions to the configured endpoint. The active production path does not call it, but there is no allowlist preventing an unapproved remote endpoint.

### P2 — validation and governance

1. Existing tests cover JWT failures, RBAC/scope, upload constraints, workflows, evidence rules, and outbox behavior. Add regression coverage for production docs hiding, safe validation errors, request IDs/security logging, readiness dependencies, the `REGIONAL` claim mapping, and the production-only legacy pipeline guard.
2. Current tests do not establish malware-scanning behavior, encrypted backup restoration, retention behavior, dependency vulnerability status, production TLS, or performance under expected bank load.
3. Some audit rules and risk indicators are heuristics/starter controls. Bank policy owners must validate the rule catalog, thresholds, retention periods, and model/ruleset approval before live use.
4. Keycloak brute-force protection, production redirect hosts, TLS certificate issuance, database/object-store encryption, backup-key management, centralized tamper-evident logs, alert routing, and service recovery require the eventual production platform and bank security approvals.

## Implementation order

1. Prevent sensitive artifacts from entering container images; add safe deployment templates and an accurate operations guide.
2. Wire structured request logging and safe API error/validation responses; hide docs in production; add storage readiness and database timeouts.
3. Remove sensitive path output from operations checks and align their storage/config handling.
4. Add regression tests for the changes above.
5. Leave platform-dependent controls explicitly gated: no real-data launch until the malware scanner, encrypted persistent storage, managed secrets, encrypted backup/restore drill, production TLS, rate limiting at the chosen edge, and monitoring/alert delivery are approved and verified.

## Deployment boundary

The checked-in Caddyfile uses a local certificate and disables automatic HTTPS. It is for local testing only; mkcert certificates are not publicly trusted production certificates. No production domain, host, firewall, KMS, malware scanner, or approved retention schedule was supplied, so deployment templates must use placeholders and must not be treated as a production approval.
