# 07 – Implementation Roadmap

**Status:** proposal for approval. No work started.
**Effort:** preliminary person-day ranges, based on the scope in `03` and `04`. Not commitments. They assume one team of experienced engineers and exclude procurement, external approvals and bank-side reviews.

## Phase 0 (prerequisite) – Stabilise
Resolve the Git merge, repair and verify the backup, move the data key out of the user environment, and remove the unresolved access entries. Required before Phase 1 begins on any shared code.
- Effort: 5–10 person-days.

## Phase 1 – Security and platform foundation

| Item | Detail |
|---|---|
| Features | Least-privilege database roles; key custody with escrow; verified Keycloak; backend RBAC and scope on every route; maker-checker enforced in API; TLS; audit-chain integrity check; monitoring of health and failed logins |
| Dependencies | Phase 0; bank decisions on key custody and hosting |
| Reuse | `rbac.py`, `auth.py`, `audit_chain.py`, `ops/db_roles.sql`, `document_crypto.py` |
| New | Role and scope tests; key-management integration; TLS configuration; alert delivery |
| Risks | Breaking existing access during migration to roles; key loss if escrow is incomplete |
| Testing | Authorisation test suite covering every route; key-recovery drill; restore drill |
| Acceptance | No route reachable without permission; key recovered from escrow on a test machine; restore verified |
| Effort | 30–45 person-days |

## Phase 2 – Enterprise Document Intelligence

| Item | Detail |
|---|---|
| Features | API ZIP unpacking through the validator; field confidence; document-type confidence; completeness checks; duplicate links; human verification queue; document access log |
| Dependencies | Phase 1 (access control on documents); test set agreed with the bank |
| Reuse | `extraction.py`, `pdf_quality.py`, `ocr_extractor.py`, `folder_scan`, six-field comparison, Field Review |
| New | Confidence model; page model; verification queue; evidence references for every finding; completeness rules per product |
| Risks | OCR accuracy on scanned and handwritten pages; classification drift; false negatives in completeness |
| Testing | Accuracy on an agreed synthetic set, reported with sample size; regression on existing tests |
| Acceptance | Every field shows value, page and confidence; no automated result labelled verified; accuracy reported |
| Effort | 35–50 person-days |

## Phase 3 – Loan Operations Workflow Automation

| Item | Detail |
|---|---|
| Features | Tasks with owners and due dates; reassignment; escalation; SLA monitoring; rework; closure and archival; reminders (once a channel is approved) |
| Dependencies | Phase 1 roles; Phase 2 evidence for stages |
| Reuse | Findings state machine, history and integrity; review route |
| New | Task model; SLA and escalation engine; reminder service; closure rules |
| Risks | Over-complex stage model; SLA values not yet agreed |
| Testing | Transition tests for each stage; escalation timing tests; approval refusal tests |
| Acceptance | Each transition recorded with actor, time and reason; escalation fires at configured point |
| Effort | 25–35 person-days |

## Phase 4 – Loan Risk and Early Warning

| Item | Detail |
|---|---|
| Features | Configurable indicators from §2 of `03`; alerts; risk history; reviewer override with reason; explanation per alert |
| Dependencies | Phase 2 (verified fields); Phase 3 (alert routing); risk team approval of thresholds |
| Reuse | `rule_engine.py` pattern; `loan_calc.py`; evidence rules once connected |
| New | Indicator model with versions and approvals; alert store; trend store |
| Risks | Threshold values not yet approved; over-reliance on rules without validation |
| Testing | Each indicator has positive and negative test cases; reproducibility from stored inputs |
| Acceptance | Thresholds approved and versioned; each alert reproducible; override impossible without reason |
| Effort | 25–35 person-days |

## Phase 5 – Identity and Security Monitoring

| Item | Detail |
|---|---|
| Features | Login history; failed-login alerts; suspicious-access rules; document and export activity views; privileged-activity view; access review packs with sign-off |
| Dependencies | Phase 1 (identity verified); Phase 2 (document access logging) |
| Reuse | `audit_history.py`, audit events |
| New | Security event store; alert rules; review pack generator; sign-off workflow |
| Risks | Alert fatigue; privacy of monitoring data |
| Testing | Simulated failed logins trigger alerts; access review reproduces from data |
| Acceptance | Alerts delivered to the security team; review signed for the pilot population |
| Effort | 20–30 person-days |

## Phase 6 – Executive Audit Intelligence Dashboard

| Item | Detail |
|---|---|
| Features | Operational KPIs and credit-risk indicators per §5 of `03`; branch and product views; monthly trends; management reports |
| Dependencies | Phases 2–5 for source data; agreed metric definitions |
| Reuse | `mis.py`, `exports.py`, reporting views |
| New | Analytics views; dashboard pages; scheduled report generation |
| Risks | Metrics misread without definitions; performance on large data |
| Testing | Each metric reproduces from its source query; reconciliation to case-level data; load test |
| Acceptance | Every metric shows source and definition; figures reconcile in test |
| Effort | 15–25 person-days |

## Summary

| Phase | Effort range (person-days) |
|---|---|
| 0 Stabilise | 5–10 |
| 1 Security foundation | 30–45 |
| 2 Document intelligence | 35–50 |
| 3 Workflow | 25–35 |
| 4 Risk | 25–35 |
| 5 Security monitoring | 20–30 |
| 6 Executive dashboard | 15–25 |
| **Total (preliminary)** | **155–235** |

These ranges exclude:
- Testing and remediation time beyond the listed testing.
- Penetration testing and independent assurance.
- Hosting, infrastructure and licence costs.
- Bank approvals, legal and compliance reviews, and change-management activity.
- Any external integration (core banking, KYC, bureau, notification channel).

## Suggested implementation order
Phase 0 → Phase 1 → Phase 2 → Phase 3 → Phase 4 → Phase 5 → Phase 6. Phases 4 and 5 can overlap once Phase 2 and Phase 1 are accepted. Phase 6 should start only when source data is trusted.

## Decision gates
- Gate A (after Phase 0): repository clean; backup and restore verified.
- Gate B (after Phase 1): security acceptance signed by the bank's information-security team.
- Gate C (after Phase 2): accuracy accepted by the business owner.
- Gate D (before Phase 4): risk thresholds approved by the risk team.
- Gate E (before any real data): compliance and legal confirmation.
