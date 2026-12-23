# 09 – Feature Gap Matrix

**Status key:** ✔ implemented in code · ◐ partial · ✖ not implemented · ⧖ external.
**Verification key:** R = verified at runtime · C = code only · — = not verified.

| # | Feature | Module | Current | Verification | Gap | Target phase |
|---|---|---|---|---|---|---|
| 1 | PDF intake (dashboard) | Doc intelligence | ✔ | C | Runtime not run | 2 |
| 2 | PDF and ZIP intake (API) | Doc intelligence | ◐ ZIP stored as one file | C | Unpack through validator | 2 |
| 3 | ZIP validation | Doc intelligence | ✔ | C (unit tests) | Re-run tests | 0 |
| 4 | Malware scan (API) | Doc intelligence | ✔ | C | Test with real file | 0 |
| 5 | Malware scan (dashboard ZIP entries) | Doc intelligence | ◐ | — | Confirm scanning of entries | 2 |
| 6 | SHA-256 and quarantine | Doc intelligence | ✔ | C | Runtime test | 2 |
| 7 | DOCX, XLSX, CSV, TXT | Doc intelligence | ◐ | — | Verify on real files | 2 |
| 8 | Text extraction (PyMuPDF) | Doc intelligence | ✔ | C | Verify | 2 |
| 9 | OCR (Tesseract) | Doc intelligence | ◐ | — | Accuracy measurement | 2 |
| 10 | Handwriting and red-ink | Doc intelligence | ✖ | — | Human review task | 2 |
| 11 | Page quality | Doc intelligence | ✔ | C | Verify | 2 |
| 12 | Document classification | Doc intelligence | ◐ | — | Accuracy; confidence | 2 |
| 13 | Field extraction | Doc intelligence | ◐ | — | Coverage; confidence | 2 |
| 14 | Field confidence stored | Doc intelligence | ✖ | — | Add | 2 |
| 15 | Field review and corrections | Doc intelligence | ✔ | — | Runtime | 2 |
| 16 | Six-field cross-document check | Doc intelligence | ✔ | — | Extend fields | 2 |
| 17 | Salary cross-check | Risk | ✖ | — | Add to fields | 2 / 4 |
| 18 | Completeness checks | Doc intelligence | ◐ (rules not connected) | C | Connect | 2 |
| 19 | Duplicate detection | Doc intelligence | ◐ | C | Store links; display | 2 |
| 20 | Missing-document rules | Doc intelligence | ◐ | C (tests only) | Connect to uploads | 2 |
| 21 | Evidence reference per finding | Doc intelligence | ◐ | — | Mandatory | 2 |
| 22 | Document version history | Doc intelligence | ◐ | — | Expose; verify | 2 |
| 23 | Document access log | Security | ◐ | — | Per view and download | 1 / 5 |
| 24 | Findings lifecycle | Workflow | ✔ | C | Runtime | 3 |
| 25 | Maker response | Workflow | ✔ | C | Runtime | 3 |
| 26 | Checker decision | Workflow | ✔ | C | Maker-equals-checker refusal in API | 1 / 3 |
| 27 | Findings integrity | Security | ✔ | C | Scheduled check | 1 |
| 28 | Task owners and due dates | Workflow | ✖ | — | Add | 3 |
| 29 | Reassignment | Workflow | ✖ | — | Add | 3 |
| 30 | Escalation | Workflow | ✖ | — | Add | 3 |
| 31 | SLA monitoring | Workflow | ✖ | — | Add | 3 |
| 32 | Reminders | Workflow | ✖ | — | Needs notification channel | 3 (external) |
| 33 | Closure and archival | Workflow | ✖ | — | Rules to agree | 3 |
| 34 | Risk indicators | Risk | ✖ | — | Build | 4 |
| 35 | Risk thresholds with approval | Risk | ✖ | — | Build | 4 |
| 36 | Early-warning alerts | Risk | ✖ | — | Build | 4 |
| 37 | Override with reason | Risk | ✖ | — | Build | 4 |
| 38 | Loan rules (LTV, FOIR) | Risk | ◐ (not connected) | C | Connect to verified data | 4 |
| 39 | RBAC in code | Security | ✔ | C | Enforce in every route | 1 |
| 40 | Keycloak sign-in | Security | ◐ | — | Verify live | 1 |
| 41 | Development bypass removal | Security | ◐ | — | Enforce per environment | 1 |
| 42 | Least-privilege database role | Security | ✖ (designed) | — | Apply | 1 |
| 43 | Key custody and escrow | Security | ✖ | — | Build process | 1 |
| 44 | Login history | Security | ◐ | — | Store and show | 5 |
| 45 | Failed-login alerts | Security | ✖ | — | Build | 5 |
| 46 | Suspicious-access rules | Security | ✖ | — | Build | 5 |
| 47 | Privileged-activity view | Security | ✖ | — | Build | 5 |
| 48 | Access review and sign-off | Security | ✖ | — | Build | 5 |
| 49 | Audit chain integrity check | Security | ✔ | C | Schedule and run | 1 |
| 50 | Backup (scripts) | Operations | ✔ | C | Verified run | 0 |
| 51 | Scheduled backup | Operations | ✖ (broken) | — | Repair | 0 |
| 52 | Restore verification | Operations | ✖ | — | Run drill | 0 / 1 |
| 53 | Backup encryption | Operations | ✖ (key not set) | — | Set and escrow | 0 / 1 |
| 54 | Off-site backup | Operations | ✖ | — | Decide and build | 1 |
| 55 | TLS | Security | ✖ | — | Configure | 1 |
| 56 | Monitoring and alert delivery | Operations | ◐ | — | Build | 1 |
| 57 | Executive KPIs | Dashboard | ✖ | — | Build | 6 |
| 58 | Credit-risk dashboard | Dashboard | ✖ | — | Build | 6 |
| 59 | Management reports | Dashboard | ◐ (MIS) | C | Extend | 6 |
| 60 | Ask Heron AI | Assist | ◐ | — | Verify; optional | Later |
| 61 | Test suite | Quality | ✔ | Not re-run | Re-run; coverage report | 0 |
| 62 | Repository state | Quality | ✖ (merge open) | Verified | Resolve | 0 |
| 63 | Access to project root | Security | ◐ (sandbox entry removed; read remains) | Verified | Decide on Desktop read | 0 |
| 64 | Unresolved SIDs | Security | ✖ | Verified | Identify and remove | 0 |
| 65 | Production hosting | Operations | ✖ | — | Design | 1 |

## Summary

| Module | Implemented in code | Partial | Not implemented |
|---|---|---|---|
| Document intelligence | 6 | 12 | 2 |
| Workflow | 3 | 0 | 6 |
| Risk | 0 | 1 | 4 |
| Security and identity | 3 | 4 | 6 |
| Operations and backup | 1 | 1 | 4 |
| Dashboard | 0 | 1 | 2 |

Counts are indicative; each row should be re-checked before the matrix is used for planning.
