import pytest

from thalamus.core.access import (
    CALL_MAX_TRUST,
    GRANT,
    Principal,
    Rights,
    SourceInfo,
    TomlClients,
    hash_token,
    new_token,
    resolve_rights,
    within_grant,
)
from thalamus.core.config import ClientConfig, ConfigError
from thalamus.core.envelope import Trust

SOURCES = {
    "facts": SourceInfo(Trust.CURATED, False),
    "team": SourceInfo(Trust.CONVERSATIONAL, False),
    "agent": SourceInfo(Trust.UNVERIFIED, True),
    "web": SourceInfo(Trust.EXTERNAL, False),
}


def test_new_token_is_random_and_matches_hash():
    token1, digest1 = new_token()
    token2, _ = new_token()
    assert token1 != token2
    assert len(token1) >= 43
    assert hash_token(token1) == digest1
    # known vector: stored token_sha256 values in configs depend on this exact algorithm
    assert hash_token("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_all_with_max_trust():
    g = resolve_rights([Rights(read=("@all",), max_trust=Trust.CONVERSATIONAL)], SOURCES)
    assert g.read == {"facts", "team"}


def test_all_without_max_trust_is_every_source():
    g = resolve_rights([Rights(read=("@all",))], SOURCES)
    assert (g.read, g.write, g.unknown) == (set(SOURCES), set(), set())


def test_max_trust_is_per_bundle():
    g = resolve_rights([Rights(read=("@all",), max_trust=Trust.CURATED), Rights(read=("web",))], SOURCES)
    assert g.read == {"facts", "web"}


def test_max_trust_filters_named_sources_too():
    g = resolve_rights([Rights(read=("facts", "web"), max_trust=Trust.UNVERIFIED)], SOURCES)
    assert (g.read, g.unknown) == ({"facts"}, set())  # filtered out is not unknown


def test_write_implies_read_and_needs_writable():
    g = resolve_rights([Rights(write=("agent", "facts"))], SOURCES)
    assert (g.read, g.write, g.unknown) == ({"agent"}, {"agent"}, {"facts"})


def test_unknown_name_is_reported_not_raised():
    assert resolve_rights([Rights(read=("team_old",))], SOURCES).unknown == {"team_old"}
    g = resolve_rights([Rights(read=("gone",), write=("gone_too",))], SOURCES)
    assert (g.read, g.write, g.unknown) == (set(), set(), {"gone", "gone_too"})


def test_no_bundles_grant_nothing():
    g = resolve_rights([], SOURCES)
    assert (g.read, g.write, g.unknown) == (set(), set(), set())
    assert resolve_rights([Rights(read=("@all",))], {}).read == set()


def test_limits_take_the_most_generous_bundle_per_source():
    bundles = [
        Rights(read=("facts",), max_trust=Trust.CURATED),
        Rights(read=("@all",), max_trust=Trust.CONVERSATIONAL),
        Rights(read=("web",)),
        Rights(write=("agent",)),  # readable only through writing: no limit
    ]
    assert resolve_rights(bundles, SOURCES).limits == {"facts": 3, "team": 3, "web": 5, "agent": 5}
    one = resolve_rights([Rights(read=("facts", "team"), max_trust=Trust.SELECTED)], SOURCES)
    assert one.limits == {"facts": 2}  # only the sources it makes readable


def test_within_grant():
    assert within_grant("facts", Trust.EXTERNAL)  # an internal call (no GRANT) sees everything
    token = GRANT.set(resolve_rights([Rights(read=("facts",), max_trust=Trust.CURATED)], SOURCES))
    try:
        assert within_grant("facts", Trust.CURATED)
        assert not within_grant("facts", Trust.SELECTED)
        assert within_grant("elsewhere", Trust.EXTERNAL)  # no limit known for it
        call = CALL_MAX_TRUST.set(Trust.SELECTED.rank)  # the call's own limit (memory_search_all) on top
        try:
            assert within_grant("elsewhere", Trust.SELECTED) and not within_grant("elsewhere", Trust.CONVERSATIONAL)
            assert not within_grant("facts", Trust.SELECTED)  # the grant still limits
        finally:
            CALL_MAX_TRUST.reset(call)
    finally:
        GRANT.reset(token)
    call = CALL_MAX_TRUST.set(Trust.CURATED.rank)
    try:
        assert not within_grant("facts", Trust.SELECTED)  # also in an internal call
    finally:
        CALL_MAX_TRUST.reset(call)


def test_toml_clients_verify():
    store = TomlClients({"hermes": ClientConfig(token_sha256=hash_token("t"), read=["facts"], wait=40.0)})
    p = store.verify("t")
    assert (p.user, p.token, p.wait, p.bundles) == ("hermes", "hermes", 40.0, (Rights(read=("facts",)),))
    assert store.verify("x") is None and store.verify("") is None


def test_toml_clients_carry_write_and_max_trust():
    config = ClientConfig(token_sha256=hash_token("t"), read=["@all"], write=["agent"], max_trust=Trust.SELECTED)
    store = TomlClients({"laptop": config, "desktop": ClientConfig(token_sha256=hash_token("d"))})
    assert store.verify("t").bundles == (Rights(read=("@all",), write=("agent",), max_trust=Trust.SELECTED),)
    assert store.verify("d") == Principal("desktop", "desktop", None, (Rights(),))
    assert [p.user for p in store.principals()] == ["laptop", "desktop"]


def test_duplicate_tokens_are_rejected():
    with pytest.raises(ConfigError) as exc:
        TomlClients({name: ClientConfig(token_sha256=hash_token("same")) for name in ("a", "b")})
    assert "same token" in str(exc.value)
    assert "'a'" in str(exc.value) and "'b'" in str(exc.value)
    assert hash_token("same") not in str(exc.value)


def test_empty_token_never_matches():
    store = TomlClients({"empty": ClientConfig(token_sha256=hash_token(""))})
    assert store.verify("") is None
    assert TomlClients({}).verify("anything") is None
    assert list(TomlClients({}).principals()) == []
