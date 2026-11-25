"""Running work on one source instance (spec §5.7): before an instance is replaced or removed, its guard closes,
new calls on it are refused at once, and the running ones end (or are cancelled after their tools' time limit)
before the instance stops. So two instances of one name never touch its data at the same time, and no call has to
wait for a switch."""

from __future__ import annotations

import asyncio
import contextlib
import functools
from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

from thalamus.core.capability import Capability, Handler
from thalamus.core.source import Source, SourceError

RECANCEL = 1.0  # seconds between cancellations of the tasks still running after the deadline


class Guard:
    """Counts the tasks working on one instance. A task counts from entering `use()` until it leaves it, so a job
    task or a search task that a caller stopped waiting for still counts until it really ends."""

    def __init__(self, name: str):
        self.name = name
        self._depth: dict[asyncio.Task, int] = {}  # task -> nested use() blocks it is in
        self._idle = asyncio.Event()
        self._idle.set()
        self._closed = False

    @contextlib.asynccontextmanager
    async def use(self) -> AsyncIterator[None]:
        # No await before the task is counted: close() sees either the refusal or the counted task, never neither.
        if self._closed:
            raise SourceError(f"{self.name} is being reconfigured; try again in a moment")
        task = asyncio.current_task()
        assert task is not None
        self._depth[task] = self._depth.get(task, 0) + 1
        self._idle.clear()
        try:
            yield
        finally:
            self._depth[task] -= 1
            if not self._depth[task]:
                del self._depth[task]
                if not self._depth:
                    self._idle.set()

    async def close(self, deadline: float) -> None:
        """Refuse new work from now on and wait until the running work has ended. After `deadline` seconds the
        running tasks are cancelled; it still waits for their end (a cancelled task may need time to clean up), and
        cancels those still running again every RECANCEL seconds: a handler may swallow one cancellation."""
        self._closed = True
        wait = deadline
        while True:
            try:
                async with asyncio.timeout(wait):
                    await self._idle.wait()
                return
            except TimeoutError:
                for task in list(self._depth):
                    task.cancel()
                wait = RECANCEL


class _Guarded:
    """The guarded wrapper of one instance: tools and `search_hits` count on the guard; everything else is the
    instance's own."""

    def __init__(self, source: Source, guard: Guard):
        self._source = source
        self._guard = guard
        # The protocols' members are real attributes: isinstance() on a runtime protocol does not see __getattr__.
        self.name, self.trust, self.purpose = source.name, source.trust, source.purpose
        self.start, self.stop, self.smoke = source.start, source.stop, source.smoke
        if hasattr(source, "search_hits"):  # only then a Searchable, like the instance
            self.search_hits = self._wrap(source.search_hits)

    def __getattr__(self, attr: str) -> Any:
        source = vars(self).get("_source")
        if source is None:  # not yet initialized (copy, pickle): no recursion
            raise AttributeError(attr)
        return getattr(source, attr)

    def __repr__(self) -> str:
        return f"guarded({self._source!r})"

    def _wrap(self, handler: Handler) -> Handler:
        guard = self._guard

        @functools.wraps(handler)  # keeps the signature: it is the tool's input schema
        async def counted(*args: Any, **kwargs: Any) -> Any:
            async with guard.use():
                return await handler(*args, **kwargs)

        return counted

    def capabilities(self) -> list[Capability]:
        return [replace(cap, handler=self._wrap(cap.handler)) for cap in self._source.capabilities()]


def guarded(source: Source, guard: Guard) -> Source:
    """`source` as the server and memory_search_all see it: every tool handler and `search_hits` runs inside
    `guard.use()`. The handler itself is counted, so the count follows the call into whatever task runs it."""
    return _Guarded(source, guard)  # type: ignore[return-value]
