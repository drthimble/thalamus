"""Per-client bearer tokens (only SHA-256 hashes are stored) and scope checks. No FastMCP here."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from collections.abc import Mapping
from contextvars import ContextVar
from dataclasses import dataclass

from knowledge_proxy.core.config import ClientConfig, ConfigError

# Name of the client whose tool call is running. The interface sets it; sources may read it (write tools name
# branches and commits after it) without knowing the interface. Tasks started inside a call inherit it.
CLIENT: ContextVar[str | None] = ContextVar("kp_client", default=None)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_token() -> tuple[str, str]:
    """A fresh random token and its hash. 32 random bytes; plain SHA-256 suffices at this entropy."""
    token = secrets.token_urlsafe(32)
    return token, hash_token(token)


@dataclass(frozen=True)
class Identity:
    client_id: str
    scopes: frozenset[str]


class ClientRegistry:
    def __init__(self, clients: Mapping[str, ClientConfig]):
        self._clients = [(name, c.token_sha256, frozenset(c.scopes)) for name, c in clients.items()]
        self._waits = {name: c.wait for name, c in clients.items() if c.wait is not None}
        seen: dict[str, str] = {}
        for name, digest, _ in self._clients:
            if digest in seen:
                raise ConfigError(f"clients {seen[digest]!r} and {name!r} share the same token")
            seen[digest] = name

    def verify(self, token: str) -> Identity | None:
        if not token:
            return None
        digest = hash_token(token)
        found = None
        for name, expected, scopes in self._clients:  # no early exit: same work for every token
            if hmac.compare_digest(digest, expected):
                found = Identity(name, scopes)
        return found

    def scopes_for(self, client_id: str | None) -> frozenset[str]:
        """The scopes of a client; none for an unknown client or without identity (memory_search_all, §11a)."""
        return next((scopes for name, _, scopes in self._clients if name == client_id), frozenset())

    def wait_for(self, client_id: str | None) -> float | None:
        """How long a call of this client may run before it returns a job ticket; None = until the end."""
        return self._waits.get(client_id)

    @property
    def has_wait(self) -> bool:
        """True if any client gets job tickets (then the server offers `fetch_result`)."""
        return bool(self._waits)

    def check_scopes(self, offered: set[str]) -> None:
        """Fail if a client holds a scope the server does not offer (typo, removed source, ':write' of a wiki without a write mode)."""
        for name, _, scopes in self._clients:
            unknown = scopes - offered
            if unknown:
                raise ConfigError(
                    f"client {name!r}: unknown scopes {sorted(unknown)}; offered: {sorted(offered)}"
                )
