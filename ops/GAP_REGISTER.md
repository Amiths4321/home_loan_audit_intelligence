# HeronIDP production-readiness gap register (2026-12-15)

Statuses: **C** complete and verified · **I** implemented but not verified · **P** partially implemented · **N** not implemented · **B** blocked by external action/approval.
"Verified" = an automated test that was actually run, or an observed run recorded in `PRODUCTION_READINESS_FINAL_REPORT.md`.
Test counts: full suite 291 collected; 290 passed, 1 failed *only* under the stub Redis used for this run (passes against a real unreachable broker when run alone). Real Redis was unavailable (Docker Desktop engine hung), so every test that imports the app ran against a stub Redis - **real-Redis PKCE login is NOT VERIFIED in this run**.

| # | Requirement | Status | Code | Works now | Missing / next | Evidence |
|---|---|---|---|---|---|---|
| 1a | PDF integrity / corrupt / encrypted / empty detection | C | `src/documents/pdf_quality.py` | Detects empty, non-PDF, corrupt, encrypted, oversize | - | `tests/test_pdf_quality.py` (11) |
| 1b | Readability score, blank/garbled/scanned pages, missing pages ("Page X of Y"), duplicate pages/documents | C | same | per-page kind, doc verdict, missing + duplicate lists | Pages without footers cannot be checked for gaps (limitation) | same |
| 1c | Table extraction + coordinates | C | `extract_tables`, `extract_words_with_coordinates` | pdfplumber tables with bbox; word boxes | OCR-page coordinates not provided | same |
| 1d | OCR of scanned PDFs | I | `_ocr_scanned_page` (existing) | Existing tests (`test_ocr_evidence`) pass | Accuracy on a real scanned corpus NOT VERIFIED | |
| 1e | Shown in UI | I | `render_document_quality` (Documents tab) | Renders in AppTest | Not seen in a live browser session | `test_audit_dashboard_ui.py` |
| 2 | Borrower / co-borrower extraction with evidence | C | `app_v3_themed.extract_core_loan_fields`, `src/audit_engine/parties.py` | Line/table aware, negatives, page+evidence+confidence | `parties.py` is not yet wired into the field-review UI (the six-field extractor is) | `test_name_extraction_negative.py` (11), `test_parties.py` (14) |
| 2b | DOB, address, loan reference with evidence | I | `parties.py` | extracted only when attributable to a party | UI wiring; real-document accuracy NOT VERIFIED | `test_parties.py` |
| 3 | Multiple co-borrowers, guarantors, roles, identity reconciliation | I | `parties.py` | roles BORROWER/CO_BORROWER/GUARANTOR, initials/ordering, role conflicts, corroboration | not wired into UI/DB; no persisted party table | `test_parties.py` |
| 4a | SHA-256, unique constraint, duplicate-safe concurrent upload | C | `heron_pg.py` UNIQUE + `ON CONFLICT DO NOTHING` | 12 racing inserts -> 1 row; 8 distinct -> 8 | - | `test_document_versions.py` |
| 4b | Version history immutable | C* | revision `d7a2f4c18e55`, `heron_pg.apply_schema` | UPDATE/DELETE blocked by trigger on a fresh DB and after running the revision | **Not applied to `heronidp_migrated` or the candidate.** Operator must run `alembic upgrade head` on the candidate before cut-over (additive, no data change) | `test_document_versions.py` |
| 4c | Version comparison | C | `src/documents/version_compare.py` | page-level changed/added/removed, unreadable -> not "unchanged" | not exposed in UI | `test_document_versions.py` |
| 5 | Clean DB migration, alembic check, data copy, archive import, backup/restore | C | `scripts/*`, migrations | 14/14 candidate checks; backup+restore drill passes (container) | cut-over awaits operator approval | final report §C |
| 6 | Audit dashboard: user/case/date/event filters, export | C | `src/reporting/audit_history.py`, `render_audit_dashboard` ("Audit Trail" tab) | filters, summary, formula-safe CSV, UTC, read-only, non-privileged users limited to current case | not viewed in a live browser | `test_audit_history.py` (12), `test_audit_dashboard_ui.py` (5) |
| 7a | Findings record: 13 fields, severity, maker-checker, human-only decisions | I | `src/audit_engine/findings.py` | validation, severity mapping, immutable history, AI/maker refused | **not persisted and not wired**: the existing `manual_findings` / `finding_workflow` tables lack source page, confidence, limitations, financial impact, closure. Needs an approved schema migration | `test_findings_model.py` (21) |
| 7b | Existing finding review API maker-checker | C | `src/api/finding_workflow.py` | existing tests | | `test_finding_workflow*.py` |
| 8a | Keycloak login/PKCE/roles/branch scope/per-user case isolation | I | `app_v3_themed.authenticate`, `src/security/auth.py` | tests pass with stub Redis | real Keycloak + real Redis NOT VERIFIED; `UnboundLocalError` could not be reproduced (traceback needed) | `test_keycloak_auth.py`, `test_pkce_redis.py` |
| 8b | Keycloak secret rotation | B | - | procedure in `ops/KEYCLOAK_AND_TLS.md` | Keycloak admin must rotate | |
| 9a | `/health/live`, `/health/ready` (db, schema, storage, broker), `/metrics` | C | `src/api/ops_endpoints.py` | no secret leakage; metrics 404 without token, bearer-protected | Prometheus server / Grafana dashboards not set up | `test_ops_endpoints.py` (12) |
| 9b | Structured JSON logs, redaction, shipping | I | `src/logging_setup.py` | redaction, merge, TCP shipping, non-blocking | ELK pipeline up-and-running NOT VERIFIED (Docker hung); Kibana rules/searches NOT VERIFIED | `test_logging_setup.py` (4) |
| 9c | Monitoring probe, backup monitoring | I | `scripts/health_monitor.py` | exit-code probe | alert delivery channel not configured | `test_ops_scripts.py` |
| 10 | Financial engine (EMI, schedule, prepayment, resets, fees, reconciliation) | C | `src/audit_engine/loan_calc.py` | Decimal; 36 tests; wired as UI expander | tolerances unapproved (B: business); day-count not modelled | `test_loan_calc.py` (36) |
| 11 | Docker/Compose, SCRAM roles, restart, healthchecks, backups | C | `docker-compose.yaml`, `ops/initdb` | verified in an earlier run | edge/ELK/ClamAV profiles unverified end-to-end | final report §D/F |
| 12 | Malware scanning | I | `src/security/malware_scan.py` | fail-closed, fake-clamd tests | real ClamAV/EICAR NOT VERIFIED | `test_malware_scan.py` |
| 13 | Production TLS / domain | B | `Caddyfile.production` | config parses | needs domain + certificate | |
| 14 | RPO/RTO, retention, pen test, load test, legal/compliance | B | `ops/OPERATIONS_PLANS.md` | worksheets/plans | business/external sign-off | |
