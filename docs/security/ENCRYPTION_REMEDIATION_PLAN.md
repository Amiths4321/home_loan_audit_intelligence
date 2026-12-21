# Encryption at rest: current state and remediation plan (for approval)

Status: **proposal. Nothing has been changed.** No documents, database rows, keys or production
configuration were modified in producing this plan.

## 1. Current architecture (as found)

There are **two** encryption implementations, and neither is enforced.

| Component | Mechanism | Enforced? | Problem |
|---|---|---|---|
| `src/security/data_encryption.py` | Fernet, JSON envelope `fernet-v1`; raises when the key is missing | Yes, but only for worker-extracted fields | Used only for field JSON, not documents |
| Dashboard `_protect` / `_unprotect` (`app_v3_themed.py`) | Fernet, prefix `HERONENC1:` | **No.** Returns plaintext when `HERON_DATA_KEY` is unset | Plaintext fallback; reads plaintext silently |
| Dashboard `_protect_upload` | Malware scan, then `_protect` | Same fallback | Scan is correct; encryption is not |
| `src/storage/local.py` | Writes raw bytes atomically | **No encryption layer** | Every backend write is plaintext |
| API `POST /loans/{id}/documents` | `storage.put(raw bytes)` | **No** | Plaintext, even if a key is set |
| Celery worker | `storage.get_bytes` then analysis | **No** | Reads plaintext |
| Backups: database | `scripts/db_backup.py` encrypts only if `HERON_BACKUP_KEY` is set | Optional | Plaintext dump when unset |
| Backups: vault | `scripts/backup_documents.py` copies files byte-for-byte | **No** | Copies plaintext |

## 2. Every plaintext storage path identified

| # | Path | Writes | Plaintext today? |
|---|---|---|---|
| 1 | Streamlit single/ZIP/bulk upload → `heronidp_case_files/<case>/` | `write_bytes(_protect_upload(...))` | **Yes**, unless `HERON_DATA_KEY` is set |
| 2 | Streamlit SFTP upload | Same path as 1 | **Yes** (SFTP not installed here) |
| 3 | FastAPI upload → `heron_storage_objects/` (via `storage.put`) | Raw bytes | **Yes, always** |
| 4 | Scan Folder | Reads the user's folder in place; builds an in-memory ZIP; no vault copy | Source files stay on the user's disk. Job metadata (file names, paths, hashes) is plaintext in `data/folder_scans/`. Reports (PDF, Excel, CSV) hold metadata only. |
| 5 | Celery worker | Reads from storage; passes bytes in memory | Reads plaintext. OCR may write temporary image files (see §7). |
| 6 | Document vault (`data/vault`, `heron_storage_objects`) | Plaintext PDFs (checked: files begin `%PDF-`) | **Yes** |
| 7 | Document retrieval | Dashboard reads through `_unprotect`, which accepts plaintext | Silent plaintext acceptance |
| 8 | Database dump | `db_backup.py` | Plaintext unless `HERON_BACKUP_KEY` set |
| 9 | Vault backup `backups/documents_*` | Byte copy | **Yes** (one backup exists today) |
| 10 | Extraction results | Worker, `fernet-v1` envelope | Encrypted (good) |
| 11 | Scanner session memory and Q&A cache | In-process only | Not persisted |

Existing data that must be treated as plaintext: `data/vault`, `heron_storage_objects`,
`heronidp_case_files`, `backups/documents_20261221T052207Z`, and `backups/db/heronidp_check.dump`
(a real database dump I created earlier; it is git-ignored and should be encrypted or removed).

## 3. Proposed central design

**One service, one format, one path.**

- `src/security/document_crypto.py`:
  - `encrypt_document(plaintext: bytes, document_id: str) -> bytes`
  - `decrypt_document(blob: bytes, document_id: str) -> bytes`
