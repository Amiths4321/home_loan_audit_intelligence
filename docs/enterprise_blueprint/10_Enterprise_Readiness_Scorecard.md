# 10 – Enterprise Readiness Scorecard

**Scale:** 0 = absent · 1 = designed · 2 = partly built · 3 = built, not verified · 4 = built and verified in a test · 5 = verified in production-like conditions.

**Basis:** repository evidence and the read-only checks recorded in `02` and `06`. No score is above 3 unless a runtime test is recorded. No production scores are given because no production-like test has been run.

| Area | Score | Evidence | Main limitation |
|---|---|---|---|
| Document intake and validation | 3 | Validation, quarantine and scan code; not run end to end | Runtime; ZIP entry scanning |
| OCR and extraction | 2 | Extraction code; OCR not measured | Accuracy and handwriting |
| Cross-document checks | 3 | Six-field comparison in code | Narrow field set; not run on packs |
| Findings and maker-checker | 3 | State machine, routes, history | Role enforcement unverified |
| Audit trail | 3 | Append-only design; hash chain code | Integrity check not run |
| Risk engine | 0 | None | Not built |
| Workflow automation | 1 | Findings state only | Tasks, SLA, escalation not built |
| Identity and access | 2 | RBAC and token code | Live Keycloak unverified; backend enforcement unproven |
| Key management | 1 | Encryption designed | Plain-text key in user environment; no escrow |
| Database security | 1 | Least-privilege role designed | Superuser in use |
| Backup and recovery | 1 | Scripts exist | Broken schedule; no restore verified |
| Monitoring and alerting | 1 | Metrics code | No alert delivery |
| Reporting and dashboards | 2 | MIS and report code; case tabs | No executive dashboard |
| Test coverage | 2 | 50 test files | Not re-run for this assessment |
| Repository hygiene | 1 | Source present | Merge open; 34 unmerged paths |
| Privacy and data protection | 1 | Masking not consistent | Identifiers visible; retention undecided |
| Compliance evidence | 0 | None | Not started |
| Operational runbooks | 2 | Operations and backup documents | Not tested |

## Overall reading

| Dimension | Reading |
|---|---|
| Core workflow code | Substantial and coherent |
| Verified operation | Limited |
| Security foundations | Partly designed; several open items with direct data risk |
| Recovery | Not proven |
| Enterprise features | Largely to be built |

**Conclusion:** the platform is an advanced prototype. It is not ready for production use with real borrower data. The highest-value next steps are the Phase 0 items in `07`, then a verified end-to-end run on a synthetic test set.

## Score movement targets (proposed)

| Area | Target after Phase 1 | Target after Phase 2 |
|---|---|---|
| Identity and access | 4 | 4 |
| Key management | 4 | 4 |
| Database security | 4 | 4 |
| Backup and recovery | 4 | 4 |
| Document intelligence | 3 | 4 |

These targets are proposals. Each must be earned by a recorded test.
