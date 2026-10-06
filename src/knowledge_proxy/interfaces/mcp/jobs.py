"""Jobs of slow tool calls: short codes, per-client limits, expiry. In memory, one event loop, no locks.

Job ≈ MCP task (status, result): a later tasks adapter can sit on this store.
"""

from __future__ import annotations

import asyncio
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass

ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # without 0 o 1 l i
CODE_LENGTH = 6


@dataclass(eq=False)
class Job:
    code: str
    client: str
    tool: str
    summary: str  # start of the first argument, shown in the job list
    task: asyncio.Task
    started: float  # JobStore clock
    finished: float | None = None

    @property
    def status(self) -> str:
        if not self.task.done():
            return "running"
        return "failed" if self.task.cancelled() or self.task.exception() is not None else "done"


class JobStore:
    def __init__(
        self,
        ttl: float,
        max_running: int,
        max_jobs: int,
        clock: Callable[[], float] = time.monotonic,
        on_done: Callable[[Job], None] | None = None,
    ):
        self.ttl = ttl
        self.max_running = max_running
        self.max_jobs = max_jobs
        self.clock = clock
        self._on_done = on_done
        self._jobs: dict[str, dict[str, Job]] = {}  # client -> code -> job, oldest first

    def _own(self, client: str) -> dict[str, Job]:
        """The client's jobs, without finished ones older than the ttl."""
        jobs = self._jobs.setdefault(client, {})
        now = self.clock()
        for code in [c for c, j in jobs.items() if j.finished is not None and now - j.finished >= self.ttl]:
            del jobs[code]
        return jobs

    def running(self, client: str) -> int:
        return sum(1 for job in self._own(client).values() if not job.task.done())

    def add(self, client: str, tool: str, summary: str, task: asyncio.Task, started: float) -> Job:
        jobs = self._own(client)
        code = _new_code(jobs)
        job = jobs[code] = Job(code, client, tool, summary, task, started)
        task.add_done_callback(lambda _: self._finish(job))
        finished = [c for c, j in jobs.items() if j.finished is not None]
        for old in finished[: max(0, len(jobs) - self.max_jobs)]:
            del jobs[old]
        return job

    def get(self, client: str, code: str) -> Job | None:
        return self._own(client).get(code.strip().lower())

    def jobs(self, client: str) -> list[Job]:
        """Newest first."""
        return list(reversed(self._own(client).values()))

    def _finish(self, job: Job) -> None:
        job.finished = self.clock()
        if self._on_done is not None:
            self._on_done(job)

    async def close(self) -> None:
        """Cancel every running job (server shutdown)."""
        tasks = [j.task for jobs in self._jobs.values() for j in jobs.values() if not j.task.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def _new_code(taken: dict[str, Job]) -> str:
    while True:
        code = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))
        if code not in taken:
            return code
