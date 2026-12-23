# 08 – UI and UX Blueprint

**Status:** proposal. No screens were built or captured for this document.

## 1. Design principles
- **Consistency with HeronIDP today:** navy, white and teal palette; clear tabs; plain language.
- **Show evidence next to every claim.** A finding always links to its page.
- **Separate automated from verified.** Every value carries a status badge.
- **No hidden controls as security.** Disabled actions show the reason.
- **Mask by default.** Identifiers appear in part; full view needs permission and is logged.

## 2. Navigation

| Section | Purpose | Roles |
|---|---|---|
| Executive overview | Portfolio health and trends | Executive, auditor |
| Loan portfolio | Cases list, filters, status | Maker, checker, auditor, supervisor |
| Document intelligence | Upload, classification, fields, completeness | Maker, auditor |
| Audit findings | Findings, evidence, history | Auditor, maker, checker |
| Risk monitoring | Indicators, alerts, overrides | Auditor, risk officer |
| Workflow tasks | My tasks, team queue, SLA | Maker, supervisor |
| Maker-checker queue | Items awaiting response or decision | Maker, checker |
| Identity and security | Logins, failed attempts, access reviews | Security officer, administrator |
| Reports | Generate and download reports | Auditor, executive |
| Administration | Thresholds, workflow stages, roles | Administrator (with approvals) |

## 3. Key screens

### 3.1 Executive overview
- **KPI tiles:** files processed, pending files, completed audits, critical and high findings, SLA breaches, average turnaround. Each tile links to its source view.
- **Charts:** monthly trend (lines), risk distribution (stacked bars), deficiency by document type (bars), branch comparison (table with sparkline).
- **Filters:** period, branch, product, region.

### 3.2 Loan portfolio
- Table: case reference, branch, product, status, stage, owner, age, next due date.
- Filters: status, stage, owner, branch, SLA state.
- Row opens the case workspace.

### 3.3 Document intelligence
- Document list with type, status (Detected / Needs review / Verified / Rejected), version and pages.
- Field panel: value (masked), confidence, page reference, and a "verify" or "correct" action with a reason field when correcting.
- Page viewer with highlighted source region.
- Completeness checklist with missing items highlighted.

### 3.4 Audit findings
- Findings table: severity, rule, document, status, owner, due date.
- Detail: evidence list (document, page, excerpt reference), maker responses, checker decisions, history timeline.

### 3.5 Risk monitoring
- Alerts list: indicator, severity, application, date, status.
- Detail: rule version, inputs, explanation, evidence, override button (requires reason).
- Trend chart per indicator.

### 3.6 Workflow tasks
- My tasks: due today, overdue, upcoming.
- Team queue (supervisor): assign, reassign (reason required), escalate.
- SLA view: stage, target, actual, breaches.

### 3.7 Maker-checker queue
- Two tabs: awaiting response (maker), awaiting decision (checker).
- Decision panel: approve or return; reason required on return; the maker's own items cannot be decided by that user (shown as disabled with reason).

### 3.8 Identity and security
- Login history by user; failed attempts with alert state.
- Document access and export log.
- Access review pack with reviewer sign-off.

### 3.9 Reports
- Report catalogue, parameters, generate, status, download.
- Downloads logged; identifiers masked unless authorised.

### 3.10 Administration
- Risk thresholds with version history and approver.
- Workflow stages and owners.
- Roles and scopes (read-only for most administrators; changes require approval).

## 4. Key user journeys

**Maker (intake to response)**
1. Open portfolio → create or open case.
2. Upload documents → watch status.
3. Review fields; flag low-confidence items.
4. Respond to findings with evidence; submit for checking.

**Checker (decision)**
1. Open maker-checker queue.
2. Open finding → review evidence and response.
3. Approve, or return with reason.

**Auditor (review and alerts)**
1. Executive overview → critical findings.
2. Risk monitoring → open alert → check evidence.
3. Raise or accept a finding; or override with reason.

**Security officer**
1. Identity view → failed-login alerts.
2. Access review pack → sign-off.

## 5. Charts and tables
- Use the same colour for the same meaning everywhere: navy for total, teal for on track, amber for needs attention, red for critical.
- Each chart has a title, unit, period and source note.
- Tables are sortable and filterable; exports carry the filter used.

## 6. Accessibility and responsiveness
- Contrast meets accessibility guidance (to be checked against the bank's standard).
- Keyboard navigation for all actions.
- Designed for desktop first; tablet view for reviewers.

## 7. Content rules
- Plain language; no unexplained jargon.
- Errors say what happened and what to do.
- No example identifiers in screenshots unless synthetic.
