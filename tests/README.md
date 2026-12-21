# HeronIDP — Enterprise Audit Platform

Banking-grade Intelligent Document Processing (IDP) and Controlled Audit System designed for all-India operations (**Head Office • Zonal Offices • Regional Offices • Branches**).

## Directory Structure
```text
HeronIDP_Source/
├── config/                     # Environment-driven application settings
├── src/
│   ├── api/                    # FastAPI services & endpoints
│   ├── audit_engine/           # Controlled audit rule engine (UNABLE_TO_CHECK enforcement)
│   ├── portfolio/              # All-India HO -> Zone -> Region -> Branch hierarchy
│   ├── ingestion/              # Secure document ingestion & SHA-256 hashing
│   ├── document_processing/    # OCR & structured extraction pipeline
│   ├── reporting/              # Management MIS & exception aggregation
│   ├── ai/                     # Advisory AI assistance (human-in-the-loop)
│   ├── db/                     # PostgreSQL models & migrations
│   └── security/               # RBAC & hierarchical access control
├── dashboard/
│   ├── app.py                  # Main Streamlit router
│   ├── command_centre.py       # National Command Centre UI
│   ├── loan_audit.py           # Loan Audit Workbench UI
│   ├── documents.py            # Document Vault & OCR Viewer UI
│   └── reports.py              # MIS & Regulatory Reports UI
├── tests/                      # Automated verification tests
├── policies/                   # Versioned RBI & bank-approved audit rule definitions
├── requirements.txt            # Pinned production dependencies
├── README.md                   # Architecture & setup documentation
└── .env.example                # Safe template for environment variables (no secrets)
```


## Milestone 1 security baseline (implementation status)

Implemented in this source package:
- Environment-validated settings with fail-closed production checks.
- HMAC-SHA256 signed bearer-token validation primitives.
- Role permission matrix and explicit hierarchy scope checks.
- Structured security event logging with sensitive-key redaction.
- Protected `/api/v1/me` endpoint and basic readiness endpoint.
- Security tests covering token integrity, permissions, scope and API authentication.

Important production integration requirements:
- Do not expose a token-issuing endpoint in this application. Integrate with the bank-approved identity provider/SSO and map its verified claims to HeronIDP roles and organisation scopes.
- Replace the development signing secret with a managed secret and establish key rotation before production.
- Route security events to the bank's central tamper-evident logging platform.
- Enforce scope checks in every data-access query/service; endpoint authentication alone is not sufficient.
- Configure production PostgreSQL, TLS, CORS allow-list, reverse proxy, rate limits and operational monitoring.
- This milestone is a security foundation, not a production approval or a complete banking control environment.

Run tests:
```powershell
python -m pip install -r requirements.txt
python -m pytest -q
```
