# 03 – Enterprise Module Specifications

**Status:** specification for review. Not implemented.
**Convention:** *existing* means a building block is in the repository (see `02_Current_System_Assessment.md`). *New* means it must be built. Numeric thresholds are **configurable placeholders**, to be set and approved by the bank's risk team. None is assumed.

---

## Module 1 – Enterprise Document Intelligence

### 1.1 Purpose
Turn a loan file into classified, extracted, cross-checked evidence. Automation proposes; a human verifies.

### 1.2 Capabilities

| Capability | Existing building block | New work |
|---|---|---|
| Multi-format ingestion (PDF, DOCX, XLSX, CSV, TXT, images) | Supported-type list; extractors | Verify each type on real files |
| ZIP package processing | Dashboard unpacks ZIP; API stores ZIP as one file | API unpacks through the same validator; each entry quarantined and scanned |
| Scanned PDF and image OCR | Tesseract path | Accuracy measurement on an agreed set |
| Document classification | `classify_document_text()` | Confidence per document; route low confidence to human |
| Field confidence | Not stored | Store per-field confidence and page reference |
| Cross-document verification | Six-field comparison | Extend to salary and other approved fields |
| Completeness checks | Evidence rules (not connected) | Connect to uploads; per-product checklist |
| Duplicate detection | SHA-256 at upload; PDF page duplicates | Store duplicate links; display in case |
| Missing-document detection | Evidence rules (not connected) | As above |
| Handwriting and annotation review | None | Human review task (see §1.4) |
| Red-ink remarks and corrections | None | Human review task |
| Evidence references | Findings carry page and evidence text | Mandatory for every automated result |
| Human verification of low-confidence fields | Field Review tab | Verification queue |
| Document version history | `case_document_versions` table | Expose in UI; verify |
| Document audit trail | Audit events | Record view, download and correction per document |

### 1.3 Document types

| Document | Evidence expected | Notes |
|---|---|---|
| Loan application | Application form | Classification exists |
| PAN and identity | PAN and identity proof | Mask identifiers in all screens and exports |
| Aadhaar or permitted KYC | Only the form the bank is permitted to hold | Policy decision required before any storage (see `06`) |
| Salary slips | Income evidence | Not in comparison today |
| Bank statements | Salary credits | Not in rules today |
| Form 16 and ITR | Tax income evidence | Not in rules today |
| Employment verification | Employer confirmation | Classification only |
| Property valuation | Valuation report | Rule `EVD-PRE-003` exists, not connected |
| Legal verification | Legal opinion | Rule `EVD-PRE-002` exists, not connected |
| Technical inspection | Inspection report | No rule |
| Sanction letter | Sanction terms | Extractor exists |
| Loan agreement | Agreed terms | Extractor exists |

### 1.4 Handwriting, annotations and corrections
Not implemented. Recommended treatment: a page with low OCR readability (existing quality verdict) is flagged for human review. The reviewer records what they see (for example "remark present", "correction present") and the decision. Automatic handwriting recognition is out of scope until a validated test set and approval exist.

### 1.5 Automated detection versus human verification

| State | Set by | Meaning |
|---|---|---|
| Detected | System | Automation found a candidate value or item |
| Needs review | System | Low confidence, low readability or conflict |
| Verified | Human reviewer only | Reviewer confirmed the value against source |
| Rejected | Human reviewer only | Reviewer found it wrong, with reason |

The system must never set *Verified*.

### 1.6 Acceptance criteria
- Each supported type processed from upload to extracted field in a test environment.
- Every field shows value, page reference and confidence.
- Accuracy measured on the agreed test set and reported with its sample size.
- No automated result is presented as verified.

---

## Module 2 – Loan Risk and Early Warning

### 2.1 Principle
A transparent, rule-based engine that explains and alerts. It does not approve or reject. Each indicator is configurable, versioned and approved.

### 2.2 Indicators

| Rule | Required inputs | Logic | Severity | Evidence | Alert trigger | Human review |
|---|---|---|---|---|---|---|
| Income inconsistency | Declared income; income documents | Difference between declared and documented income | High | Both sources | Difference above `[threshold to be set]` | Required |
| Salary discrepancy | Salary slips; bank credits | Stated salary against credits, over a period | High | Statement and slip pages | Above `[threshold to be set]` | Required |
| Bank statement anomaly | Statement transactions | Defined patterns (rules to be agreed) | Medium | Statement page | `[rule to be defined]` | Required |
| EMI affordability | Income; existing and proposed EMI | Obligation ratio against bank limit | High | Calculation inputs shown | Above `[bank limit]` | Required |
| Loan amount and tenure consistency | Sanction; agreement; schedule | Values agree across documents | High | Both documents | Any disagreement | Required |
| Missing or expired documents | Checklist; document dates | Item absent, or outside validity | High | Checklist row | Absent, or expired `[validity to be set]` | Required |
| Employment exception | Employment verification | Not received or not confirmed | High | Verification page | Not confirmed | Required |
| Valuation and legal exception | Valuation; legal report | Missing, unsigned or outside validity | High | Document page | Missing or invalid | Required |
| Policy deviation | Policy table (configurable) | Terms outside policy | Critical | Policy reference and terms | Outside `[policy]` | Required with reason |
| High-risk audit finding | Findings | Severity High or Critical | Critical | Finding evidence | Severity threshold | Required |

