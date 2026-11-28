"""The contract every source implements."""

from __future__ import annotations

import asyncio
import contextlib
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol, runtime_checkable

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


def smoke_status(result: SmokeResult) -> Literal["OK", "WARN", "FAIL"]:
    """A smoke result in one word: FAIL, WARN (ok with warnings) or OK."""
    return "FAIL" if not result.ok else "WARN" if result.warnings else "OK"


def smoke_lines(result: SmokeResult) -> list[str]:
    """A smoke result as `thalamus smoke` prints it and the app's check shows it: a line that starts with its
    smoke_status, then one line per warning."""
    line = f"{smoke_status(result):<4} {result.source:<16} {result.latency_ms:>6} ms  {result.detail}"
    return [line, *(f"     ! {warning}" for warning in result.warnings)]


@dataclass(frozen=True)
class SourceStatus:
    """How a running source is doing, for the app's sources page. `detail` is shown there: no secrets. `since` (UTC)
    is set for unreachable: the first failed upstream check in a row; `local_network`: that check could not connect
    to a local address on macOS, where the Local Network permission is the likely cause (core/lan.py). `embedding`: a
    wiki's background embedding is not through yet (its search by meaning sees only the sections embedded so far)."""

    state: Literal["ready", "warming", "error", "unreachable"]
    detail: str | None = None
    since: datetime | None = None
    local_network: bool = False
    # (done, total) while a wiki embeds its sections for the search by meaning ([semantic]); total 0 = not counted yet
    embedding: tuple[int, int] | None = None


async def source_status(source: Source) -> SourceStatus:
    """`source.status()` if the source has one, else ready. Never raises: a failing status() is an error named by
    its type only (its message may hold a value)."""
    status = getattr(source, "status", None)
    if status is None:
        return SourceStatus("ready")
    try:
        return await status()
    except Exception as exc:
        return SourceStatus("error", type(exc).__name__)


@runtime_checkable
class Source(Protocol):
    """Contract for a memory source. Rules the interface and the CLI rely on:

    - `name` is the config instance name; tools are `<name>_<verb>`; a tool's `scope` is `<name>:read` or
      `<name>:write`, the right it needs.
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
    - Optional, outside the protocol: `async status() -> SourceStatus` for the app (see `source_status`).
    """

    name: str
    trust: Trust
    purpose: str

    def capabilities(self) -> list[Capability]: ...

    async def start(self) -> None:
        """Called once at server start; may spawn background tasks."""

    async def stop(self) -> None: ...

    async def smoke(self) -> SmokeResult: ...
