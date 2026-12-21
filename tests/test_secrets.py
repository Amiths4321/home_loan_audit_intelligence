"""Secret lookup: keyring first, then environment; values never leak through errors."""
import keyring
import keyring.backend
import pytest

from src.security import secrets as sec


class MemoryKeyring(keyring.backend.KeyringBackend):
    priority = 1

    def __init__(self):
        self.store = {}

    def set_password(self, service, username, password):
        self.store[(service, username)] = password

    def get_password(self, service, username):
        return self.store.get((service, username))

    def delete_password(self, service, username):
        self.store.pop((service, username), None)


@pytest.fixture
def backend(monkeypatch):
    kr = MemoryKeyring()
    monkeypatch.setattr(keyring, "get_keyring", lambda: kr)
    keyring.set_keyring(kr)
    yield kr
    keyring.set_keyring(keyring.backends.fail.Keyring())


def test_keyring_value_wins_over_environment(backend, monkeypatch):
    monkeypatch.setenv("HERON_TEST_SECRET", "from-env")
    sec.set_secret("HERON_TEST_SECRET", "from-keyring")
    assert sec.get_secret("HERON_TEST_SECRET") == "from-keyring"


def test_falls_back_to_environment_then_default(backend, monkeypatch):
    monkeypatch.setenv("HERON_TEST_SECRET2", "from-env")
    assert sec.get_secret("HERON_TEST_SECRET2") == "from-env"
    monkeypatch.delenv("HERON_TEST_SECRET2")
    assert sec.get_secret("HERON_TEST_SECRET2", "fallback") == "fallback"


def test_rejects_empty_values(backend):
    with pytest.raises(ValueError):
        sec.set_secret("", "x")
    with pytest.raises(ValueError):
        sec.set_secret("NAME", "")


def test_missing_backend_does_not_raise(monkeypatch):
    def boom():
        raise RuntimeError("no backend")
    monkeypatch.setattr(keyring, "get_password", boom)
    monkeypatch.setenv("HERON_TEST_SECRET3", "env")
    assert sec.get_secret("HERON_TEST_SECRET3") == "env"
