import os
from contextlib import closing

import pytest

from thalamus.core.access import Rights, hash_token
from thalamus.core.config import ClientConfig, check_rights
from thalamus.core.envelope import Trust
from thalamus.core.userdb import DbAccess, DbError, Group, TokenRow, User, UserDb


@pytest.fixture
def opened():
    """Opens a UserDb and closes it after the test (an unclosed connection warns)."""
    dbs: list[UserDb] = []

    def open_db(path) -> UserDb:
        dbs.append(UserDb(path))
        return dbs[-1]

    yield open_db
    for db in dbs:
        db.close()


@pytest.fixture
def new(opened, tmp_path):
    return lambda: opened(tmp_path / "t.db")


@pytest.fixture
def seeded(new) -> UserDb:
    db = new()
    db.save_user(User("anna"))
    return db


def test_first_user_from_account(new):
    db = new()
    assert db.ensure_first_user("tcgoellnitz") == "tcgoellnitz"
    assert db.users() == [User("tcgoellnitz", rights=Rights(read=("@all",)))]
    assert db.ensure_first_user("other") is None


def test_first_user_falls_back_to_me(new):
    assert new().ensure_first_user("Tobias G.") == "me"


def test_token_stored_as_hash_only(tmp_path, seeded, new):
    db = seeded
    token = db.add_token("anna", "laptop", "claude_code", None)
    db.close()
    stored = "".join(path.read_bytes().decode("latin-1") for path in tmp_path.iterdir())  # db, -wal, -shm
    assert token not in stored
    assert DbAccess(new()).verify(token).token == "laptop"


def test_token_rows(seeded):
    db = seeded
    db.add_token("anna", "laptop", "claude_desktop", 30.0)
    [row] = db.tokens()
    assert (row.user, row.name, row.kind, row.wait, row.last_used) == ("anna", "laptop", "claude_desktop", 30.0, None)
    assert row.created.endswith("+00:00") and len(row.created) == 25  # ISO-8601 UTC, seconds
    assert isinstance(row, TokenRow)


def test_rights_are_own_plus_groups(new):
    db = new()
    db.save_group(Group("zeta", Rights(write=("agent",))))
    db.save_group(Group("team", Rights(read=("wiki2",), max_trust=Trust.CONVERSATIONAL)))
    db.save_group(Group("other", Rights(read=("x",))))
    db.save_user(User("anna", groups=("zeta", "team"), rights=Rights(read=("hs1",))))
    p = DbAccess(db).verify(db.add_token("anna", "t", "other", 40.0))
    assert (p.user, p.wait, p.bundles) == (
        "anna",
        40.0,
        (Rights(read=("hs1",)), Rights(read=("wiki2",), max_trust=Trust.CONVERSATIONAL), Rights(write=("agent",))),
    )


def test_user_round_trip(new):
    db = new()
    db.save_group(Group("b"))
    db.save_group(Group("a", Rights(read=("@all",), write=("agent",), max_trust=Trust.SELECTED)))
    user = User("anna", email="anna@example.org", admin=True, groups=("a", "b"), rights=Rights(read=("x",)))
    db.save_user(user)
    assert db.user("anna") == user
    assert db.user("bob") is None
    assert db.groups() == [
        Group("a", Rights(read=("@all",), write=("agent",), max_trust=Trust.SELECTED)),
        Group("b"),
    ]


def test_save_user_replaces_and_keeps_tokens(new):
    db = new()
    db.save_group(Group("team"))
    db.save_user(User("anna", groups=("team",)))
    token = db.add_token("anna", "laptop", "other", None)
    db.save_user(User("anna", admin=True))
    assert db.user("anna") == User("anna", admin=True)  # memberships replaced
    assert DbAccess(db).verify(token) is not None  # tokens stay


def test_save_group_keeps_members(new):
    db = new()
    db.save_group(Group("team"))
    db.save_user(User("anna", groups=("team",)))
    db.save_group(Group("team", Rights(read=("x",))))
    assert db.user("anna").groups == ("team",)


def test_unknown_group_refused(new):
    db = new()
    with pytest.raises(DbError, match="'team'"):
        db.save_user(User("anna", groups=("team",)))
    assert db.users() == []


def test_token_names_unique_per_user(seeded):
    db = seeded
    db.save_user(User("bob"))
    db.add_token("anna", "laptop", "claude_code", None)
    with pytest.raises(DbError, match="'anna'.*'laptop'"):
        db.add_token("anna", "laptop", "claude_code", None)
    db.add_token("bob", "laptop", "claude_code", None)
    assert [(row.user, row.name) for row in db.tokens()] == [("anna", "laptop"), ("bob", "laptop")]


def test_add_token_checks_user_kind_and_wait(seeded):
    db = seeded
    with pytest.raises(DbError, match="'bob'"):
        db.add_token("bob", "laptop", "other", None)
    with pytest.raises(DbError):
        db.add_token("anna", "laptop", "cursor", None)  # type: ignore[arg-type]
    for wait in (0.0, -1.0, float("inf"), float("nan")):
        with pytest.raises(DbError):
            db.add_token("anna", "laptop", "other", wait)
    assert db.tokens() == []


def test_add_token_for_hermes(seeded):
    seeded.add_token("anna", "hermes", "hermes", None)
    assert [(row.name, row.kind, row.wait) for row in seeded.tokens()] == [("hermes", "hermes", None)]


