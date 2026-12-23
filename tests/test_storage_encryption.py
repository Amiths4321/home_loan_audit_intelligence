"""P0.3: documents are encrypted at rest by the storage facade. Throwaway key, temp folder only."""
import io

import pytest
from cryptography.fernet import Fernet

from src.security import document_crypto as dc
from src.storage.backend import DocumentStorage
from src.storage.local import LocalStorageBackend


@pytest.fixture()
def storage(tmp_path, monkeypatch):
    key = Fernet.generate_key().decode()  # test-only key, never stored on disk
    monkeypatch.setenv("HERON_DATA_KEY", key)
    monkeypatch.setattr(dc, "get_secret", lambda name, default=None: key if name == dc.KEY_NAME else default,
                        raising=False)
    return DocumentStorage(LocalStorageBackend(tmp_path))


PLAIN = b"%PDF-1.4 synthetic test document content, not borrower data"


def test_put_stores_ciphertext_not_plaintext(storage, tmp_path):
    storage.put("quarantine/t1.pdf", io.BytesIO(PLAIN))
    on_disk = (tmp_path / "quarantine" / "t1.pdf").read_bytes()
    assert on_disk.startswith(dc.MAGIC)
    assert PLAIN not in on_disk


def test_get_bytes_returns_the_original_document(storage):
    storage.put("quarantine/t2.pdf", io.BytesIO(PLAIN))
    assert storage.get_bytes("quarantine/t2.pdf") == PLAIN


def test_put_bytes_round_trip(storage):
    storage.put_bytes("quarantine/t3.pdf", PLAIN)
    assert storage.get_bytes("quarantine/t3.pdf") == PLAIN


def test_ciphertext_cannot_be_moved_to_another_key(storage, tmp_path):
    storage.put("quarantine/t4.pdf", io.BytesIO(PLAIN))
    # Renaming the object changes its bound identifier, so decryption must fail.
    (tmp_path / "quarantine" / "t4.pdf").rename(tmp_path / "quarantine" / "t5.pdf")
    with pytest.raises(Exception):
        storage.get_bytes("quarantine/t5.pdf")


def test_tampered_ciphertext_is_rejected(storage, tmp_path):
    storage.put("quarantine/t6.pdf", io.BytesIO(PLAIN))
    path = tmp_path / "quarantine" / "t6.pdf"
    blob = bytearray(path.read_bytes())
    blob[-1] ^= 0x01
    path.write_bytes(bytes(blob))
    with pytest.raises(Exception):
        storage.get_bytes("quarantine/t6.pdf")


def test_legacy_plaintext_object_is_still_readable(storage, tmp_path):
    (tmp_path / "quarantine").mkdir(parents=True, exist_ok=True)
    (tmp_path / "quarantine" / "legacy.pdf").write_bytes(PLAIN)
    assert storage.get_bytes("quarantine/legacy.pdf") == PLAIN


def test_refused_when_no_key_is_configured(tmp_path, monkeypatch):
    monkeypatch.delenv("HERON_DATA_KEY", raising=False)
    monkeypatch.setattr(dc, "get_secret", lambda name, default=None: default, raising=False)
    storage = DocumentStorage(LocalStorageBackend(tmp_path))
    with pytest.raises(dc.DocumentCryptoError):
        storage.put("quarantine/nokey.pdf", io.BytesIO(PLAIN))
    assert not (tmp_path / "quarantine" / "nokey.pdf").exists()