### 2.3 Features
- Configurable thresholds, with approver, date and version recorded.
- Early-warning alerts with evidence references.
- Risk history per case and trend per branch and product.
- **Reviewer override** only with a written reason. Logged, visible to the checker, and reported.
- Explanation for each alert in plain language, built from the rule and its inputs.

### 2.4 Acceptance criteria
- Every alert reproducible from stored inputs and rule version.
- Override impossible without a reason.
- Thresholds changeable only by an authorised approver, with history.

---

## Module 3 – Identity and Security Monitoring

### 3.1 Scope
Authentication, role-based access, segregation, access history, security events, and periodic access review.

### 3.2 Features

| Feature | Existing | New |
|---|---|---|
| Authentication | Keycloak OIDC code in `auth.py` | Verify live; remove development bypass from shared environments |
| RBAC | `rbac.py` | Enforce on every API route |
| User and group management | Keycloak | Read claims only; administration stays in Keycloak |
| Maker-checker segregation | Findings state machine | Reject approval by the maker |
| Privileged activity monitoring | Audit events | Administrator activity view |
| Login history | Failed-login query | Login event store |
| Failed-login alerts | None | Threshold `[to be set]` |
| Suspicious access | None | Rules: unusual access volume; off-hours access |
| Session management | Logout deny-list in `auth.py` (to verify) | Idle timeout; revocation |
| Document access history | Partial | Every view and download |
| Download and export activity | Partial | Every export, with user and filters |
| Admin activity log | Audit events | Dedicated view |
| Security incident dashboard | None | Built on audit data |
| Access review and certification | None | Periodic report of users, roles, organisations; reviewer sign-off |

### 3.3 Controls enforced in the backend (not the UI)
- Authentication and permission check on every route.
- Loan and branch scope check on every read and write.
- Maker-checker check on approval.
- Per-document authorisation for view and download.
- Authorised, logged exports.
- Reason required and logged for overrides.
- Audit records not modifiable through the application.

### 3.4 Acceptance criteria
- Authorisation tests cover every route; no bypass found.
- Access review produced and signed for the pilot population.

---

## Module 4 – Loan Operations Workflow

### 4.1 Stages

| Stage | Owner | Existing | New |
|---|---|---|---|
| File intake | Maker | Partial | Create case with branch and product |
| Document collection | Maker | Partial | Per-product checklist; outstanding items |
| Document verification | Auditor | Partial | Field confirmation |
| Audit review | Auditor | Partial | Findings raised |
| Risk assessment | Auditor | None | Module 2 output |
| Finding assignment | Supervisor | None | Owner and due date |
| Maker response | Maker | Implemented | Evidence required |
| Checker approval | Checker | Implemented | Approve or return with reason |
| Escalation | System | None | Rule-based, configurable |
| Rework and resubmission | Maker | Implemented | History kept |
| SLA monitoring | System | None | Due dates per stage (bank to set) |
| Reminders | System | None | Requires a notification channel (external) |
| Reassignment | Supervisor | None | With reason |
| Closure and archival | Checker | None | Closure rules; retention (bank to decide) |
| Workflow history | System | Partial | Every transition timestamped and attributed |

### 4.2 Configurable items
Stage order, owner role per stage, escalation rules, approval-reason lists, SLA durations.

### 4.3 Enforcement
The approval endpoint verifies role, scope and that the approver is not the maker. The frontend state alone is never treated as an approval.

### 4.4 Acceptance criteria
- Each transition recorded with actor, time and reason.
- Escalation fires at the configured point in a test.
- Attempts to approve as maker or out of scope are refused by the API.

---

## Module 5 – Executive Audit Intelligence Dashboard

### 5.1 Separation
- **Operational KPIs:** volume, backlog, turnaround, SLA, queue, bottlenecks, branch and product performance.
- **Credit-risk indicators:** risk distribution, critical and high findings, deficiency trends, repeat exceptions.
- **Security indicators:** failed logins, privileged activity, access exceptions.

### 5.2 Metric definitions

| Metric | Source | Calculation |
|---|---|---|
| Files processed | `audit_cases` | Count of cases opened in period |
| Pending files | `audit_cases.status` | Count not closed |
| Completed audits | `audit_cases.status` | Count closed in period |
| Average turnaround | Case open and close timestamps | Mean of (close − open), closed cases |
| SLA breaches | Stage due dates | Count of stages past due and not complete |
| Maker-checker queue | Findings state | Count awaiting response or review, by owner |
| Critical and high findings | Findings severity | Count by severity and period |
| Risk distribution | Module 2 output | Count per risk band |
| Deficiency trend | Findings by document type | Count per type per month |
| Repeat exceptions | Findings by rule and branch | Same rule in more than one case, count per branch |
| Branch and product performance | Case branch and product | Counts and turnaround per group |
| Operational bottlenecks | Stage durations | Mean and count of time per stage |
| User activity | Audit events | Count per user per period |

### 5.3 Reports
Downloadable management reports. Each export is authorised, logged and masks identifiers.

### 5.4 Acceptance criteria
- Each metric reproduces from its source with a documented query.
- No metric displayed without a source and calculation.
- Figures reconcile with case-level data in a test.
