## Handover Check - 2026-12-02 14:14:13 +05:30
- Release: v1.0.0-rc3 | DB: heronidp_migrated (PostgreSQL 18.6, Alembic 1b693c0176ef)
- Health & Tracing: /health 200 OK, X-Request-ID verified (req-smoke-9d2f0bef)
- Telemetry Snapshot: DB ping ~39.86 ms, connections [(1, 'active'), (1, 'idle')], 0 docs, 10 audit_events, vault ~58.64 GB free
- Alerting & Cadence: E2E alert test checked; daily/weekly/monthly owners assigned

### Operational Owners & Post-Release Review
- **Daily Checks** (/health, auth/error rates, vault space): amith
- **Weekly Checks** (latency trends, quarantined docs/audit denials, log redaction spot-check): amith
- **Monthly Checks** (backup restore/integrity check, capacity forecasting, permission & secret review): amith
- **Post-Release Review** (inspect logs for new errors/latency shifts, confirm alert routing after each deploy): amith
- **E2E Alert Test**: Confirmed delivery to on-call (amith) for probe req-down-test-11ffd44f with no sensitive values on 2026-12-02 14:18:11 +05:30



- **Tabletop Exercise (2026-12-02 14:19:45 +05:30)**: Scenario="Uploads or Processing Failing (quarantined test artifact preservation)" | ProbeID=req-tabletop-22b8127e | Verified responder, escalation, communication, quarantine preservation, and no-migration-on-DB-outage rule
- **Restore Verification (2026-12-02 14:20:39 +05:30)**: ProbeID=req-restore-test-d4a8168c | Tested restore of heronidp_prod_pre_rc3_20261202_135245.dump into scratch DB heronidp_restore_test and cleaned up
- **Post-Release Review (2026-12-02 14:20:44 +05:30)**: ProbeID=req-postrel-5e0f88c5 | Verified 8001 listener, /health 200, daily telemetry, sanitized logs/latency, and alert routing
- **Production Launch Complete (2026-12-02 14:24:53 +05:30)**: ProbeID=req-prod-live-f1049ab6 | Port 8001 /health 200 OK verified; entering routine daily/weekly/monthly & post-release cadence (owner: amith)
- **Celery & Redis Smoke Test (2026-12-02 14:31:48 +05:30)**: ProbeID=req-celery-smoke-02a69cfc | Verified Redis ping, Celery worker execution (doc-smoke-8161e663, 24 bytes), and vault cleanup with STORAGE_BACKEND=local
- **Storage & Celery Dispatch Check (2026-12-02 14:34:14 +05:30)**: ProbeID=req-2a55c4c8 | Verified get_storage_backend() write/exists (cases/default/doc-55e9cdb4.bin), queued Celery task 16e24feb-bec0-42e6-af04-79597992f1e2, and cleaned up test artifact
- **Storage Backend Integration (2026-12-02 14:34:56 +05:30)**: Wired case document persistence, replacement versions, and _read_case_documents in dashboard\app_v3_fixed.py through get_storage_backend() with local fallback
- **S3 & Worker Upgrade Check (2026-12-02 14:38:09 +05:30)**: Verified S3 put_bytes/exists/get_bytes/move_to_quarantine (quarantine/probe-43c4fbfd.txt), added dispatch_async_ocr_job in dashboard\app_v3_fixed.py, and updated src\workers\tasks.py
- **Async OCR & Storage Cutover (2026-12-02 14:39:28 +05:30)**: Wired ocr_extractor.process_document into src\workers\tasks.py and refactored upload_loan_document in src\api\main.py to persist via get_storage_backend() and dispatch process_document_ocr.delay
- **Async OCR & Storage Cutover (2026-12-02 14:40:20 +05:30)**: Wired ocr_extractor.process_document into src\workers\tasks.py and refactored upload_loan_document in src\api\main.py to persist via get_storage_backend() and dispatch process_document_ocr.delay
- **Async OCR & Storage Cutover (2026-12-02 14:52:47 +05:30)**: Wired ocr_extractor.process_document into src\workers\tasks.py and refactored upload_loan_document in src\api\main.py to persist via get_storage_backend() and dispatch process_document_ocr.delay
