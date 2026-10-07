"""The contract every source implements."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.envelope import Trust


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
    - Expected failures raise `SourceError`; its message reaches the client verbatim, so it must
      not contain secrets. Any other exception is masked.
    - `smoke()` never raises and works without `start()` (the CLI calls it on unstarted sources);
      failures are reported as `SmokeResult(ok=False, ...)`.
    """

    name: str
    trust: Trust
    purpose: str

    def capabilities(self) -> list[Capability]: ...

    async def start(self) -> None:
        """Called once at server start; may spawn background tasks."""

    async def stop(self) -> None: ...

    async def smoke(self) -> SmokeResult: ...
