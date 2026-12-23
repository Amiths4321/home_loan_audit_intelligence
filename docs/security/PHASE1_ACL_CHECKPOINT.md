# Phase 1 Security Checkpoint: ACL and Backup Status

Status: **paused, not production-ready.** This checkpoint records what has been done, what has been verified, and what remains open. It contains no credentials, key values or file contents.

## 1. Completed and verified

| Item | Evidence |
|---|---|
| Service account `svc-heronidp` exists and is enabled | Local user listing (SID ending `-1014`). Creation was performed outside the assistant session; who performed it is not recorded here. |
| No folder permissions granted to `svc-heronidp` | Not present in any ACL read during this session (project root, `data`, `data\vault`, `src`, `.venv`). |
| Explicit Modify for `LENOVO\CodexSandboxUsers` removed from the project root | Rule-level comparison: backup has 7 rules, live root has 6, and the only difference is this rule. |
| Child folders no longer have Modify for `CodexSandboxUsers` | Verified on `data`, `data\vault`, `src`, `.venv` after the change. |
| Preserved after the change | Inherited ReadAndExecute for `CodexSandboxUsers`; both unresolved SIDs; SYSTEM, Administrators and `LENOVO\amith`; root owner `LENOVO\amith`. |
| Secure backup folder `C:\HeronIDP_Secure_Backups` | 17 files present; ACL limited to `LENOVO\amith` (FullControl), inheritance removed. |
| Phase 0 backup relocation | 17 files copied, SHA-256 verified with zero mismatches, originals removed from the project `backups` folder. |

## 2. Rollback

- **Root ACL rollback file:** `C:\Windows\TEMP\claude\s\698943493305\scratchpad\acl_baseline\root_acl_before.clixml` (exported with `Export-Clixml`).
- **Verified:** rule-level comparison against the live root, and a scratch-folder test that reproduces the explicit rules.
- **Rollback command:**

```powershell
$imp = Import-Clixml "C:\Windows\TEMP\claude\s\698943493305\scratchpad\acl_baseline\root_acl_before.clixml"
Set-Acl -Path "c:\Users\amith\Desktop\Confidential\Misc Projects\P10\home_loan_audit_intelligence" -AclObject $imp
```

- **Caution:** the file is in the scratchpad folder, which is session-specific and can be cleared by a reboot or cleanup. Copy it to a durable location before relying on it.
- **Process note:** the change was applied while an earlier rollback test was still failing. The test was later repeated and passed. This should have been stopped at the gate and was not.

Other baseline files (`acl_01` to `acl_14`, `acl_vault_pretest.sddl`, `acl_root_optionA_pre.sddl`) are in the same folder, with the same durability caveat.

## 3. Unverified

- **Sandbox process activity.** 166 process owners could not be read without elevation, so it is not established whether a `CodexSandboxUsers` process was running or depended on the project. Any such process would now see access-denied errors on the project, not data loss.
- **Sandbox sessions.** The session check could not be run in this shell.
- **Origin of the explicit root entry.** No Security event 4670 records exist for the last 90 days, and object-access auditing appears not to be enabled. The author and date of the entry cannot be established.
- **Unresolved SIDs.** The two SIDs (`S-1-5-21-4053710929-…-4157217868` and `S-1-5-21-453957162-…-645126059`) do not resolve on this machine, and it is not domain-joined. They are probably local accounts from another installation, but this is not confirmed.
- **Service-account rights.** Logon rights (batch job, deny interactive) and any group membership of `svc-heronidp` are not verified. It is not an administrator in the listing checked.
- **Credential Manager.** No HeronIDP entry was found by name. Whether `svc-heronidp` has its own entry is not verified.

## 4. Outstanding risks

1. **Desktop inherited read access.** `CodexSandboxUsers` keeps explicit ReadAndExecute on `C:\Users\amith\Desktop`, inherited by everything below it. This includes the project and `.env`, which holds the database superuser password and the application secret.
2. **Unresolved SIDs keep Modify** on the project root and all child folders, and keep explicit Write and Delete on `.agents`. They are not removed.
3. **`.agents` explicit permissions remain unchanged** for the two unresolved SIDs.
4. **`HERON_DATA_KEY` is in the user environment in plain text** (documented P0 finding). Its value was not read.
5. **Database backup:** the only dump (`heronidp_check.dump`, 21 Dec 2026) is **unencrypted**, has no SHA-256 sidecar, and has not been restored. Its creator is not established.
6. **Vault backup:** the 15 objects are **mixed**. Some are plaintext PDFs and some are encrypted (`HERON` header). The manifest holds stored-byte hashes only, so it cannot prove decrypted content.
7. **Scheduled backup task `HeronIDP_PostgreSQL_Backup`:** points at a missing script (`C:\HeronIDP\scripts\backup_heronidp.ps1`). Its last run failed with `0xFFFD0000`. Next scheduled run is 23 Dec 2026 02:00 and will fail the same way. Task Scheduler logs show the task has been launching daily since 12 Dec, but "completed" events do not prove a backup was written.
8. **`HERON_BACKUP_KEY` is not set** in any checked scope.
9. **No off-site backup** is evidenced.
10. **Restore verification is outstanding.** No database restore and no vault decrypt-and-hash check has been performed.

## 5. Not yet done

- Least-privilege database role in place of the `postgres` superuser.
- Escrow custodians named and escrow copies established.
- Backup encryption key provisioned in Credential Manager under `svc-heronidp`.
- Staging restore test on an isolated machine.
- Scheduled backup repaired and verified with a manual run.
- Off-site backup strategy.
- Decision on removing the Desktop read entry for `CodexSandboxUsers`.
- Decision on the unresolved SIDs and the `.agents` entries.

## 6. Next step

Pause. Do not proceed to Phase 2 until the custodians, the backup key and the rollback copy have been decided and the items in section 5 are verified.
