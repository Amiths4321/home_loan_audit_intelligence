# Native Windows deployment (replaces Docker Desktop in production)

Docker Desktop is for development. Production runs native services on the Windows server.

| Component | Production arrangement | Notes |
|---|---|---|
| PostgreSQL 17 | Windows service (EDB installer) | Use `ops/db_roles.sql` for least-privilege roles. |
| Redis | Windows service (a maintained Windows build, e.g. Memurai) or Redis on a Linux host | Required for Celery and PKCE state. |
| ClamAV | `clamd` as a Windows service | Set `CLAMD_HOST` and `CLAMD_PORT`. Fail-closed in production. |
| Keycloak | Existing server (not on this machine) | See `ops/KEYCLOAK_AND_TLS.md`. |
| API, Streamlit, Worker | NSSM services via `ops/windows/install-services.ps1` | Restart after crash; logs in `logs\windows`. |
| HTTPS | Caddy for Windows, using certificates from an approved CA | See `Caddyfile.production`. |
| Backups | `ops/windows/nightly-backup.ps1` scheduled with Task Scheduler | Verify the manifest; test restores quarterly. |

## Install order

1. Install PostgreSQL, Redis and ClamAV as services. Confirm each answers.
2. Create the virtual environment and install dependencies: `python -m venv .venv`, then `.\.venv\Scripts\pip install -r requirements.lock.txt`.
3. Store secrets in Windows Credential Manager (see `src/security/secrets.py`); keep `.env` free of production secrets.
4. Run `python -m alembic upgrade head`.
5. Install services from an elevated PowerShell: `.\ops\windows\install-services.ps1 -Nssm <path-to-nssm.exe> -Apply`.
6. Verify: `sc query HeronIDP-API`, then `curl http://127.0.0.1:8001/health/ready`.
7. Remove the old Task Scheduler tasks once the services are running: `.\ops\windows\install-services.ps1 -Remove` covers services only; delete the `HeronIDP-*` tasks with `schtasks /Delete`.

## Rollback

- Stop and remove services: `install-services.ps1 -Remove` (elevated).
- Restore the three Task Scheduler tasks from the documented definitions if needed.
- The database and the vault are untouched by these steps.

## Not verified here

- NSSM installation and restart behaviour: this machine's shell is not elevated.
- Native PostgreSQL, Redis and clamd installs on Windows.