def test_delete_token(seeded):
    db = seeded
    token = db.add_token("anna", "laptop", "other", None)
    db.delete_token("anna", "laptop")
    assert db.tokens() == []
    assert DbAccess(db).verify(token) is None


def test_delete_user_drops_tokens(new):
    db = new()
    db.save_group(Group("team"))
    db.save_user(User("anna", groups=("team",)))
    token = db.add_token("anna", "laptop", "other", None)
    db.delete_user("anna")
    assert DbAccess(db).verify(token) is None
    assert (db.users(), db.tokens(), db.groups()) == ([], [], [Group("team")])


def test_delete_group_keeps_users(new):
    db = new()
    db.save_group(Group("team", Rights(read=("x",))))
    db.save_user(User("anna", groups=("team",)))
    token = db.add_token("anna", "laptop", "other", None)
    db.delete_group("team")
    assert db.groups() == []
    assert db.user("anna") == User("anna")
    assert DbAccess(db).verify(token).bundles == (Rights(),)


@pytest.mark.parametrize(
    "save",
    [
        lambda db, bad: db.save_user(User(bad)),
        lambda db, bad: db.save_user(User("anna", rights=Rights(read=(bad,)))),
        lambda db, bad: db.save_user(User("anna", rights=Rights(write=(bad,)))),
        lambda db, bad: db.save_user(User("anna", groups=(bad,))),
        lambda db, bad: db.save_group(Group(bad)),
        lambda db, bad: db.save_group(Group("team", Rights(read=(bad,)))),
        lambda db, bad: db.add_token("anna", bad, "other", None),
        lambda db, bad: db.add_token(bad, "laptop", "other", None),
    ],
)
@pytest.mark.parametrize("bad", ["Anna", "Pasted Tok3n"])
def test_invalid_names_and_rights_refused(seeded, save, bad):
    db = seeded
    with pytest.raises(DbError) as info:
        save(db, bad)
    assert bad not in str(info.value)
    assert db.users() == [User("anna")] and db.groups() == [] and db.tokens() == []


def test_groups_refused_in_write(seeded):
    with pytest.raises(DbError, match="no groups"):
        seeded.save_user(User("anna", rights=Rights(write=("@all",))))


def test_last_used_written_at_most_once_a_minute(seeded):
    db = seeded
    token = db.add_token("anna", "laptop", "other", None)
    now = [1_800_000_000.0]
    access = DbAccess(db, clock=lambda: now[0])
    access.verify(token)
    first = db.tokens()[0].last_used
    assert first == "2027-01-15T08:00:00+00:00"
    now[0] += 59
    access.verify(token)
    assert db.tokens()[0].last_used == first
    now[0] += 1
    access.verify(token)
    assert db.tokens()[0].last_used == "2027-01-15T08:01:00+00:00"


def test_unparsable_last_used_is_due(seeded):
    token = seeded.add_token("anna", "laptop", "other", None)
    seeded.touch(hash_token(token), "not a time")
    assert DbAccess(seeded, clock=lambda: 1_800_000_000.0).verify(token).token == "laptop"
    assert seeded.tokens()[0].last_used == "2027-01-15T08:00:00+00:00"


def test_touch(seeded):
    db = seeded
    token = db.add_token("anna", "laptop", "other", None)
    db.touch(hash_token(token), "2026-11-25T12:00:00+00:00")
    assert db.tokens()[0].last_used == "2026-11-25T12:00:00+00:00"


def test_verify_unknown_and_empty(seeded):
    db = seeded
    db.add_token("anna", "laptop", "other", None)
    access = DbAccess(db)
    assert access.verify("x") is None
    assert access.verify("") is None


def test_principals_one_per_token(seeded):
    db = seeded
    db.save_group(Group("team", Rights(read=("x",))))
    db.save_user(User("bob", groups=("team",)))
    db.add_token("anna", "laptop", "other", 10.0)
    db.add_token("anna", "phone", "claude_desktop", None)
    db.add_token("bob", "laptop", "claude_code", None)
    got = [(p.user, p.token, p.wait, p.bundles) for p in DbAccess(db).principals()]
    assert got == [
        ("anna", "laptop", 10.0, (Rights(),)),
        ("anna", "phone", None, (Rights(),)),
        ("bob", "laptop", None, (Rights(), Rights(read=("x",)))),
    ]


def test_reopen_keeps_data(seeded, new):
    seeded.close()
    assert new().users() == [User("anna")]


def test_check_rights_messages_match_client_config():
    with pytest.raises(ValueError, match=r"one of \['@all'\]"):
        check_rights(("x y",), ())
    with pytest.raises(ValueError, match="no groups"):
        check_rights((), ("@all",))
    check_rights(("@all", "facts"), ("agent",))
    with pytest.raises(ValueError):
        check_rights(("@included",), ())
    with pytest.raises(ValueError, match="no groups"):
        ClientConfig(token_sha256="0" * 64, write=["@all"])


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_a_new_database_is_the_users_alone_and_one_that_is_there_keeps_its_mode(tmp_path):
    path = tmp_path / "x.db"
    before = os.umask(0o022)
    try:
        for mode in (0o600, 0o640):
            with closing(UserDb(path)):
                assert path.stat().st_mode & 0o777 == mode
            path.chmod(0o640)
    finally:
        os.umask(before)
