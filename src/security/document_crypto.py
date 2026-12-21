"""Central document encryption: AES-256-GCM, authenticated, no plaintext fallback.

Envelope layout (all fields fixed-size except the ciphertext):

    b"HDOC1" | key_id (16 bytes) | nonce (12 bytes) | ciphertext + GCM tag (16 bytes)

* The document_id is bound as associated data, so a ciphertext cannot be moved to another document.
* A fresh random nonce is used for every object.
* Decryption fails closed: a missing key, an unknown key_id, a bad tag, a wrong document_id or a
  truncated envelope raises DocumentCryptoError. Nothing is returned, nothing is written in plaintext.
* Keys are never logged, returned in errors or included in the envelope.

Keys are supplied by a KeyProvider. The default provider reads the active key from the secrets
store (Windows Credential Manager, then the environment). Tests inject ephemeral keys.
"""
from __future__ import annotations

import base64
import hashlib
import os
import secrets as _secrets
from dataclasses import dataclass, field

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"HDOC1"
KEY_ID_LEN = 16
NONCE_LEN = 12
TAG_LEN = 16
HEADER_LEN = len(MAGIC) + KEY_ID_LEN + NONCE_LEN
KEY_NAME = "HERON_DATA_KEY"


class DocumentCryptoError(Exception):
    """Encryption or decryption failed. The message never contains key or plaintext material."""


def key_id_for(key: bytes) -> bytes:
    return hashlib.sha256(b"heron-doc-key-id:" + key).digest()[:KEY_ID_LEN]


def _decode_key(text: str) -> bytes:
    """Accept a urlsafe-base64 32-byte key (the format Fernet keys use)."""
    try:
        raw = base64.urlsafe_b64decode(text.encode("ascii"))
    except (ValueError, UnicodeError) as exc:
        raise DocumentCryptoError("configured document key is not valid base64") from exc
    if len(raw) != 32:
        raise DocumentCryptoError("configured document key must be 32 bytes")
    return raw


@dataclass
class KeyRing:
    """Active key for new writes, plus retired keys still needed to read older objects."""

    active: bytes
    retired: dict[bytes, bytes] = field(default_factory=dict)  # key_id -> key

    def __post_init__(self):
        if len(self.active) != 32:
            raise DocumentCryptoError("active key must be 32 bytes")

    @property
    def active_id(self) -> bytes:
        return key_id_for(self.active)

    def key_for(self, key_id: bytes) -> bytes:
        if key_id == self.active_id:
            return self.active
        if key_id in self.retired:
            return self.retired[key_id]
        raise DocumentCryptoError("object was encrypted with a key that is not available")


def default_keyring() -> KeyRing:
    """Production source: Windows Credential Manager (service identity), then the environment."""
    from src.security.secrets import get_secret

    text = get_secret(KEY_NAME)
    if not text:
        raise DocumentCryptoError("document encryption key is not configured; storage is refused")
    return KeyRing(active=_decode_key(text))


def encrypt_document(plaintext: bytes, document_id: str, keyring: KeyRing | None = None) -> bytes:
    if not isinstance(plaintext, (bytes, bytearray)):
        raise DocumentCryptoError("plaintext must be bytes")
    if not document_id:
        raise DocumentCryptoError("document_id is required")
    ring = keyring or default_keyring()
    nonce = _secrets.token_bytes(NONCE_LEN)
    key_id = ring.active_id
    aad = document_id.encode("utf-8") + MAGIC + key_id
    try:
        ciphertext = AESGCM(ring.active).encrypt(nonce, bytes(plaintext), aad)
    except Exception as exc:  # never include key or plaintext material in the message
        raise DocumentCryptoError("encryption failed") from exc
    return MAGIC + key_id + nonce + ciphertext


def is_encrypted(blob: bytes) -> bool:
    return bytes(blob[: len(MAGIC)]) == MAGIC


def decrypt_document(blob: bytes, document_id: str, keyring: KeyRing | None = None) -> bytes:
    if not is_encrypted(blob):
        # Plaintext is never accepted as if it were encrypted.
        raise DocumentCryptoError("object is not in the encrypted format")
    if len(blob) < HEADER_LEN + TAG_LEN:
        raise DocumentCryptoError("encrypted object is truncated")
    ring = keyring or default_keyring()
    key_id = bytes(blob[len(MAGIC): len(MAGIC) + KEY_ID_LEN])
    nonce = bytes(blob[len(MAGIC) + KEY_ID_LEN: HEADER_LEN])
    ciphertext = bytes(blob[HEADER_LEN:])
    key = ring.key_for(key_id)
    aad = document_id.encode("utf-8") + MAGIC + key_id
    try:
        return AESGCM(key).decrypt(nonce, ciphertext, aad)
    except InvalidTag as exc:
        raise DocumentCryptoError("integrity check failed: wrong document, wrong key or tampered object") from exc
