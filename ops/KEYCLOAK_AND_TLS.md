# Keycloak secret rotation, realm requirements and TLS

Nothing here is automated and no value below is invented: domains, secrets and
certificates are supplied by the operator.

## 1. Keycloak client-secret rotation (operator action - Keycloak admin required)
The client secret used before this hardening existed in a plaintext note (since deleted) and must be treated as exposed. It cannot be rotated from this repository.

1. In the Keycloak admin console: realm -> Clients -> the HeronIDP client -> Credentials -> **Regenerate secret**. (Keycloak 22+ also supports a rotated secret with a grace period: set a secret rotation policy under Client policies.)
2. Put the new value ONLY in the secret store / runtime files: `KEYCLOAK_CLIENT_SECRET` (API) and `.streamlit/secrets.toml` `[auth] client_secret` (UI). Never in git, images, logs or tickets.
3. Restart api, worker and ui. Confirm a fresh sign-in works and that a login with the old secret fails (token endpoint returns `unauthorized_client`).
4. Evidence to record: date, admin who rotated, ticket, screenshot of "secret regenerated" with the value hidden, and the failed old-secret login result.
5. Review Keycloak admin events for use of the old secret before the rotation date.
Status in this repository: **NOT DONE (requires Keycloak admin)**. `keycloak-recovery-backup/realm-export.json` holds only masked secrets and is excluded from git and the image.

## 2. Production realm requirements (checklist for the Keycloak administrator)
- Served over HTTPS only; issuer and JWKS URLs are `https://` (the application refuses production start otherwise).
- Client: confidential, standard flow with PKCE (S256), valid redirect URIs limited to the real production UI URL (no wildcards, no `localhost`), web origins limited likewise.
- Direct access grants and implicit flow disabled; service accounts only if required.
- Access-token lifespan short (5-15 min), SSO idle/max set to match the application idle timeout; refresh-token reuse revoked.
- Roles/groups used by the app exist and are assigned by an administrator, not self-service; user registration disabled.
- Brute-force detection on; password policy and MFA (OTP/WebAuthn) required for checker/admin roles.
- Admin console not exposed on the public proxy; admin accounts separate and MFA-protected.
- Events: login and admin events enabled and shipped to the log store.
- Keycloak database is separate from the application database and is backed up with its own RPO/RTO.
Verification of each item against the live realm: **NOT VERIFIED** (no production realm available here).

## 3. Production TLS
- The repository ships **no** production certificate. `certs/` contains mkcert *development* certificates only (gitignored, dockerignored); never deploy them.
- Terminate TLS at the edge proxy (`Caddyfile.production`, compose profile `edge`). Supply, from your CA or a managed certificate service: `fullchain.pem` and `privkey.pem` in a directory outside the repository, then set:
  `HERON_DOMAIN=<your real host name>` and `HERON_TLS_DIR=<that directory>`; start with `docker compose --profile edge up -d`.
  (Alternatively replace the `tls` line in the Caddyfile with automatic ACME once a public DNS name exists.)
- Private key: file mode 0600 / secret store, never committed, never in an image.
- Renewal and expiry monitoring: alert at 30, 14 and 7 days before `notAfter`; check with `openssl s_client -connect <host>:443 -servername <host> </dev/null | openssl x509 -noout -enddate`. Reload the proxy after renewal (`docker compose exec heronidp-edge caddy reload --config /etc/caddy/Caddyfile`).
- After deployment run an external TLS scan (e.g. SSL Labs / testssl.sh) and file the result. HSTS is set by the proxy.
Status: Caddyfile syntax parses; serving with a real certificate is **NOT VERIFIED** (no certificate or domain supplied).

## 4. Local Windows PostgreSQL: moving from `trust` to SCRAM (documented, not applied)
The local server accepts passwordless loopback connections (`trust`). `pg_hba.conf` is a system file outside the project, so it was not edited. To change it safely:
1. Back up `pg_hba.conf` and `postgresql.conf`; confirm `password_encryption = scram-sha-256`.
2. Run `ops/initdb/10-roles.sh` logic by hand (or `ops/db_roles.sql`) to create `heron_migrator`/`heron_app`; set passwords with `\password` so they are SCRAM-hashed.
3. Change the `127.0.0.1/32` and `::1/128` lines from `trust` to `scram-sha-256`, keep the existing superuser able to connect via a password you know first, then `pg_ctl reload`.
4. Prove it: connect without a password (must fail), with a wrong password (must fail), with the right one (must work).
The container deployment proves this already (see the final report, section D); the local Windows server is **NOT VERIFIED**.
