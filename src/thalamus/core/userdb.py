"""Users, groups and tokens of the app (`thalamus app`, spec §5.5) in SQLite, instead of `[clients.*]` in the TOML.
Tokens are stored as SHA-256 only. `DbAccess` serves the same small protocol as `TomlClients`."""

from __future__ import annotations

import contextlib
import json
import math
import os
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, get_args

from thalamus.core.access import AccessStore, Principal, Rights, hash_token, new_token
from thalamus.core.config import ALL, NAME_RULE, check_rights, valid_name
from thalamus.core.envelope import Trust

# The client a token was made for (the UI's snippets).
Kind = Literal["claude_code", "claude_desktop", "hermes", "other"]
TOUCH_EVERY = 60.0  # seconds; `last_used` is written at most this often per token

_DDL = """
CREATE TABLE IF NOT EXISTS users (
  name      TEXT PRIMARY KEY,
  email     TEXT,
  admin     INTEGER NOT NULL DEFAULT 0,
  read      TEXT NOT NULL DEFAULT '[]',
  write     TEXT NOT NULL DEFAULT '[]',
  max_trust TEXT
);
CREATE TABLE IF NOT EXISTS groups (
  name      TEXT PRIMARY KEY,
  read      TEXT NOT NULL DEFAULT '[]',
  write     TEXT NOT NULL DEFAULT '[]',
  max_trust TEXT
);
CREATE TABLE IF NOT EXISTS members (
  user TEXT NOT NULL REFERENCES users(name) ON DELETE CASCADE,
  grp  TEXT NOT NULL REFERENCES groups(name) ON DELETE CASCADE,
  PRIMARY KEY (user, grp)
);
CREATE TABLE IF NOT EXISTS tokens (
  user      TEXT NOT NULL REFERENCES users(name) ON DELETE CASCADE,
  name      TEXT NOT NULL,
  sha256    TEXT NOT NULL UNIQUE,
  wait      REAL,
  kind      TEXT NOT NULL,
  created   TEXT NOT NULL,
  last_used TEXT,
  PRIMARY KEY (user, name)
);
"""


class DbError(ValueError):
    """A refused change. Messages name users, groups and tokens by name, never a token or an invalid value (it may
    be a pasted token)."""


@dataclass(frozen=True)
class User:
    name: str
    email: str | None = None
    admin: bool = False
    groups: tuple[str, ...] = ()  # group names, in name order when read
    rights: Rights = Rights()  # the user's own bundle


@dataclass(frozen=True)
class Group:
    name: str
    rights: Rights = Rights()


@dataclass(frozen=True)
class TokenRow:
    """A token as listed: never the token itself. Times are ISO-8601 UTC, in seconds."""

    user: str
    name: str
    kind: Kind
    wait: float | None  # slower calls return a job ticket; None = wait until the end
    created: str
    last_used: str | None


def iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, UTC).isoformat(timespec="seconds")


def _check_name(name: str, what: str) -> None:
    if not valid_name(name):
        raise DbError(f"{what} names {NAME_RULE}")


def _check_rights(rights: Rights, where: str) -> None:
    try:
        check_rights(rights.read, rights.write)
    except ValueError as error:
        raise DbError(f"{where}: {error}") from None
    if rights.max_trust is not None and not isinstance(rights.max_trust, Trust):
        raise DbError(f"{where}: max_trust must be a trust level")


def _rights_columns(rights: Rights) -> tuple[str, str, str | None]:
    max_trust = rights.max_trust.value if rights.max_trust is not None else None
    return json.dumps(list(rights.read)), json.dumps(list(rights.write)), max_trust


def _rights(read: str, write: str, max_trust: str | None) -> Rights:
    return Rights(
        tuple(json.loads(read)), tuple(json.loads(write)), Trust(max_trust) if max_trust is not None else None
    )


def _due(last_used: str | None, now: float) -> bool:
    """Whether `last_used` is to be written again; a value that is no ISO time (`touch` takes any string) is due."""
    if last_used is None:
        return True
    try:
        return now - datetime.fromisoformat(last_used).timestamp() >= TOUCH_EVERY
    except ValueError:
        return True


