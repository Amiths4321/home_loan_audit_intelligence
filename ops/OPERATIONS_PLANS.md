# Operations plans and worksheets

## 1. RPO / RTO approval worksheet (values to be set by the business owner - none assumed)
| Item | Required by business | Technical capability (measured) | Approved by / date |
|---|---|---|---|
| RPO - database | ________ | Nightly dump gives up to 24 h; WAL archiving / PITR is **not configured** | |
| RPO - document objects | ________ | Per `scripts/backup_documents.py` schedule | |
| RTO - full service | ________ | Restore drill (`db_restore_check.py`) measured: record seconds on production-size data | |
| Backup retention | ________ | `--keep N` (default 14) | |
| Keycloak RPO/RTO | ________ | Out of repository scope | |
A tighter RPO than the backup interval requires WAL archiving or managed PostgreSQL PITR - not provided here.

## 2. Backups
- Database: `python scripts/db_backup.py --dir <dir> --keep N` (pg_dump, verified with pg_restore --list, restore drill by `db_restore_check.py`). Set `HERON_BACKUP_KEY` (a Fernet key stored separately from the backups) to encrypt dumps; a `.sha256` is written beside each. Compose: `docker compose --profile ops run --rm heronidp-backup`.
- Documents: `python scripts/backup_documents.py --src heronidp_case_files --src heron_storage_objects --dest <dir>`; manifest with SHA-256 per file; files are already encrypted at rest by `HERON_DATA_KEY`. **Back up `HERON_DATA_KEY` separately - without it documents and their backups are unreadable.**
- Schedule (operator): Windows Task Scheduler or cron, e.g. `0 2 * * *`. Store off the host on encrypted storage; test a full restore at least quarterly.

## 3. Monitoring and alerting
Probe: `python scripts/health_monitor.py` (API `/ready`, DB reachable, free disk, failed background jobs, non-success audit events in the last hour); exit code 1 -> alert. Run every minute from an external scheduler/monitor.
Alert rules to configure in the monitoring system (thresholds are starting points, to be tuned): API `/ready` failing 2 consecutive probes; failed jobs > 0 for 15 min; disk < 5 GB; non-success audit events >= 20/hour (possible brute force); backup older than 26 h; TLS certificate < 30 days; ClamAV unavailable (uploads are rejected when it is). Logs are redacted by `src/api/observability.py`; ship them to a central store.
Paging, dashboards and notification channels: **NOT CONFIGURED** (operator).

## 4. Malware scanning
`src/security/malware_scan.py` streams every upload to ClamAV (clamd INSTREAM). In production it is fail-closed: scanner missing/unreachable/garbled -> upload rejected (API 503, UI error); infected -> rejected (API 422), nothing stored. Enable with `docker compose --profile scan up -d clamav` and `CLAMD_HOST=clamav`. Signature updates are done by the clamav image (freshclam); monitor their age. Verified with a fake clamd in tests; **a real ClamAV scan with the EICAR file is NOT VERIFIED**.

## 5. Penetration test plan (external, authorised, against a staging copy - never production without written approval)
Scope: UI, API (`/api/v1/*`), Keycloak integration, edge proxy, upload path. Cases: authentication bypass and token tampering (alg none, wrong audience/issuer, expired); maker-checker separation and role escalation; IDOR across branches and across users' cases; upload (extension/content mismatch, oversize, polyglot, EICAR); injection (SQL, header, CSV/formula); session fixation, idle timeout; document download authorisation; rate limiting; TLS configuration; secrets in responses/logs; audit-trail tampering attempts (UPDATE/DELETE on history tables must fail). Deliver: report with severities, retest evidence. Status: **NOT EXECUTED**.

## 6. Load test plan
Targets to be agreed with the business (concurrent users, uploads per hour, case sizes). Scenarios: login burst; 50-page PDF upload + OCR queue backlog; concurrent case review; report generation. Measure p95 latency, error rate, worker queue depth, DB connections, CPU/memory; run against staging with production-like data volume. Tooling suggestion: k6 or Locust. Status: **NOT EXECUTED**; capacity is unknown.

## 7. Compliance evidence pack (technical evidence only; legal sign-off is external)
| Control | Evidence in repository |
|---|---|
| Access control, least privilege | Keycloak OIDC; role checks in API; DB roles `heron_migrator`/`heron_app` (`ops/initdb/10-roles.sh`) |
| Audit integrity | immutable history triggers; `audit_events`; tests `test_audit_events.py` |
| Human approval | maker-checker workflow tests |
| Encryption at rest / in transit | Fernet case files (`HERON_DATA_KEY`); TLS at edge (certificate **not supplied**) |
| Data protection / retention | backup retention config; retention periods **not decided** |
| Change management | Alembic versioned migrations; CI workflow |
| Vulnerability management | CI `pip-audit` (local run **NOT VERIFIED**) |
Regulatory mapping (e.g. DPDP Act / RBI guidance), DPIA, and sign-off by legal/compliance: **NOT DONE (external)**.
