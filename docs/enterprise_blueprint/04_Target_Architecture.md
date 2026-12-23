# 04 – Target Architecture

**Status:** proposal. Not implemented.

## 1. Principles
1. One platform, shared services. The five modules are functional areas, not separate applications.
2. The API is the enforcement point. Every permission, scope and maker-checker rule is checked there.
3. Documents never leave the vault unencrypted, and keys are held apart from the data.
4. Background work runs in workers with queued, retried and auditable jobs.
5. Every state change writes to the audit trail.

## 2. Components and reuse

| Component | Decision | Rationale |
|---|---|---|
| Streamlit | Keep for the internal workspace | Fits internal use today; limits on layout, access control and scale |
| Separate web frontend (for example React) | Option, not recommended now | Better control; a second codebase and more testing. Revisit if the executive dashboard outgrows Streamlit |
| FastAPI | Keep and extend | Becomes the single enforcement point |
| PostgreSQL | Keep; add least-privilege roles and reporting views | Already the system of record |
| Document vault | Keep, redesign key custody and consistency | Mixed encryption today |
| OCR (PyMuPDF, Tesseract) | Keep; add confidence and measurement | Partial today |
| Celery and Redis | Keep; run and verify | Code present, never run here |
| ClamAV | Keep; mandatory on every upload path | Verified only in code |
| Keycloak | Keep; verify and enforce roles in API | Identity system of record |
| Ollama / Ask Heron AI | Optional, explanation only | Never a decision-maker |
| Audit chain | Keep; schedule integrity checks | Exists |
| Reporting | Keep and extend | MIS exists |
| Risk engine | New | Rule-based, configurable |
| Workflow tasks, SLA, escalation | New | Not present |
| Executive dashboard | New | Not present |
| Security monitoring | New | Builds on audit data |
| External banking integrations | External | Not in repository |

## 3. Logical architecture

```mermaid
flowchart LR
  subgraph Users
    MK[Maker]; CK[Checker]; AU[Auditor]; EX[Executive]; AD[Administrator]
  end
  subgraph Frontend
    UI[Streamlit workspace and executive views]
  end
  subgraph API["FastAPI (enforcement point)"]
    AUTHZ[Authentication and RBAC]
    WF[Workflow and findings]
    DI[Document intelligence]
    RK[Risk engine]
    SEC[Security monitoring]
    RPT[Reporting]
  end
  subgraph Async
    Q[Redis broker]
    W[Celery workers]
  end
  subgraph Services
    OCR[PyMuPDF and Tesseract]
    AV[ClamAV]
    LLM[Ollama - explanations only]
  end
  subgraph Data
    PG[(PostgreSQL)]
    VAULT[(Encrypted vault)]
    AUD[(Audit chain)]
  end
  KC[Keycloak]
  EXT[External systems - not designed]

  MK --> UI; CK --> UI; AU --> UI; EX --> UI; AD --> UI
  UI --> API
  AUTHZ --> KC
  DI --> Q --> W --> OCR
  DI --> AV
  DI --> VAULT
  WF --> PG; RK --> PG; RPT --> PG
  SEC --> AUD; API --> AUD
  LLM -.-> UI
  EXT -.-> API
```

## 4. Document processing flow

```mermaid
flowchart TD
  U[Upload] --> V[Validate type, signature, size, archive safety]
  V -->|reject| X[Rejected and logged]
  V --> Q1[Quarantine and SHA-256]
  Q1 --> M[ClamAV, fail closed]
  M -->|infected| X
  M --> UZ[Unpack ZIP, each entry validated and quarantined]
  UZ --> P[Text layer or OCR]
  P --> QA[Quality verdict per page]
  QA -->|low readability| H[Human review queue]
  QA --> C[Classify, with confidence]
  C -->|low confidence| H
  C --> F[Extract fields with confidence and page]
  F --> CHK[Cross-document and completeness checks]
  CHK --> FD[Findings with evidence]
  H --> FD
  FD --> MC[Maker-checker]
```

## 5. Loan audit and risk flow

```mermaid
flowchart LR
  F1[Verified fields] --> R1[Configured rules]
  R1 --> A{Alert?}
  A -->|no| OK[Passed, recorded]
  A -->|yes| EV[Alert with evidence]
  EV --> RV[Auditor review]
  RV -->|accept| FI[Finding]
  RV -->|override with reason| LG[Logged override]
  FI --> MK[Maker response]
```

## 6. Maker-checker flow

```mermaid
sequenceDiagram
  participant M as Maker
  participant A as API
  participant C as Checker
  participant L as Audit
  M->>A: Respond with evidence
  A->>L: Record response
  A->>C: Task in queue
  C->>A: Approve or return with reason
  A->>A: Refuse if checker equals maker
  A->>L: Record decision
  A-->>M: Returned for rework, if returned
```

## 7. Authentication and authorisation

```mermaid
sequenceDiagram
  participant U as User
  participant S as Streamlit
  participant K as Keycloak
  participant A as FastAPI
  participant D as PostgreSQL
  U->>S: Open workspace
  S->>K: OIDC sign-in
  K-->>S: Token
  S->>A: Request with token
  A->>A: Validate signature, issuer, audience, lifetime
  A->>D: Load roles and organisation scope
  A->>A: Check permission and scope for this resource
  A-->>S: Data or refusal
```

## 8. Data and integration

- **Internal flows:** upload → vault → processing → fields → findings → workflow → reports, each recorded in the audit chain.
- **External (not designed):** core banking (loan master data), KYC providers, credit bureau, notification channel, document management.
- **Pattern for each external link:** a documented contract, a service account with the least rights, data minimisation, logging of every call, and a formal approval before use.
- **Outbound data:** reports and exports only, masked, authorised and logged.

## 9. Deployment considerations (not yet designed)
- Production hosting, network zones, TLS termination, and firewall rules are not in the repository (`docs/production_readiness_gap_report.md` lists them as open).
- Containers are defined in `docker-compose.yaml` for development. The production compose and Dockerfile in the repository are not complete.
- Separate environments are needed: development, test (synthetic data only), and production.

## 10. Open architecture decisions
1. Keep Streamlit or adopt a separate frontend for the executive dashboard.
2. Hosting model and data residency.
3. Key-management service or product for document and backup keys.
4. Which external integrations are in scope.
