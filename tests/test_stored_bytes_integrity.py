"""Worker integrity check: stored bytes must match the checksum recorded at upload."""
import hashlib

from src.workers.tasks import verify_stored_bytes


def test_matching_checksum_passes():
    data = b"synthetic document"
    assert verify_stored_bytes(data, hashlib.sha256(data).hexdigest()) is True


def test_tampered_bytes_fail():
    data = b"synthetic document"
    assert verify_stored_bytes(data + b"x", hashlib.sha256(data).hexdigest()) is False


def test_no_recorded_checksum_is_not_a_failure():
    assert verify_stored_bytes(b"anything", None) is True


def test_checksum_comparison_is_case_insensitive():
    data = b"synthetic"
    assert verify_stored_bytes(data, hashlib.sha256(data).hexdigest().upper()) is True