- Algorithm: **AES-256-GCM** (authenticated encryption), from `cryptography.hazmat`.
  - Fresh random 96-bit nonce per object.
  - Associated data = `document_id`, so a ciphertext cannot be moved to another document.
- Envelope: `HDOC1 | key_id (16 bytes) | nonce (12) | ciphertext+tag`.
- Plaintext SHA-256 is still recorded at upload and verified after decryption. Integrity checks
  are unchanged.
- **No fallback.** Missing key, unknown `key_id`, bad tag, or wrong AAD raises an exception. Nothing
  is written in plaintext and nothing is returned in plaintext.
- **One storage wrapper.** `EncryptingStorage` wraps `StorageBackend`, so `put` and `get` encrypt and
  decrypt for every caller: API, dashboard, worker and migration tool. The dashboard's `_protect` and
  `_unprotect`, and the duplicate `HERONENC1` format, are removed.
- **Scan Folder:** it reads the user's source files and never writes a vault copy. If ingestion into
  the vault is added later, it must go through `EncryptingStorage`. Job files and reports must not
  contain file contents, which they currently don't.
- **Worker:** decrypts in memory after an RBAC check. OCR temporary files are written only to a
  private directory with restricted permissions and removed in a `finally` block.
- **Retrieval:** decryption happens only after the document service checks the caller's role and
  organisational scope (`has_permission` and `is_within_scope`).
- **Failure handling:** a crypto error marks the document `DECRYPT_FAILED` (or `INTEGRITY_FAILED`) and
  stops processing. It does not retry with plaintext and does not write partial data.
- **Logging:** log `key_id` and `document_id` only. Never log keys, nonces or plaintext.

## 4. Key management and recovery

- **Master key location:** Windows Credential Manager, through `src/security/secrets.py` (already
  built). Write-protect the entry and use a dedicated Windows account for the services.
- **Service account issue:** NSSM services default to LocalSystem, which has a different credential
  store from your user account. The key must be stored under the service account, or the services
  must run as a dedicated account that owns it. **This decision is needed.**
- **Key ID and rotation:** each object records its `key_id`. Rotation adds a new key with a new ID.
  Old keys are kept until every object is re-encrypted.
- **Escrow (recovery):** the key is exported once to a sealed envelope held by the data owner.
  Without this copy, encrypted documents and encrypted backups cannot be recovered after the server
  is lost.
- **Backups:** the vault backup copies encrypted objects only. Keys are never placed in the backup
  folder. `HERON_BACKUP_KEY` becomes mandatory for database dumps, and its key is also escrowed.
- **Restore:** restore the encrypted blobs, then recover the key from Credential Manager or escrow,
  then decrypt and verify SHA-256 on every restored document.

## 5. Existing-document migration plan

Run only after approval, in a maintenance window with the API and worker stopped.

1. **Freeze and back up.** Take a verified copy of `data/vault`, `heron_storage_objects` and
   `heronidp_case_files` to a separate location. Record the SHA-256 of every file.
2. **Inventory (dry run).** Classify each file: plaintext, legacy `HERONENC1`, or already `HDOC1`.
   Map each to its `loan_documents` row. Report orphans. No changes.
3. **Encrypt to new objects.** For each plaintext file, write `HDOC1` to a temporary name, fsync, then
   decrypt it in memory and compare with the original SHA-256. Only then is it renamed.
4. **Switch references.** Update `storage_key` only where the object format changes, and only after
   step 3 verifies. No schema change is needed, because the format is detected from the `HDOC1`
   header.
5. **Retire originals.** Originals stay in the frozen backup until sign-off. Secure deletion of the
   plaintext copies happens only after the owner approves.
6. **Idempotent and resumable.** Files already in `HDOC1` are skipped. A checkpoint file records
   progress.

## 6. Test and rollback plan

**Tests (to run before any production change):**

- Unit: encrypt and decrypt round-trip; tampered ciphertext fails; wrong `document_id` (AAD) fails;
  unknown `key_id` fails; truncated input fails; a missing key raises and writes nothing.
