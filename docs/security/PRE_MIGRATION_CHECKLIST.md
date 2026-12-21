# Pre-migration checklist (encryption at rest)

Status: **preparation only. No production migration, key provisioning, escrow, deletion or
database change has been performed.** Items marked NOT DONE need written approval.

## 1. Findings from this preparation

| Finding | Evidence | Status |
|---|---|---|
| Existing storage is mostly plaintext | `scripts/encryption_inventory.py` (read-only): 18 plaintext files across `data/vault`, `heron_storage_objects`, `heronidp_case_files`, `backups` | Open |
| 7 legacy `HERONENC1` files exist | Same inventory; all in `heronidp_case_files` and mirrored in `backups` | Open |
| The legacy key is in the Windows **user** environment, in plain text | Presence check only; value never printed | **P0. Move to Credential Manager under the service identity** (needs approval) |
| The legacy key decrypts all 7 legacy files | Decrypted in memory, checked for `%PDF-`, nothing written: 7 ok, 0 failed | Verified |
| The plaintext database dump is restricted to the current account | `icacls`: only `LENOVO\amith` has access, inheritance removed. Administrators can still read it. | Done (interim) |
| Credential Manager and the test entry work | Test entry `HERON_TEST_RECOVERY_ONLY` created, read back and deleted | Verified for the current account only |
| Key recovery from escrow works (simulated) | Tests: escrow file → new key ring → decryption → SHA-256 match; wrong key fails | Verified in tests, **not on an isolated staging machine** |
| Encrypted backup round trip works | Test: encrypt, decrypt, compare checksums | Verified in tests (mirrors `db_backup.py`) |
| Temporary folders are private and removed | Test and `icacls` check: inheritance removed, no Users/Everyone grant; removed on exit even on failure | Verified |

## 2. Service identity (NOT DONE)

- [ ] Administrative approval to create `svc-heronidp`, a non-interactive local account.
- [ ] Deny interactive and remote logon for the account. Grant "Log on as a service" only.
- [ ] Allow read and execute on the application folder; read and write only on the vault, backups,
      logs and scan staging. No write to source code. No administrative rights.
- [ ] Verify that the account can read its own Credential Manager entry, and that your personal
      account and other standard users cannot.
- [ ] Verify that NSSM services run under this account (not LocalSystem).

## 3. Key provisioning and escrow (NOT DONE)

- [ ] Approval to generate the production key. Generate it on an approved machine, never in a chat,
      ticket or source file.
- [ ] Store it in Credential Manager under `svc-heronidp`.
- [ ] Remove the key from the Windows user environment after the new key is verified.
- [ ] Two escrow copies in separate physical locations, each split between two custodians. Record the
      key ID, custodians and date in the escrow register.
- [ ] Recovery test on an isolated staging machine: restore the key from escrow, decrypt a sample
      document and a sample encrypted backup, and compare SHA-256.

## 4. Migration (NOT DONE; requires a maintenance window)

- [ ] Stop the API, Streamlit and Worker services.
- [ ] Independent verified backup of every storage folder, with a SHA-256 manifest held off-server.
- [ ] Re-run `scripts/encryption_inventory.py` and compare with section 1.
- [ ] Dry run on a copy of the data, with a per-file report.
- [ ] Encrypt to new objects, verify each by decryption and SHA-256 comparison, then switch
      references. Switch only the files that verified.
- [ ] Verify: decrypt every migrated object through the storage wrapper and compare with
      `loan_documents`.
- [ ] Keep the originals until sign-off. Secure deletion needs separate written approval.

## 5. Backups (NOT DONE)

- [ ] `HERON_BACKUP_KEY` required for production database dumps, with its own escrow.
- [ ] Encrypt the existing `backups/db/heronidp_check.dump` with an approved backup key, or delete
      it. Deleting it needs written approval. Until then it stays restricted (done).
- [ ] Restore drill: restore the encrypted vault to staging, decrypt every object, compare SHA-256.

## 6. Upload and retrieval paths: NOT YET VERIFIED

The central service exists and is tested, but no product path uses it yet. Until wiring is approved
and tested, every path below still stores or reads plaintext or accepts a plaintext fallback:

| Path | Current behaviour | Required before claiming encryption |
|---|---|---|
| Dashboard single / ZIP / bulk upload | Plaintext when `HERON_DATA_KEY` is unset; plaintext accepted on read | Route through `EncryptingStorage`; remove fallback |
| API `POST /loans/{id}/documents` | Plaintext always | Route through `EncryptingStorage` |
| Celery worker read | Plaintext | Decrypt in memory after RBAC check |
| Document retrieval | Plaintext accepted | Decrypt only after RBAC check; `DECRYPT_FAILED` on error |
| Scan Folder | Reads user's source files in place; job files and reports hold metadata only | See §7 |
| Backup and restore | Vault backup is a plaintext copy; dump encrypted only if key set | Encrypted copies only; verified restore |

## 7. Scan Folder: security limitations (to be stated to the client)

- Source files stay on the user's disk. HeronIDP does not encrypt them, and cannot control who else
  can read that folder.
- The folder is read in place. No vault copy is written, so the encryption boundary does not cover it.
- Job files and reports contain file names, paths and hashes, not contents. They are plaintext.
- Scan Folder reads files with the application account's permissions. It does not check the logged-in
  user's own file access (no impersonation).
- Scanning happens in memory. Temporary OCR images go to the private temporary folder helper, which
  is removed on exit.

## 8. Go / no-go

Encryption at rest may be claimed only when every item in §6 is verified by tests and by a restore
drill on real stored objects. Until then the correct statement is: *encryption is implemented in the
central service and tested; it is not yet enforced on all paths.*
