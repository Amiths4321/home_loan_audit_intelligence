# HeronIDP production runbook

## 1. Architecture (verified from source)
| Component | Entry point | Notes |
|---|---|---|
| Streamlit UI (primary interface) | `streamlit run app_v3_themed.py --server.port 8503` | Keycloak PKCE login; uses PostgreSQL via `heron_pg` (workflow) and Redis (PKCE state) |
| FastAPI backend | `python -m uvicorn src.api.main:app --port 8001` | `/health` (liveness), `/ready` (DB + document store), `/api/v1/*` |
| Background worker | `celery -A src.workers.celery_app worker` | Tasks in `src/workers/tasks.py`; outbox publisher in `src/workers/outbox_publisher.py` |
| PostgreSQL | external or compose service | the ONLY persistence database; SQLite is refused everywhere |
| Redis | compose service | PKCE state, Celery broker/result |
| Keycloak | external | issuer/JWKS/audience validated; not part of compose |
| Tesseract OCR | in the image | OCR fallback for scanned PDFs |
| Ollama (optional) | external | borrower text is sent to it: https or localhost only in production |

Schema ownership: Alembic (`migrations/`). Revision `c3d41a7e9b10` holds the workflow tables. In production the app runs no DDL.

## 2. Required environment (production)
| Variable | Requirement |
|---|---|
| `APP_ENV=production` | Enables all fail-closed checks |
| `AUTH_MODE=keycloak` | `legacy` rejected in production |
| `KEYCLOAK_ISSUER`, `KEYCLOAK_JWKS_URL` | `https://` only; also `KEYCLOAK_AUDIENCE`, `KEYCLOAK_CLIENT_ID`, `KEYCLOAK_CLIENT_SECRET`, `KEYCLOAK_REDIRECT_URI` |
| `DATABASE_URL` | PostgreSQL, least-privilege role (`ops/db_roles.sql`) |
| `SECRET_KEY` | 32+ random characters from a secret manager |
| `CORS_ALLOWED_ORIGINS` | Explicit https origins |
| `HERON_DATA_KEY` | Fernet key; encryption at rest is mandatory |
| `HERON_AUTH_BASE`, `HERON_REDIRECT_URI` | `https://` |
| `OLLAMA_BASE_URL` | Explicit; https or localhost |
| `HERON_IDLE_TIMEOUT_MINUTES` | Default 30 in production (0 disables) |
| `.streamlit/secrets.toml` | `[auth]` client_id/client_secret/cookie_secret/redirect_uri, `[redis] url` (mount as a secret, never in the image) |
| Must be UNSET | `HERONIDP_DEV_MODE`, `HERONIDP_DEMO_ALLOW_ALL_CASES`, `HERONIDP_DEMO_ALL_CASES_USER` |

No default exists for `DATABASE_URL`, and the app refuses to start in production if any of the above is missing or unsafe.

## 3. Deploy
```
export POSTGRES_PASSWORD=<from secret manager>
docker compose up -d --build
docker compose ps            # all services healthy; heronidp-migrate exited 0
curl http://127.0.0.1:8001/ready
```
Put a TLS reverse proxy (see `Caddyfile`) in front of 8001/8503. Ports are bound to 127.0.0.1 deliberately.

## 4. Migrations (needs deployment approval)
1. Take a verified backup (section 6).
2. Review SQL first: `python -m alembic upgrade head --sql > review.sql` (not applied).
3. Apply: `python -m alembic upgrade head` (the compose `heronidp-migrate` service does this on every deploy).
4. Check: `python -m alembic current` shows `c3d41a7e9b10 (head)`; `python -m alembic check` is clean.
`alembic check`/autogenerate ignore the raw-SQL workflow tables (`RAW_SQL_TABLES` in `migrations/env.py`) so they can never be proposed for dropping.

**Cut-over from the drifted database `heronidp_migrated` to a clean one.** That database was bulk-copied from SQLite (`TEXT`/nullable columns, SQLite-style index names). A database built by the migrations has none of that and `alembic check` is clean on it. `scripts/migrate_to_clean_db.py` builds the clean database and copies the data; the source is only ever read.

1. Back up the source: `python scripts/db_backup.py` and verify with `python scripts/db_restore_check.py <dump>`.
2. Stop the UI, API and worker (no writes during the copy).
3. Dry run: `python scripts/migrate_to_clean_db.py --source-url "$DATABASE_URL" --target-db heronidp_clean --dry-run`
4. Copy: `python scripts/migrate_to_clean_db.py --source-url "$DATABASE_URL" --target-db heronidp_clean [--sqlite-archive ../sqlite_archive/heronidp_audit_workflow.sqlite3]`
   It creates the new database, runs `alembic upgrade head`, copies every table in foreign-key order, optionally imports cases that exist only in the SQLite archive, then compares counts and row contents with the source. Any mismatch rolls the load back. It refuses to reuse an existing target and never drops anything.
