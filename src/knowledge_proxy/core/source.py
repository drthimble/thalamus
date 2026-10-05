"""The contract every source implements, plus an in-memory fake for tests."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.envelope import Envelope, Item, Trust

DisableFn = Callable[[set[str]], None]


class SourceError(Exception):
    """A source failed in an expected way (upstream down, upstream error). Shown to the client."""


@dataclass
class SmokeResult:
    source: str
    ok: bool
    detail: str
    latency_ms: int = 0
    warnings: list[str] = field(default_factory=list)


@runtime_checkable
class Source(Protocol):
    """Contract for a memory source. Rules the interface and the CLI rely on:

    - `name` is the config instance name; tools are `<name>_<verb>`, scopes `<name>:read|write`.
    - Building a source does no I/O; `start()` opens resources and must return promptly
      (spawn background tasks instead of awaiting long work).
    - `capabilities()` is cheap, side-effect free and returns the same tools on every call.
      Every handler parameter needs a type annotation (it becomes the tool's input schema).
    - `disable(names)` takes full tool names (`Capability.name`).
    - Expected failures raise `SourceError`; its message reaches the client verbatim, so it must
      not contain secrets. Any other exception is masked.
    - `smoke()` never raises and works without `start()` (the CLI calls it on unstarted sources);
      failures are reported as `SmokeResult(ok=False, ...)`.
    """

    name: str
    trust: Trust
    purpose: str

    def capabilities(self) -> list[Capability]: ...

    async def start(self, disable: DisableFn) -> None:
        """Called once at server start; `disable(names)` hides tools at runtime."""

    async def stop(self) -> None: ...

    async def smoke(self) -> SmokeResult: ...


class FakeSource:
    """In-memory source for tests: one `<name>_echo` tool."""

    def __init__(self, name: str = "fake", trust: Trust = Trust.CURATED, purpose: str = "Fake source."):
        self.name = name
        self.trust = trust
        self.purpose = purpose
        self.started = False
        self.stopped = False

    def capabilities(self) -> list[Capability]:
        async def echo(text: str) -> Envelope:
            return Envelope(source=self.name, trust=self.trust, items=[Item(ref="echo", content=text)])

        return [Capability(f"{self.name}_echo", "Echo the input.", f"{self.name}:read", echo)]

    async def start(self, disable: DisableFn) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True

    async def smoke(self) -> SmokeResult:
        return SmokeResult(self.name, True, "ok")
