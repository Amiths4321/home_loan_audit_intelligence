import json
import os
import secrets

import redis


# Set PKCE_REDIS_URL in your environment, or use this local default.
# For a Redis server with authentication/TLS, set the full URL in the environment.
REDIS_URL = os.getenv("PKCE_REDIS_URL", "redis://localhost:6379/0")
PKCE_TTL_SECONDS = 300
KEY_PREFIX = "pkce:test:"


def get_redis_client():
    return redis.Redis.from_url(
        REDIS_URL,
        decode_responses=True,
        socket_connect_timeout=5,
        socket_timeout=5,
    )


def save_pending_pkce(client, state, transaction):
    """Save one PKCE transaction with an expiry."""
    if not state:
        raise ValueError("state must not be empty")

    key = f"{KEY_PREFIX}{state}"
    value = json.dumps(transaction)
    client.set(key, value, ex=PKCE_TTL_SECONDS)


def take_pending_pkce(client, state):
    """Atomically retrieve and delete a transaction. Requires Redis 6.2+."""
    if not state:
        return None

    key = f"{KEY_PREFIX}{state}"
    value = client.getdel(key)

    if value is None:
        return None

    try:
        transaction = json.loads(value)
    except json.JSONDecodeError as exc:
        raise ValueError("Stored PKCE transaction is invalid JSON") from exc

    if not isinstance(transaction, dict):
        raise ValueError("Stored PKCE transaction must be a JSON object")

    return transaction


def main():
    client = get_redis_client()

    # Confirm Redis is reachable before testing.
    client.ping()
    print("Redis connection: OK")

    state = secrets.token_urlsafe(32)
    expected = {
        "code_verifier": secrets.token_urlsafe(48),
        "redirect_uri": "http://localhost:8505/",
    }

    save_pending_pkce(client, state, expected)
    print("Save transaction: OK")

    first_result = take_pending_pkce(client, state)
    assert first_result == expected, "First retrieval did not return the saved transaction"
    print("First retrieval: OK")

    second_result = take_pending_pkce(client, state)
    assert second_result is None, "Transaction was available more than once"
    print("Second retrieval: OK — transaction was consumed")

    print("PASS: PKCE transaction can be retrieved only once.")


if __name__ == "__main__":
    main()