- No-fallback: with `HERON_DATA_KEY` unset, every upload path returns an error and stores no bytes.
- Storage: put then get through `EncryptingStorage` returns identical bytes, and the file on disk is
  not the plaintext PDF (`%PDF-` absent).
- Every ingestion path: dashboard single, ZIP and bulk upload; API upload; worker read; Scan Folder
  read. Each path is checked for plaintext on disk and for successful round-trip.
- RBAC: a user outside the document's branch cannot retrieve or decrypt it.
- Restore: vault backup restored to staging, decrypted, SHA-256 matches on every document.
- Migration: dry run on a copy of the data, then a full run on the copy, with a per-file report.
- Failure: a corrupted object yields `DECRYPT_FAILED`, not a partial file.

**Rollback:**

- Code: tag the current state before the change so it can be restored.
- Data: restore the frozen backup from step 1 of the migration, verify the SHA-256 values, then
  restart the services.
- Keys: a new key never overwrites an old key, so older objects stay readable during rollback.

## 7. Open items and risks

- OCR temporary files: the extraction code may write intermediate images. Those must go to a private
  directory and be deleted. This needs confirming in the OCR code before the change.
- The `heronidp_case_files` path is used by the dashboard only; confirm no other code reads it.
- SFTP ingestion is not installed here, so its path cannot be tested yet.

## 8. Decisions needed before implementation

1. Which Windows account runs the services, and which account owns the key in Credential Manager?
2. Who holds the escrow copy of the key?
3. Approve the migration window and whether existing plaintext data (listed in §2) is migrated now.
4. Approve secure deletion of plaintext originals after verification.
5. Confirm that `HERON_BACKUP_KEY` becomes mandatory for database dumps.

---

# Implementation plan (approved architecture)

Status of work:

- **Done (no production effect):** `src/security/document_crypto.py` (AES-256-GCM envelope `HDOC1`,
  key IDs, no fallback) and `tests/test_document_crypto.py` (13 tests, ephemeral keys only).
- **Not done, needs approval:** wiring into any upload, storage, worker or retrieval path; migration;
  database-dump encryption; any production key creation; any deletion.

## A. Service identity requirements

- A dedicated local account, for example `svc-heronidp`. It must not be a personal account and must
  not be LocalSystem.
- Non-interactive logon only: deny interactive and remote-desktop logon, no password expiry for the
  service, password held only in the Service Control Manager.
- Least privilege: read and execute on the application folder; read and write only on
  `data\vault`, `backups`, `logs` and the scan staging folder; no write on source code; no admin rights.
- The account owns the Credential Manager entry for `HERON_DATA_KEY`. Credential Manager is per
  account, so the entry must be created while logged on as that account (Run As or a one-time
  elevated provisioning step).
- Creating the account requires administrative approval. **Not done.**

## B. Key escrow procedure

1. Generate the key on an offline, administrator-controlled machine, or accept the key generated by
   `document_crypto` at provisioning. Record the key ID (a hash), never the key, in tickets.
2. Store the key in Credential Manager under the service account.
3. Escrow: write the key to two sealed envelopes or encrypted USB media, each in a separate physical
   location. Use an independent passphrase split between two custodians. Record the key ID, custodian
   names and the date in the escrow register. Test recovery by decrypting one test object with the
   escrow copy, on a staging machine.
4. Rotation: create a new key, add it as `active`, keep the old one as `retired`, re-encrypt through
   the migration tool, then retire the old key only after every object has been re-encrypted and
   verified. Escrow both keys until retirement.
5. Loss handling: if the key is lost and no escrow exists, encrypted documents and backups are
   unrecoverable. This is stated explicitly to the client.

## C. Backup strategy

