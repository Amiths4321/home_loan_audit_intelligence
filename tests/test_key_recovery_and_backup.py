"""Key recovery and encrypted-backup round trip.

Uses a throwaway Credential Manager entry (HERON_TEST_RECOVERY_ONLY), never the production key name,
and deletes it afterwards. The escrow step writes a restricted file in a private folder that is removed.
"""
import base64
import hashlib
import os

import keyring
import pytest
from cryptography.fernet import Fernet

from src.security import document_crypto as dc
from src.security.private_tempdir import private_tempdir

TEST_NAME = "HERON_TEST_RECOVERY_ONLY"
DOC = "recovery-doc-1"
PDF = b"%PDF-1.7 synthetic recovery document"


def _store_available() -> bool:
    try:
        keyring.get_password("HeronIDP", TEST_NAME)
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _store_available(), reason="no usable Credential Manager backend")


@pytest.fixture
def clean_entry():
    yield
    try:
        keyring.delete_password("HeronIDP", TEST_NAME)
    except Exception:
        pass


def test_credential_manager_round_trip_for_test_entry(clean_entry):
    key = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    keyring.set_password("HeronIDP", TEST_NAME, key)
    assert keyring.get_password("HeronIDP", TEST_NAME) == key
    keyring.delete_password("HeronIDP", TEST_NAME)
    assert keyring.get_password("HeronIDP", TEST_NAME) is None


def test_key_recovery_from_escrow_decrypts_original_document(clean_entry):
    key_text = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    ring = dc.KeyRing(active=base64.urlsafe_b64decode(key_text))
    blob = dc.encrypt_document(PDF, DOC, ring)
    original_sha = hashlib.sha256(PDF).hexdigest()

    with private_tempdir(prefix="heron_escrow_") as escrow_dir:
        escrow_file = escrow_dir / "escrow.txt"
        escrow_file.write_text(key_text, encoding="ascii")
        # Simulate losing the store entry: it never existed or was removed.
        keyring.set_password("HeronIDP", TEST_NAME, "unused")
        keyring.delete_password("HeronIDP", TEST_NAME)
        assert keyring.get_password("HeronIDP", TEST_NAME) is None
        # Recover from escrow onto a fresh key ring and decrypt.
        recovered = dc.KeyRing(active=base64.urlsafe_b64decode(escrow_file.read_text(encoding="ascii")))
        restored = dc.decrypt_document(blob, DOC, recovered)
    assert hashlib.sha256(restored).hexdigest() == original_sha


def test_wrong_escrow_key_cannot_decrypt(clean_entry):
    ring = dc.KeyRing(active=os.urandom(32))
    blob = dc.encrypt_document(PDF, DOC, ring)
    with pytest.raises(dc.DocumentCryptoError):
        dc.decrypt_document(blob, DOC, dc.KeyRing(active=os.urandom(32)))


def test_encrypted_backup_round_trip_verifies_checksum(tmp_path):
    """Mirrors scripts/db_backup.py: encrypt, verify by decrypting, compare checksums."""
    key = Fernet.generate_key()
    dump = tmp_path / "heronidp_test.dump"
    dump.write_bytes(os.urandom(4096))
    original = dump.read_bytes()
    encrypted = dump.with_suffix(".dump.enc")
    encrypted.write_bytes(Fernet(key).encrypt(original))
    assert original not in encrypted.read_bytes()
    restored = Fernet(key).decrypt(encrypted.read_bytes())
    assert hashlib.sha256(restored).hexdigest() == hashlib.sha256(original).hexdigest()


def test_private_tempdir_is_removed_even_on_failure():
    with pytest.raises(RuntimeError):
        with private_tempdir() as d:
            (d / "work.tmp").write_bytes(b"x")
            raise RuntimeError("processing failed")
    assert not d.exists()
