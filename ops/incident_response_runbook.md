# Incident Response Runbook - home_loan_audit_intelligence

## 1. App Unavailable
- **Responder:** amith
- **Actions:** Check `/health` and port `8001` listener; check recent deployments; roll back if the release caused it; verify `200 OK` recovery.
- **Escalation:** Escalate to service/platform owner if rollback fails or outage exceeds 10 minutes.
- **Communication:** Acknowledge immediately, update every 15 minutes, post resolution with request IDs.

## 2. Database Unavailable
- **Responder:** amith
- **Actions:** Check PostgreSQL connectivity, connection states, and host capacity; do NOT run migrations as a quick fix; restore DB and verify `/health`.
- **Escalation:** Escalate to DB/infra owner if DB won't start, hits disk/I/O limits, or exceeds 10 minutes down.
- **Communication:** Flag degraded service immediately, update every 15 minutes, log outcome in `ops\handover_log.md`.

## 3. Uploads or Processing Failing
- **Responder:** amith
- **Actions:** Inspect sanitized logs and job/audit counts; check `data\vault` capacity; preserve files in `data\vault\quarantine`.
- **Escalation:** Escalate to application/pipeline owner for widespread failures, auth spikes, or low vault space.
- **Communication:** Share scope and sample `request_id` values, update every 30 minutes, record in `ops\handover_log.md`.

## 4. Data Loss or Corruption
- **Responder:** amith
- **Actions:** Stop risky writes immediately; notify owner; follow tested restore procedure from verified backup (`backups\`); validate DB/Alembic state and `/health`.
- **Escalation:** Escalate immediately to data/engineering/security leads upon confirmed or suspected data loss/corruption.
- **Communication:** Send immediate high-priority notice, update every 15-30 minutes, record post-incident summary in `ops\handover_log.md`.

## Release Rollback & Recurring Drill Cadence
- **Before Each Release:** Run staging drill or verify latest backup dump (ackups\) and current Alembic revision (lembic current).
- **Rollback Procedure:** If a release degrades /health or error/latency metrics, stop the faulty Uvicorn process, revert code/config to the prior verified tag/commit, verify lembic current matches the compatible schema, restart Uvicorn on port 8001, and confirm GET /health returns 200 ({"status":"ok"}).
- **Recurring Schedule:** Run ops\checks\daily_check.py daily, ops\checks\weekly_check.py weekly, and ops\checks\monthly_check.py plus a separate-DB backup restore verification monthly.