- Vault backup: copies encrypted objects only. The backup folder must never contain a key.
- Database dump: `HERON_BACKUP_KEY` becomes mandatory for production. The dump is encrypted and
  verified by decrypting it before the plaintext is removed (existing behaviour in `db_backup.py`).
  Its key is escrowed separately from the document key.
- Restore drill: restore the encrypted vault to staging, recover the key from Credential Manager or
  escrow, decrypt every restored object, and compare SHA-256 with the recorded value.

## D. Scan Folder staging and temporary files

- Scan Folder reads the user's source files in place and never copies them to the vault.
- If a staging copy is ever needed, it is written only with `document_crypto` to a private folder
  with restricted permissions, and removed in a `finally` block.
- OCR temporary images go to a private directory under the service account, with restricted
  permissions. The directory is emptied after each job, and stale files are removed at worker start.

## E. Migration checklist (requires approval, maintenance window)

1. Approve the window. Stop the API, Streamlit and Worker services.
2. Verify the independent backup of `data\vault`, `heron_storage_objects`, `heronidp_case_files` and
   `backups`. Record SHA-256 of every file in a manifest, and store the manifest off-server.
3. Inventory (read-only): classify every file as plaintext, `HERONENC1` (legacy), or `HDOC1`.
   Map each to its `loan_documents` row. Report orphans and missing files.
4. Dry run on a copy of the data, with the same steps and a per-file report.
5. Encrypt: for each plaintext file, write `HDOC1` to a temporary name with a `.tmp` suffix, fsync,
   decrypt it in memory, and compare with the original SHA-256. Only then rename it.
6. Switch references: update `storage_key` only for files whose verification succeeded. Keep an
   old-to-new map.
7. Verify: decrypt every migrated object through the storage wrapper; compare SHA-256 with the
   `loan_documents` record; compare counts with the inventory.
8. Retire originals: keep them in the frozen backup. Secure deletion of plaintext originals needs
   separate written approval, and must follow the verification report.
9. Restart services and run the smoke tests in §F.
10. Checkpoint file records progress, so the run can resume without re-encrypting.

## F. Test cases

Unit (already built, 13 tests): round trip, plaintext absent from envelope, fresh nonce per write,
tamper detection, AAD binding to document ID, unknown key rejection, key rotation, truncation, no
plaintext acceptance, refusal when no key is configured, malformed key rejection, no key material in
messages, empty document ID refused.

Integration (to build, not yet run):

- Upload paths: dashboard single, ZIP and bulk; API upload; each writes only `HDOC1` on disk, and the
  file does not start with `%PDF-`.
- Refusal: with the key absent, each upload path returns an error and stores no bytes.
- Worker: reads and decrypts in memory, produces the same result as before, and leaves no plaintext
  temporary files.
- Scan Folder: no vault copy is written; no plaintext staging file remains.
- RBAC: a user outside the branch cannot retrieve or decrypt a document.
- Integrity: a corrupted object yields `DECRYPT_FAILED` and no partial output.
- Restore: vault backup restored to staging, decrypted, SHA-256 verified for every document.
- Migration: dry run on a copy; full run on the copy; counts and hashes match the manifest.

## G. Rollback procedure

1. Code: restore the pre-change state from the tagged commit or from the recorded file list.
2. Data: stop services. Restore the frozen backup from §E.2. Verify SHA-256 against the manifest.
   Restore the original `storage_key` values from the old-to-new map. Restart services.
3. Keys: rollback never deletes a key, so objects written under the new key stay readable.
4. Verify the rollback with the same smoke tests before users are readmitted.

## H. Approvals still required (no action taken)

1. Create the service account (administrative approval).
2. Provision the key in Credential Manager (key generation approval).
3. Create the escrow copies and name the custodians.
4. Approve the maintenance window for migration.
5. Approve secure deletion of plaintext originals.
6. Approve the disposition of `backups/db/heronidp_check.dump`: encrypt it with a key approved for
   backups, or delete it.
