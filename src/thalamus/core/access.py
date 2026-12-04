"""Access (spec §5.5): bearer tokens (only SHA-256 hashes are stored), rights and their resolution against the
current sources. No FastMCP here: both stores (the TOML's `[clients.*]`, later the app's database) serve the same
small protocol, so checking rights is the same code for both modes."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from collections.abc import Iterable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Protocol

from thalamus.core.config import ALL, ClientConfig, coded_error
from thalamus.core.envelope import Trust
from thalamus.core.messages import message


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_token() -> tuple[str, str]:
    """A fresh random token and its hash. 32 random bytes; plain SHA-256 suffices at this entropy."""
    token = secrets.token_urlsafe(32)
    return token, hash_token(token)


@dataclass(frozen=True)
class Rights:
    """One bundle of rights as configured (a client, a user or a group): names and `@all` in `read`, names only in
    `write`; `max_trust` limits this bundle's `read` alone."""

    read: tuple[str, ...] = ()
    write: tuple[str, ...] = ()
    max_trust: Trust | None = None


@dataclass(frozen=True)
class SourceInfo:
    """What resolving rights needs to know of a source."""

    trust: Trust
    writable: bool  # offers a tool that needs the right to write (`<name>:write`)


@dataclass(frozen=True)
class Grant:
    """Rights resolved against the current sources: the source names a request may read and write, and the names
    in the rights that match no (writable) source: a warning, never an error; they work again once the source is
    back. `limits`: per readable source the highest trust rank its items may have (the most generous bundle that
    makes it readable)."""

    write: frozenset[str]
    unknown: frozenset[str]
    limits: Mapping[str, int]

    @property
    def read(self) -> frozenset[str]:
        """The readable sources: those with a limit."""
        return frozenset(self.limits)


# Name of the user whose tool call is running. The interface sets it; sources may read it (write tools name
# branches and commits after it) without knowing the interface. Tasks started inside a call inherit it.
CLIENT: ContextVar[str | None] = ContextVar("thalamus_client", default=None)
# The resolved rights of the running call, set by the interface like CLIENT; memory_search_all reads it.
GRANT: ContextVar[Grant | None] = ContextVar("thalamus_grant", default=None)
# The running call's own trust limit (rank) on top of GRANT, e.g. memory_search_all's `max_trust`: sources honor it
# through within_grant before they cut their hits to a limit. None: no limit of its own.
CALL_MAX_TRUST: ContextVar[int | None] = ContextVar("thalamus_call_max_trust", default=None)


def _names(entry: str, sources: Mapping[str, SourceInfo]) -> set[str]:
    return set(sources) if entry == ALL else {entry}


def resolve_rights(bundles: Iterable[Rights], sources: Mapping[str, SourceInfo]) -> Grant:
    """The union of the bundles, each resolved on its own (its `max_trust` filters only its own `read` and limits
    the items read through it). Writing works only on a writable source and includes reading it, also beyond the
    bundle's `max_trust`."""
    limits: dict[str, int] = {}
    write: set[str] = set()
    unknown: set[str] = set()
    for bundle in bundles:
        named = set().union(*(_names(entry, sources) for entry in bundle.read))
        unknown |= named - sources.keys()
        limit = bundle.max_trust.rank if bundle.max_trust is not None else len(Trust)
        for name in named & sources.keys():
            if sources[name].trust.rank <= limit:
                limits[name] = max(limits.get(name, 0), limit)
        for name in bundle.write:
            if name in sources and sources[name].writable:
                write.add(name)
                limits[name] = len(Trust)
            else:
                unknown.add(name)
    return Grant(frozenset(write), frozenset(unknown), limits)


def within_grant(source: str, trust: Trust) -> bool:
    """Whether the running call may see an item of `source` with this (effective) trust: within the call's own
    CALL_MAX_TRUST, if set, and the caller's limit for `source`; the latter always for an internal call (no GRANT)."""
    call = CALL_MAX_TRUST.get()
    if call is not None and trust.rank > call:
        return False
    grant = GRANT.get()
    return grant is None or trust.rank <= grant.limits.get(source, len(Trust))


@dataclass(frozen=True)
class Principal:
    """The holder of a verified token: its user, the token's name, its `wait` and the user's bundles of rights
    (unresolved: they are resolved per request against the current sources)."""

    user: str
    token: str
    wait: float | None  # slower calls return a job ticket; None = wait until the end
    bundles: tuple[Rights, ...]


class AccessStore(Protocol):
    def verify(self, token: str) -> Principal | None: ...

    def principals(self) -> Iterable[Principal]: ...


class TomlClients(AccessStore):
    """`[clients.<n>]` (thalamus serve): each client is a user with exactly one token, named like the client, and one
    bundle of its own rights."""

    def __init__(self, clients: Mapping[str, ClientConfig]):
        self._clients = [
            (
                config.token_sha256,
                Principal(
                    user=name,
                    token=name,
                    wait=config.wait,
                    bundles=(Rights(tuple(config.read), tuple(config.write), config.max_trust),),
                ),
            )
            for name, config in clients.items()
        ]
        seen: dict[str, str] = {}
        for digest, principal in self._clients:
            if digest in seen:
                raise coded_error(message("config.shared_token", first=seen[digest], second=principal.user))
            seen[digest] = principal.user

    def verify(self, token: str) -> Principal | None:
        if not token:
            return None
        digest = hash_token(token)
        found = None
        for expected, principal in self._clients:  # no early exit: same work for every token
            if hmac.compare_digest(digest, expected):
                found = principal
        return found

    def principals(self) -> Iterable[Principal]:
        return [principal for _, principal in self._clients]