def _token_row(row: sqlite3.Row) -> TokenRow:
    return TokenRow(row["user"], row["name"], row["kind"], row["wait"], row["created"], row["last_used"])


class UserDb:
    """One connection, shared by the event loop and worker threads; a lock serializes every operation."""

    def __init__(self, path: Path):
        self._lock = threading.Lock()
        with contextlib.suppress(OSError):  # a new file is the user's alone; its -wal and -shm take its mode
            os.close(os.open(path, os.O_CREAT | os.O_EXCL, 0o600))
        self._con = sqlite3.connect(path, check_same_thread=False)
        self._con.row_factory = sqlite3.Row
        self._con.execute("PRAGMA journal_mode=WAL")
        self._con.execute("PRAGMA foreign_keys=ON")
        self._con.executescript(_DDL)

    def close(self) -> None:
        with self._lock:
            self._con.close()

    # --- users

    def _users(self, where: str = "", args: Sequence[object] = ()) -> list[User]:
        rows = self._con.execute(f"SELECT * FROM users {where} ORDER BY name", args).fetchall()
        members: dict[str, list[str]] = {}
        for user, grp in self._con.execute("SELECT user, grp FROM members ORDER BY grp"):
            members.setdefault(user, []).append(grp)
        return [
            User(
                name=row["name"],
                email=row["email"],
                admin=bool(row["admin"]),
                groups=tuple(members.get(row["name"], ())),
                rights=_rights(row["read"], row["write"], row["max_trust"]),
            )
            for row in rows
        ]

    def users(self) -> list[User]:
        with self._lock:
            return self._users()

    def user(self, name: str) -> User | None:
        with self._lock:
            found = self._users("WHERE name = ?", (name,))
        return found[0] if found else None

    def save_user(self, user: User) -> None:
        """Create or replace the user; its memberships become `user.groups`, its tokens stay."""
        _check_name(user.name, "user")
        for group in user.groups:
            _check_name(group, "group")
        _check_rights(user.rights, f"user {user.name!r}")
        with self._lock, self._con:
            known = {row[0] for row in self._con.execute("SELECT name FROM groups")}
            for group in user.groups:
                if group not in known:
                    raise DbError(f"user {user.name!r}: unknown group {group!r}")
            # An upsert, not INSERT OR REPLACE: replacing deletes the row, and with it the user's tokens.
            self._con.execute(
                "INSERT INTO users (name, email, admin, read, write, max_trust) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(name) DO UPDATE SET email = excluded.email, admin = excluded.admin, "
                "read = excluded.read, write = excluded.write, max_trust = excluded.max_trust",
                (user.name, user.email, int(user.admin), *_rights_columns(user.rights)),
            )
            self._con.execute("DELETE FROM members WHERE user = ?", (user.name,))
            self._con.executemany(
                "INSERT INTO members (user, grp) VALUES (?, ?)", [(user.name, group) for group in set(user.groups)]
            )

    def delete_user(self, name: str) -> None:
        """Its tokens and memberships go with it."""
        with self._lock, self._con:
            self._con.execute("DELETE FROM users WHERE name = ?", (name,))

    def ensure_first_user(self, account: str) -> str | None:
        """Only while no user exists: create one named after the OS account (or `me`) who reads every source.
        Returns its name, else None."""
        name = account if valid_name(account) else "me"
        with self._lock, self._con:
            if self._con.execute("SELECT 1 FROM users LIMIT 1").fetchone():
                return None
            self._con.execute("INSERT INTO users (name, read) VALUES (?, ?)", (name, json.dumps([ALL])))
        return name

    # --- groups

    def _groups(self) -> list[Group]:
        rows = self._con.execute("SELECT * FROM groups ORDER BY name")
        return [Group(row["name"], _rights(row["read"], row["write"], row["max_trust"])) for row in rows]

    def groups(self) -> list[Group]:
        with self._lock:
            return self._groups()

    def save_group(self, group: Group) -> None:
        """Create or replace the group; its members stay."""
        _check_name(group.name, "group")
        _check_rights(group.rights, f"group {group.name!r}")
        with self._lock, self._con:
            self._con.execute(
                "INSERT INTO groups (name, read, write, max_trust) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(name) DO UPDATE SET read = excluded.read, write = excluded.write, "
                "max_trust = excluded.max_trust",
                (group.name, *_rights_columns(group.rights)),
            )

    def delete_group(self, name: str) -> None:
        """Its memberships go with it; the users stay."""
        with self._lock, self._con:
            self._con.execute("DELETE FROM groups WHERE name = ?", (name,))

    # --- tokens

    def tokens(self) -> list[TokenRow]:
        with self._lock:
            rows = self._con.execute("SELECT * FROM tokens ORDER BY user, name").fetchall()
        return [_token_row(row) for row in rows]

    def add_token(self, user: str, name: str, kind: Kind, wait: float | None) -> str:
        """A new token for the user. Returns the token; only its hash is stored."""
        _check_name(user, "user")  # before naming it in a message: it may come from a form field
        _check_name(name, "token")
        if kind not in get_args(Kind):
            raise DbError(f"token kind must be one of {list(get_args(Kind))}")
        if wait is not None and not (math.isfinite(wait) and wait > 0):
            raise DbError("wait must be a positive number of seconds")
        token, digest = new_token()
        with self._lock, self._con:
            if not self._con.execute("SELECT 1 FROM users WHERE name = ?", (user,)).fetchone():
                raise DbError(f"unknown user {user!r}")
            if self._con.execute("SELECT 1 FROM tokens WHERE user = ? AND name = ?", (user, name)).fetchone():
                raise DbError(f"user {user!r} already has a token named {name!r}")
            self._con.execute(
                "INSERT INTO tokens (user, name, sha256, wait, kind, created) VALUES (?, ?, ?, ?, ?, ?)",
                (user, name, digest, wait, kind, iso(time.time())),
            )
        return token

    def delete_token(self, user: str, name: str) -> None:
        with self._lock, self._con:
            self._con.execute("DELETE FROM tokens WHERE user = ? AND name = ?", (user, name))

    def touch(self, sha256: str, now: str) -> None:
        """Record a use of the token with this hash."""
        with self._lock, self._con:
            self._con.execute("UPDATE tokens SET last_used = ? WHERE sha256 = ?", (now, sha256))

    def _holders(self, where: str = "", args: Sequence[object] = ()) -> list[tuple[TokenRow, tuple[Rights, ...]]]:
        """Tokens with their user's bundles: own rights, then the groups' in name order. One read under the lock."""
        with self._lock:
            rows = self._con.execute(f"SELECT * FROM tokens {where} ORDER BY user, name", args).fetchall()
            if not rows:
                return []
            users = {user.name: user for user in self._users()}
            groups = {group.name: group.rights for group in self._groups()}
        return [
            (_token_row(row), (users[row["user"]].rights, *(groups[name] for name in users[row["user"]].groups)))
            for row in rows
        ]

    def holder(self, sha256: str) -> tuple[TokenRow, tuple[Rights, ...]] | None:
        """The token with this hash and its user's bundles (DbAccess.verify)."""
        found = self._holders("WHERE sha256 = ?", (sha256,))
        return found[0] if found else None

    def holders(self) -> list[tuple[TokenRow, tuple[Rights, ...]]]:
        """Every token with its user's bundles (DbAccess.principals)."""
        return self._holders()


class DbAccess(AccessStore):
    """The app's tokens: a user may hold several, each with its own name and `wait`; rights are the user's own
    bundle plus one per group."""

    def __init__(self, db: UserDb, *, clock: Callable[[], float] = time.time):
        self._db = db
        self._clock = clock

    def verify(self, token: str) -> Principal | None:
        if not token:
            return None
        digest = hash_token(token)
        found = self._db.holder(digest)  # an indexed lookup of the hash: no timing hint about the token
        if found is None:
            return None
        row, bundles = found
        now = self._clock()
        if _due(row.last_used, now):
            self._db.touch(digest, iso(now))
        return Principal(user=row.user, token=row.name, wait=row.wait, bundles=bundles)

    def principals(self) -> Iterable[Principal]:
        return [
            Principal(user=row.user, token=row.name, wait=row.wait, bundles=bundles)
            for row, bundles in self._db.holders()
        ]
