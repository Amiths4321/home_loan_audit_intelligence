# 01 – Executive Product Vision

**Status:** proposal for management review. Nothing here is implemented.
**Scope:** HeronIDP – Home Loan Audit Workflow, evolved into an enterprise loan intelligence and audit platform.

## 1. Vision

A single, traceable platform in which a home-loan file is ingested, checked, risk-assessed, reviewed by a human, and reported on, with every step recorded and every decision made by an accountable person.

## 2. Problem

- Loan files are document-heavy and checked by hand.
- The same checks are repeated for every file, with different levels of care.
- Exceptions, responses and decisions are not consistently recorded in one place.
- Management has limited visibility of backlog, turnaround and recurring exceptions.

## 3. Product principles

1. **Human decides.** The platform detects, explains and records. Approval and rejection remain with accountable people. No autonomous lending decision.
2. **Evidence for everything.** Every finding and alert references the source document and page.
3. **Backend enforces control.** A hidden button is not a control. Authorisation, maker-checker separation and audit recording are enforced by the API.
4. **Transparent rules first.** Risk and audit rules are explicit, configurable and reviewable. AI is optional and used only for explanation.
5. **Shared services, not silos.** The five modules share authentication, documents, workflow and audit.

## 4. The five modules

| Module | Purpose |
|---|---|
| 1. Enterprise Document Intelligence | Ingest, classify, extract, and cross-check documents with confidence and evidence |
| 2. Loan Risk and Early Warning | Configurable rule-based indicators and alerts for reviewer attention |
| 3. Identity and Security Monitoring | Access control evidence, login and access history, security events, access reviews |
| 4. Loan Operations Workflow | Assignment, maker-checker, escalation, SLA, rework, closure |
| 5. Executive Audit Intelligence | Operational and credit-risk dashboards and management reports |

## 5. Current position

HeronIDP today is a **prototype with a substantial core**: document intake and validation code, OCR and extraction code, a six-field cross-document comparison, a findings workflow, an audit trail and a Streamlit workspace. Much of this is implemented in code but **not yet verified at runtime**. Several enterprise foundations (least-privilege database access, verified authentication, tested backup and restore, key custody) are open. See `02_Current_System_Assessment.md`.

## 6. Value proposition (qualitative)

- More consistent checking across files, because the same rules run every time.
- Traceability: who did what, when, and on what evidence.
- Earlier visibility of exceptions and backlog for management.
- Reviewers spend time on judgement rather than on locating fields.

**No quantified benefit is claimed.** Effort, accuracy and turnaround improvements must be measured in a controlled pilot before any figure is quoted.

## 7. Success criteria (to be agreed)

- Pilot on an agreed synthetic test set with measured extraction and finding accuracy.
- Zero backend authorisation bypasses in security testing.
- Every automated finding carries evidence references.
- Backup restore verified and timed.
- Management sign-off on the risk thresholds and SLA values.

## 8. Out of scope for this vision

- Automated approval or rejection of loans.
- Any production use with real borrower data before the security, privacy and compliance steps in `06_Security_and_Compliance_Readiness.md` are complete.
- Integration with external systems that are not yet designed or approved.

## 9. Decisions requested from management

1. Endorse the principle that humans make all lending and audit decisions.
2. Nominate a business owner and a risk owner for thresholds and SLAs.
3. Approve the phased approach in `07_Implementation_Roadmap.md`.
4. Confirm the scope of external integrations (see `04_Target_Architecture.md`).
