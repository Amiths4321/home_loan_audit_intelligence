import pytest

from src.security.data_encryption import encrypt_json, decrypt_json


def test_encrypted_data_round_trip():
    original = {"borrower_name": "Synthetic Test", "amount": "2500000"}
    encrypted = encrypt_json(original)
    assert encrypted["algorithm"] == "fernet-v1"
    assert original["borrower_name"] not in encrypted["ciphertext"]
    assert decrypt_json(encrypted) == original


def test_invalid_ciphertext_is_rejected():
    with pytest.raises(ValueError):
        decrypt_json({"algorithm": "fernet-v1", "ciphertext": "invalid"})


def test_unsupported_encryption_version_is_rejected():
    with pytest.raises(ValueError):
        decrypt_json({"algorithm": "unknown", "ciphertext": "invalid"})
