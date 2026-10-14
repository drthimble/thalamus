import pytest

from knowledge_proxy.core.auth import ClientRegistry, hash_token, new_token
from knowledge_proxy.core.config import ClientConfig, ConfigError


def registry(**clients):
    """name=(token, scopes)"""
    return ClientRegistry(
        {
            name: ClientConfig(token_sha256=hash_token(token), scopes=scopes)
            for name, (token, scopes) in clients.items()
        }
    )


def test_new_token_is_random_and_matches_hash():
    token1, digest1 = new_token()
    token2, _ = new_token()
    assert token1 != token2
    assert len(token1) >= 43
    assert hash_token(token1) == digest1
    # known vector: stored token_sha256 values in configs depend on this exact algorithm
    assert hash_token("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_verify_returns_identity():
    r = registry(hermes=("tok-h", ["hindsight:read"]), laptop=("tok-l", []))
    identity = r.verify("tok-h")
    assert identity.client_id == "hermes"
    assert identity.scopes == frozenset({"hindsight:read"})
    assert r.verify("tok-l").client_id == "laptop"
    assert r.verify("tok-l").scopes == frozenset()
    assert r.verify("wrong") is None


def test_duplicate_tokens_are_rejected():
    with pytest.raises(ConfigError) as exc:
        registry(a=("same", []), b=("same", []))
    assert "same token" in str(exc.value)
    assert "'a'" in str(exc.value) and "'b'" in str(exc.value)


def test_check_scopes_rejects_unknown_scopes():
    r = registry(hermes=("t", ["hindsight:read", "hindsight:write"]))
    with pytest.raises(ConfigError) as exc:
        r.check_scopes({"hindsight:read"})
    assert "hindsight:write" in str(exc.value)
    assert "hermes" in str(exc.value)
    registry(ok=("t2", ["hindsight:read"])).check_scopes({"hindsight:read"})


def test_empty_token_never_matches():
    r = registry(empty=("", []))
    assert r.verify("") is None
    assert ClientRegistry({}).verify("anything") is None


def test_wait_for_returns_the_client_wait():
    r = ClientRegistry(
        {
            "desktop": ClientConfig(token_sha256=hash_token("tok-d"), wait=40.0),
            "hermes": ClientConfig(token_sha256=hash_token("tok-h")),
        }
    )
    assert r.wait_for("desktop") == 40.0
    assert r.wait_for("hermes") is None
    assert r.wait_for(None) is None
    assert r.has_wait
    assert not registry(hermes=("tok-h", [])).has_wait


def test_scopes_for_returns_the_client_scopes():
    r = registry(hermes=("tok-h", ["hindsight:read", "memory:read"]))
    assert r.scopes_for("hermes") == frozenset({"hindsight:read", "memory:read"})
    assert r.scopes_for("unknown") == frozenset()
    assert r.scopes_for(None) == frozenset()
