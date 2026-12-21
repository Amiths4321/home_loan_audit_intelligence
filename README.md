# HeronIDP — Bank-Wide Audit Process Intelligence

HeronIDP is an enterprise audit process intelligence platform concept for a scheduled commercial bank in India. The current repository contains a functioning **loan/document audit workflow module** within that broader platform scope. It is a synthetic-data prototype, not a bank-approved production system.

## Current implemented capabilities

- FastAPI service with health and database readiness checks.
- Keycloak OIDC/JWKS bearer-token validation and role/organisation claim mapping.
- Role-based and hierarchical branch/region/zone access checks.
- PostgreSQL persistence through SQLAlchemy and Alembic.
- Scoped loan list/detail APIs.
- Secure document upload to quarantine, including size, extension and file-signature checks, SHA-256 hashing and database registration.
- Maker response and checker review workflow for findings, with event history.
- Rule/evidence, OCR, reconciliation, reporting and Streamlit dashboard modules.
- Automated unit/API tests.

The existing database/API schema is loan-centric. It does **not** yet provide a generic create/import API for all bank audit entities or a complete multi-domain audit catalog.

## API endpoints currently exposed

- `GET /health`
- `GET /ready` — checks database connectivity
- `GET /api/v1/me`
- `GET /api/v1/loans`
- `GET /api/v1/loans/{loan_id}`
- `POST /api/v1/loans/{loan_id}/documents`
- `POST /api/v1/findings/{finding_id}/responses`
- `POST /api/v1/findings/{finding_id}/review`
- `GET /api/v1/findings/{finding_id}/history`

Workflow routes require existing loan/finding records. This API package currently does not expose a general loan/finding creation endpoint; records must be provisioned through an approved ingestion process or controlled database import.

## Local development (Windows PowerShell)

1. Create a virtual environment and install dependencies: `python -m pip install -r requirements.txt`.
2. Copy `.env.example` to `.env` and set `DATABASE_URL` (PostgreSQL only; there is no default), `SECRET_KEY` and the Keycloak values. Keep `.env` and `.streamlit/secrets.toml` out of source control.
3. Apply the schema: `python -m alembic upgrade head`.
4. Start the API: `uvicorn src.api.main:app --reload --port 8001`.
5. Start the dashboard: `streamlit run app_v3_themed.py --server.port 8503`.

In development (`APP_ENV=development`) the app creates any missing workflow tables itself. In production it never runs DDL and refuses to start until `alembic upgrade head` has been run.

## Docker

`POSTGRES_PASSWORD=... docker compose up -d --build` starts PostgreSQL, Redis, a one-shot migration, the API, the Celery worker and the UI. Back up and verify with `docker compose --profile ops run --rm heronidp-backup`.

## Tests

`python -m pytest` runs everything under `tests/` against throwaway PostgreSQL databases (the `DATABASE_URL` role needs `CREATEDB`; override with `TEST_DATABASE_URL`).

## Database migration

Alembic configuration is at `alembic.ini`; migration scripts are under `migrations/`. The workflow tables are created by revision `c3d41a7e9b10`.

## Operations

See [`ops/PRODUCTION_RUNBOOK.md`](ops/PRODUCTION_RUNBOOK.md) for required production settings, deploy steps and backup/restore, and `ops/db_roles.sql` for least-privilege database roles.

## Production readiness boundary

Before real bank data or production deployment, complete bank security/change approval, TLS and network controls, managed secrets and rotation, centralized tamper-evident audit logging, approved retention, malware scanning/content disarm and reconstruction for documents, backup restore drills, monitoring/alerting, load testing, browser SSO integration and a reviewed data-import pipeline. Do not upload real customer/bank documents to this prototype.

All demo records must be synthetic or formally de-identified. Regulatory and bank-specific audit rules require independent validation and approval.
