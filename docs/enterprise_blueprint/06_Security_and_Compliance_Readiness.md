# 06 – Security and Compliance Readiness

**Status:** readiness checklist with evidence from the repository. Nothing here certifies compliance. Items marked **legal** need confirmation by the bank's legal and compliance teams before reliance.

**Rechecked (read-only), 2026-12-22.** Each open item below records its current state.

## 1. Previously identified concerns, rechecked

| Concern | Current state | Status |
|---|---|---|
| Plaintext encryption key | `HERON_DATA_KEY` is set in the **user** environment; not in Machine scope; value is plain text | **Open (P0)** |
| Key escrow and custody | No escrow; no key-management service | **Open** |
| Database superuser access | Application connects as `postgres` | **Open** |
| Least-privilege role | Defined in `ops/db_roles.sql`; not in use | **Open** |
| Backup schedule | Task Ready; points to `C:\HeronIDP\scripts\backup_heronidp.ps1`, which does not exist | **Open** |
| Restore validation | No database or vault restore verified | **Open** |
| Backup encryption | Only dump is unencrypted; `HERON_BACKUP_KEY` not set | **Open** |
| Vault consistency | Mixed plaintext and encrypted objects | **Open** |
| Access control on project | Explicit sandbox Modify removed from root; inherited read via Desktop remains; two unresolved SIDs retain Modify | **Partly closed** |
| Service account | `svc-heronidp` exists; no folder rights; logon rights not verified | **Open** |
| Production authentication | Keycloak code present; not verified live; development bypass used locally | **Open** |

## 2. Readiness checklist

| Area | Requirement | Evidence in repository | Status |
|---|---|---|---|
| Authentication | Verified OIDC with signature, issuer, audience and lifetime checks | `auth.py` | Not verified |
| Authorisation | Every route checks permission and scope | `rbac.py`; route-level coverage not confirmed | Not verified |
| Role segregation | Maker and checker differ; administrators do not approve own work | Findings state machine | Not verified |
| Maker-checker enforcement | API refuses approval by maker | Not confirmed | Not verified |
| Encryption at rest | Documents AES-256-GCM; backups Fernet | `document_crypto.py`, `db_backup.py` | Implemented; key custody open |
| Encryption in transit | TLS for all external and internal paths | Local certificate only | **Not in place** |
| Secret management | No secrets in `.env` or user environment | `.env` holds database password; user environment holds data key | **Open** |
| Document access control | Per-document authorisation and logging | Not confirmed | Not verified |
| Malware scanning | Every upload scanned before acceptance | ClamAV in API path; dashboard ZIP entries unconfirmed | Partial |
| Audit log integrity | Hash chain verified on schedule | `audit_chain.py`; not run | Not verified |
| Database least privilege | Separate application, migration, reporting, backup roles | Designed, not applied | **Open** |
| Backup | Scheduled, encrypted, verified, off-site | Designed; broken | **Open** |
| Disaster recovery | Documented and tested recovery time | Recovery time unset (`ops/OPERATIONS_PLANS.md`) | **Open** |
| Monitoring and alerting | Alerts delivered to a responsible team | Metrics exist; alert delivery not configured | **Open** |
| Vulnerability management | Dependency scanning and patch process | Not in repository | **Open** |
| Penetration testing | Independent test before production | Not done | **Open** |
| Performance and load testing | Measured against expected volume | Not done | **Open** |
| Data retention and deletion | Approved schedule; deletion procedure | Retention periods undecided (`ops/OPERATIONS_PLANS.md`) | **Open** |
| Privacy | Personal data minimised, masked, justified | Identifiers visible in some screens and reports | **Open** |
| Incident response | Plan, roles, contacts, reporting timelines | Not in repository | **Open** |
| Business continuity | Continuity plan and RTO/RPO | RTO and RPO unset | **Open** |
| Compliance review | Mapping to applicable rules | Not started | **Open** |

## 3. Regulatory context

Confirm each item with the bank's compliance team before relying on it.

| Item | Type | Relevance |
|---|---|---|
| RBI Master Direction on IT Governance, Risk, Controls and Assurance Practices (2023) | **Legal** (regulator direction; confirm applicability to the bank) | Governance, access, change, backup and audit expectations |
| RBI directions on outsourcing of IT services | **Legal** (confirm) | Applies if any external provider hosts or processes data |
| Digital Personal Data Protection Act, 2023 | **Legal** (confirm commencement and rules status) | Consent, purpose limitation, retention, breach notification, data-principal rights |
| CERT-In Directions (2022) on incident reporting and log retention | **Legal** (confirm) | Reporting of cyber incidents and retention of logs |
| Aadhaar Act, 2016 and regulations | **Legal** (confirm) | Limits on storing and displaying Aadhaar numbers; masking required |
| RBI KYC Master Direction | **Legal** (confirm) | Which KYC evidence may be held and for how long |
| Information security standard (for example ISO/IEC 27001) | **Recommendation** | Framework for controls; not a legal requirement unless the bank adopts it |
| Secure coding and penetration testing practice | **Recommendation** | Good practice before production |

**Not stated here:** specific retention periods, thresholds, notification timelines or certification status. These are for the compliance team to determine and must not be assumed.

## 4. Controls to enforce in the backend

- Permission check on every route, not only in the interface.
- Scope check on every read and write (loan, branch, region, zone).
- Maker-checker check on approval.
- Per-document authorisation for view, download and export.
- Reason required for every override and reassignment.
- Audit records cannot be altered through the application.
- Rate limiting on authentication endpoints (edge or application).

## 5. Data protection design
- **Minimise:** store only fields the audit needs.
- **Mask:** PAN, Aadhaar (if permitted), account numbers and mobile numbers shown in part only.
- **Retain:** per approved schedule; deletion job with audit record.
- **Export:** authorised, logged, masked by default.
- **Test data:** synthetic only. No real borrower data in development or test.

## 6. Priority actions before any pilot with real data
1. Move `HERON_DATA_KEY` to a secure store under the service account; escrow with two custodians.
2. Move the application to a least-privilege database role.
3. Repair and verify the scheduled backup; complete one restore test for database and vault.
4. Resolve the Git merge and the remaining unresolved access entries.
5. Verify Keycloak against a live instance and remove the development bypass from any shared environment.
6. Set up TLS for all paths.
7. Complete the penetration test and a privacy review.
8. Obtain compliance and legal confirmation of the items in §3.
