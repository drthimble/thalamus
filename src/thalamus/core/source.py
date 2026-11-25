"""The contract every source implements."""

from __future__ import annotations

import asyncio
import contextlib
import time
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from thalamus.core.capability import Capability
from thalamus.core.envelope import Trust


class SourceError(Exception):
    """A source failed in an expected way (upstream down, upstream error). Shown to the client."""


def elapsed_ms(started: float) -> int:
    """Milliseconds since `started`, a `time.perf_counter()` value (smoke latency, call log)."""
    return int((time.perf_counter() - started) * 1000)


def describe(exc: BaseException) -> str:
    """An exception for `thalamus smoke` and CLI output: `Type: message`, the bare type without a message."""
    return f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__


async def cancel(task: asyncio.Task | None) -> None:
    """Cancel a background task and wait for its end; nothing for None. The caller drops its reference."""
    if task is not None:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


def one_line(text: object, limit: int = 300) -> str:
    """Upstream text for the log, never for a client (it may hold internals): one line, at most `limit` chars."""
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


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
    - `stop()` returns only when the instance no longer touches its data: a new instance of the same name may
      start on the same folder right after (spec §5.7).
    """

    name: str
    trust: Trust
    purpose: str

    def capabilities(self) -> list[Capability]: ...

    async def start(self) -> None:
        """Called once at server start; may spawn background tasks."""

    async def stop(self) -> None: ...

    async def smoke(self) -> SmokeResult: ...
