import json
import os
from typing import Any

from cryptography.fernet import Fernet, InvalidToken


def _cipher() -> Fernet:
    key = os.environ.get("HERON_DATA_KEY")
    if not key:
        raise RuntimeError("HERON_DATA_KEY is not configured")
    try:
        return Fernet(key.encode("utf-8"))
    except (ValueError, TypeError) as exc:
        raise RuntimeError("HERON_DATA_KEY is invalid") from exc


def encrypt_json(data: dict[str, Any]) -> dict[str, str]:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    token = _cipher().encrypt(payload.encode("utf-8"))
    return {"algorithm": "fernet-v1", "ciphertext": token.decode("ascii")}


def decrypt_json(envelope: dict[str, str]) -> dict[str, Any]:
    if envelope.get("algorithm") != "fernet-v1":
        raise ValueError("Unsupported encrypted data format")
    try:
        plaintext = _cipher().decrypt(envelope["ciphertext"].encode("ascii"))
        result = json.loads(plaintext.decode("utf-8"))
    except (InvalidToken, KeyError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Encrypted data could not be validated") from exc
    if not isinstance(result, dict):
        raise ValueError("Encrypted payload must contain a JSON object")
    return result
