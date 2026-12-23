"""Encrypt plaintext documents already stored in the demo vault folders (P0.3).

Dry run by default. With --apply:
  1. copies the three document folders to C:\\HeronIDP_Secure_Backups\\pre_vault_encryption\\<stamp>
     (outside the project) and writes a SHA-256 manifest;
  2. encrypts each plaintext file, verifies the ciphertext decrypts to the original bytes,
     then atomically replaces the file. Any failure leaves the original file untouched.

Formats (each is read by the code that already reads that folder):
  * data/vault and heron_storage_objects  -> HDOC1 (AES-256-GCM, bound to the relative key),
    read by DocumentStorage.get_bytes.
  * heronidp_case_files                   -> HERONENC1 (the dashboard's format), read by the
    dashboard's _unprotect.

Keys come from HERON_DATA_KEY (never printed). Plaintext content is never printed.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.security import document_crypto as dc  # noqa: E402

BACKUP_ROOT = Path("C:/HeronIDP_Secure_Backups/pre_vault_encryption")
STORAGE_ROOTS = [ROOT / "data" / "vault", ROOT / "heron_storage_objects"]
CASE_ROOT = ROOT / "heronidp_case_files"
LEGACY_PREFIX = b"HERONENC1:"


def _is_encrypted(blob: bytes) -> bool:
    return blob.startswith(dc.MAGIC) or blob.startswith(LEGACY_PREFIX)


def _plain_files():
    for root in STORAGE_ROOTS + [CASE_ROOT]:
        if not root.exists():
            continue
        for path in sorted(p for p in root.rglob("*") if p.is_file()):
            yield root, path


def _encrypt(root: Path, path: Path, data: bytes) -> bytes:
    if root == CASE_ROOT:
        from src.security.data_encryption import _cipher  # dashboard format, same key
        cipher = _cipher()
        if cipher is None:
            raise RuntimeError("HERON_DATA_KEY is not configured")
        return LEGACY_PREFIX + cipher.encrypt(data)
    key = path.relative_to(root).as_posix()
    return dc.encrypt_document(data, key)


def _verify(root: Path, path: Path, blob: bytes, original: bytes) -> bool:
    if root == CASE_ROOT:
        from src.security.data_encryption import _cipher
        return _cipher().decrypt(blob[len(LEGACY_PREFIX):]) == original
    key = path.relative_to(root).as_posix()
    return dc.decrypt_document(blob, key) == original


def _backup(stamp: str) -> Path:
    dest = BACKUP_ROOT / stamp
    manifest = []
    for name, src in [("data_vault", ROOT / "data" / "vault"),
                      ("heron_storage_objects", ROOT / "heron_storage_objects"),
                      ("heronidp_case_files", CASE_ROOT)]:
        if not src.exists():
            continue
        shutil.copytree(src, dest / name)
        for f in sorted(p for p in (dest / name).rglob("*") if p.is_file()):
            manifest.append(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.relative_to(dest).as_posix()}")
    (dest / "MANIFEST.sha256").write_text("\n".join(manifest) + "\n", encoding="utf-8")
    return dest


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="make the changes (default: dry run)")
    args = ap.parse_args()

    if not os.environ.get("HERON_DATA_KEY"):
        from src.security.secrets import get_secret
        if not get_secret(dc.KEY_NAME):
            print("RESULT refused: HERON_DATA_KEY is not available")
            return 2

    targets = []
    for root, path in _plain_files():
        data = path.read_bytes()
        if not _is_encrypted(data):
            targets.append((root, path, data))
    print(f"RESULT plaintext files to encrypt: {len(targets)}")
    for root, path, _ in targets:
        print(f"RESULT   {root.name}/{path.relative_to(root).as_posix()}")
    if not args.apply:
        print("RESULT dry run: nothing changed (use --apply)")
        return 0

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = _backup(stamp)
    print(f"RESULT backup written: {backup}")

    done = 0
    for root, path, data in targets:
        blob = _encrypt(root, path, data)
        if not _verify(root, path, blob, data):
            print(f"RESULT verification failed, original kept: {path.name}")
            return 1
        tmp = path.with_name("." + path.name + ".enc.tmp")
        try:
            tmp.write_bytes(blob)
            os.replace(tmp, path)
        finally:
            if tmp.exists():
                tmp.unlink()
        done += 1
    print(f"RESULT encrypted: {done} file(s); plaintext copies remain only in the backup folder")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
