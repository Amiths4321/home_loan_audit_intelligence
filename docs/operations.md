# HeronIDP Operations Runbook (Development)

This runbook is for the local development containers described in the project setup. It is not a production deployment standard.

## Service checks

API health:

```powershell
Invoke-RestMethod http://localhost:8001/health
Invoke-RestMethod http://localhost:8001/ready
```

`/ready` returns HTTP 200 only when the configured database answers `SELECT 1`; otherwise it returns HTTP 503.

Migration state:

```powershell
python -m alembic current
python -m alembic upgrade head
```

Expected local baseline: `2aec94a3fd93 (head)`.

## PostgreSQL backup

The local PostgreSQL container is `heronidp-postgres`, database `heronidp`, user `heronidp_app`, host port `5434`. Keep the password in the existing PowerShell variable `$pgpass`; never paste it into chat or a command transcript.

```powershell
New-Item -ItemType Directory -Force .\backups | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$dumpName = "heronidp-$stamp.dump"
docker exec -e PGPASSWORD=$pgpass heronidp-postgres pg_dump `
  -U heronidp_app -d heronidp -Fc -f "/tmp/$dumpName"
docker cp "heronidp-postgres:/tmp/$dumpName" ".\backups\$dumpName"
docker exec heronidp-postgres rm -f "/tmp/$dumpName"
```

Store backups outside the source tree for long-term retention and protect them as sensitive data. The `backups` directory must not be committed.

## PostgreSQL restore (DESTRUCTIVE)

Restore only into a confirmed target database after stopping the API and verifying the backup. This replaces objects/data in the target database.

```powershell
$dumpName = "REPLACE_WITH_VERIFIED_BACKUP_FILENAME.dump"
docker cp ".\backups\$dumpName" "heronidp-postgres:/tmp/$dumpName"
docker exec -e PGPASSWORD=$pgpass heronidp-postgres pg_restore `
  -U heronidp_app -d heronidp --clean --if-exists "/tmp/$dumpName"
docker exec heronidp-postgres rm -f "/tmp/$dumpName"
```

After restore, start the API and verify `/health`, `/ready`, `alembic current`, and the expected synthetic records. A restore drill has not been performed by this code review.

## Keycloak

- Keep Direct Access Grants disabled.
- Do not store client secrets or user passwords in source files.
- Use the interactive flow or approved confidential-client flow for obtaining tokens.
- Keep realm/client configuration backed up through the Keycloak-approved export or database backup process. The review package does not validate a Keycloak backup/restore drill.

## Deployment checklist (not yet completed)

- [ ] Approved hosting/network architecture and TLS termination
- [ ] Managed secrets, rotation and access policy
- [ ] Production PostgreSQL with encrypted storage and restricted network access
- [ ] Keycloak production mode, persistent storage and approved realm backup
- [ ] Centralized tamper-evident audit logging and retention
- [ ] Malware scanning and document content safety controls
- [ ] Monitoring, alerting, rate limiting and incident response
- [ ] Load/performance and security testing
- [ ] Backup restore drill and disaster recovery evidence
- [ ] Bank change approval and production sign-off
