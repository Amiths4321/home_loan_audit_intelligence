"""Central document encryption. Uses ephemeral keys only; no production key is read or created."""
import pytest

from src.security import document_crypto as dc

DOC = "doc-0001"
PDF = b"%PDF-1.7 synthetic loan agreement content"


@pytest.fixture
def ring():
    return dc.KeyRing(active=dc.os.urandom(32))


def test_round_trip_returns_identical_bytes(ring):
    blob = dc.encrypt_document(PDF, DOC, ring)
    assert dc.decrypt_document(blob, DOC, ring) == PDF


def test_plaintext_and_key_are_absent_from_envelope(ring):
    blob = dc.encrypt_document(PDF, DOC, ring)
    assert PDF not in blob and b"%PDF" not in blob
    assert ring.active not in blob
    assert blob.startswith(dc.MAGIC)


def test_each_write_uses_a_fresh_nonce(ring):
    a = dc.encrypt_document(PDF, DOC, ring)
    b = dc.encrypt_document(PDF, DOC, ring)
    assert a != b
    assert a[len(dc.MAGIC) + dc.KEY_ID_LEN:dc.HEADER_LEN] != b[len(dc.MAGIC) + dc.KEY_ID_LEN:dc.HEADER_LEN]


def test_tampered_ciphertext_fails(ring):
    blob = bytearray(dc.encrypt_document(PDF, DOC, ring))
    blob[-1] ^= 0x01
    with pytest.raises(dc.DocumentCryptoError):
        dc.decrypt_document(bytes(blob), DOC, ring)


def test_object_cannot_be_moved_to_another_document(ring):
    blob = dc.encrypt_document(PDF, DOC, ring)
    with pytest.raises(dc.DocumentCryptoError):
        dc.decrypt_document(blob, "doc-0002", ring)


def test_unknown_key_fails_closed(ring):
    blob = dc.encrypt_document(PDF, DOC, ring)
    other = dc.KeyRing(active=dc.os.urandom(32))
    with pytest.raises(dc.DocumentCryptoError):
        dc.decrypt_document(blob, DOC, other)


def test_retired_key_still_reads_old_objects(ring):
    blob = dc.encrypt_document(PDF, DOC, ring)
    rotated = dc.KeyRing(active=dc.os.urandom(32), retired={ring.active_id: ring.active})
    assert dc.decrypt_document(blob, DOC, rotated) == PDF


def test_truncated_envelope_fails(ring):
    blob = dc.encrypt_document(PDF, DOC, ring)
    with pytest.raises(dc.DocumentCryptoError):
        dc.decrypt_document(blob[: dc.HEADER_LEN + 4], DOC, ring)


def test_plaintext_is_never_accepted_as_encrypted(ring):
    with pytest.raises(dc.DocumentCryptoError):
        dc.decrypt_document(PDF, DOC, ring)


def test_no_key_configured_refuses_storage(monkeypatch):
    from src.security import secrets as sec
    monkeypatch.setattr(sec, "get_secret", lambda name, default=None: None)
    with pytest.raises(dc.DocumentCryptoError, match="not configured"):
        dc.encrypt_document(PDF, DOC)


def test_malformed_configured_key_is_rejected(monkeypatch):
    from src.security import secrets as sec
    monkeypatch.setattr(sec, "get_secret", lambda name, default=None: "not-a-valid-key")
    with pytest.raises(dc.DocumentCryptoError):
        dc.default_keyring()


def test_key_material_never_appears_in_error_messages(ring):
    try:
        dc.decrypt_document(b"HDOC1" + b"x" * 40, DOC, ring)
    except dc.DocumentCryptoError as exc:
        assert ring.active.hex() not in str(exc) and ring.active.decode("latin1") not in str(exc)


def test_empty_document_id_is_refused(ring):
    with pytest.raises(dc.DocumentCryptoError):
        dc.encrypt_document(PDF, "", ring)