5. Verify the candidate read-only: `python scripts/verify_candidate_db.py --candidate-url <candidate-url> --source-url <source-url> --sqlite-archive <archive>` (14 checks: alembic head, `alembic check`, constraints, FKs, row-for-row source comparison, archive cases, document files and SHA-256). Do not proceed unless all pass.
6. **Cut-over (operator action; nothing in this repository does it automatically).**
   - Announce a maintenance window. Services stay stopped from step 2 until step 8.
   - Take a final dump of the source and the candidate; record the source row counts and the archive SHA-256.
   - Change `DATABASE_URL` (secret store / `.env`) to the candidate, using the `heron_app` role.
   - Start the API only; check `/ready`, `python -m alembic current` and `alembic check`.
   - Start worker and UI; sign in with a test Keycloak user; open one existing case and its documents.
7. **Point of no return:** the first write to the new database (a login audit event counts). From then on the old database is stale.
8. Keep the source database untouched until the new one has been accepted and a retention decision is recorded.

**Rollback semantics (do not overstate them).**
- *Before any write reaches the new database:* stop services, restore the previous `DATABASE_URL`. This is lossless because the source was never modified.
- *After writes have reached the new database:* rolling back by switching `DATABASE_URL` back LOSES every case, document version, finding and audit event written since cut-over. It is not lossless. Reconcile first: export the post-cut-over rows from the new database (audit_events, audit_cases, case_document_versions, findings, documents by `created_at` after the cut-over time), copy the document files, and import them to the old database only with the system owner's approval; or prefer to fix forward.
- Authority: the named system owner and the security officer must both approve a rollback after the point of no return; record who, when and why in the audit log.

## 5. Health and monitoring
- `GET /health` liveness, `GET /ready` database + document store. Compose health checks use `/health` and Streamlit `/_stcore/health`.
- API logs are structured and redact secrets/PII keys (`src/api/observability.py`); every request has an `X-Request-ID`.
- Audit trail: table `audit_events` (columns `event_id, actor_id, action, resource_type, resource_id, outcome, correlation_id, details, created_at`); case events use `resource_type='loan_case'` and `resource_id=<case id>`. History tables are protected by update/delete triggers.
- Not yet provided (operator): central log shipping, alerting on `/ready` failures, disk/DB size alerts, Celery queue monitoring.

## 6. Backup and restore
- Backup: `python scripts/db_backup.py --dir <encrypted-volume> --keep 14` (schedule daily). Compose one-shot: `docker compose --profile ops run --rm heronidp-backup` (backs up then restore-verifies).
- Restore drill (monthly): `python scripts/db_restore_check.py <dump>`; exit 0 = restorable. Verified against the live database on 2026-12-15.
- Case files (`heronidp_case_files/`, `heron_storage_objects/`) are not in the dump; back them up separately and keep the encryption key (`HERON_DATA_KEY`) in a separate secure store: files are unreadable without it.
- RPO and RTO are **business decisions not yet set**. Record them here before go-live: RPO = ____, RTO = ____. A daily dump implies an RPO of up to 24 h.

## 7. Upgrade and rollback
1. Backup, then deploy the new image; migrations run first.
2. Rollback of code: redeploy the previous image tag. Workflow migrations are additive; there is no automatic downgrade (`c3d41a7e9b10` refuses to downgrade because the tables hold audit evidence). Roll back data only by restoring the pre-upgrade dump.

## 8. Incident response (minimum)
- Suspected credential exposure: rotate `SECRET_KEY`, Streamlit `cookie_secret`, DB password and the Keycloak client secret; revoke Keycloak sessions; restart services.
- Suspected data exposure: preserve `audit_events` and logs, restrict access, notify per the organisation's policy (DPDP Act / RBI obligations are for the deploying entity to determine).
- Owners: named operator, security contact and DBA must be assigned before go-live.

## 9. Related documents
`ops/KEYCLOAK_AND_TLS.md`, `ops/OPERATIONS_PLANS.md`, `ops/PRODUCTION_READINESS_FINAL_REPORT.md`.

## 10. Release gate
`python -m pytest` (needs PostgreSQL with a CREATEDB role), `python -m alembic check`, `docker compose build`, `pip-audit -r requirements.txt` (CI runs it).
