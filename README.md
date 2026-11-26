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

1. Create and activate a virtual environment.
2. Install dependencies:

   ```powershell
   python -m pip install -r requirements.txt
   ```

3. Copy `.env.example` to `.env`, then set your local PostgreSQL password and a unique development secret. Keep `.env` out of source control.
4. Ensure the dedicated `heronidp-postgres` container is running on port `5434`, and Keycloak is running on port `8081`.
5. Apply migrations:

   ```powershell
   python -m alembic upgrade head
   python -m alembic current
   ```

6. Start the API from the project root in the same PowerShell session that contains `DATABASE_URL`:

   ```powershell
   uvicorn src.api.main:app --reload --port 8001
   ```

7. Open Swagger at `http://localhost:8001/docs`. Use a fresh Keycloak access token in the Authorize dialog. Direct Access Grants should remain disabled; use the bank-approved interactive/client flow for token acquisition.

8. Start the dashboard in another terminal:

   ```powershell
   streamlit run dashboard/app.py
   ```

## Tests

Run:

```powershell
python -m pytest -q
```

The source review and regression fixes in this package were verified with **87 passing tests** in the review environment.

## Database migration

Alembic configuration is at `alembic.ini`; migration scripts are under `migrations/`. The baseline revision is `2aec94a3fd93`.

## Operational notes

See [`docs/operations.md`](docs/operations.md) for health checks, backup/restore guidance and deployment boundaries.

## Production readiness boundary

Before real bank data or production deployment, complete bank security/change approval, TLS and network controls, managed secrets and rotation, centralized tamper-evident audit logging, approved retention, malware scanning/content disarm and reconstruction for documents, backup restore drills, monitoring/alerting, load testing, browser SSO integration and a reviewed data-import pipeline. Do not upload real customer/bank documents to this prototype.

All demo records must be synthetic or formally de-identified. Regulatory and bank-specific audit rules require independent validation and approval.
