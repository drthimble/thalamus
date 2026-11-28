""""Check" (spec §3.7): a source's smoke test, a probe of a connection (connection_check) or of `[semantic]`, run in the app on its live state, as
Spine's check buttons; the panel under the page's head (_check.html) shows its result and the log lines of the check
itself.

A check sends only fixed probe texts, nothing of a user, so its task marks its context (privacy.begin_check): its
foreign texts (an upstream's error) reach the panel and the app's log in full, even with `[server] log_queries` off.
The panel takes a log record only if it was logged in the context of the running check (privacy.in_check): its task
and the tasks it starts while it runs, never another call running at the same time, nor a task it started that
lives on after it. One check at a time; the app keeps the last one (WebState.check)."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from thalamus.core.config import AppConfig, ConfigError
from thalamus.core.privacy import begin_check, end_check, in_check
from thalamus.core.semantic import TeiClient, semantic_client
from thalamus.core.source import SmokeResult, describe, elapsed_ms, smoke_lines
from thalamus.core.stand import Live
from thalamus.interfaces.web.connection_check import find_connection, run_connection
from thalamus.interfaces.web.language import local_target
from thalamus.interfaces.web.render import render
from thalamus.interfaces.web.state import WebState, web_state

MARGIN = 5.0  # seconds a check may take beyond the largest timeout of what it checks
PROBE = "thalamus check"  # the only text a [semantic] check sends
SEMANTIC = "[semantic]"
BACK = ("/sources",)  # the pages a check returns to: the tabs of Sources


@dataclass
class Check:
    title: str  # what is checked: a source's name or "[semantic]" (the panel says "Check: …")
    started: datetime  # UTC
    lines: list[str]  # the check's log lines as they come, then its result lines (smoke_lines)
    state: Literal["running", "ok", "warn", "fail"]
    task: asyncio.Task | None


class _Lines(logging.Handler):
    """The log records of the check, as thalamus.log has them without the date, their first line only."""

    def __init__(self, lines: list[str]):
        super().__init__()
        self.lines = lines
        self.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        if in_check():
            self.lines.append(self.format(record).split("\n", 1)[0])


async def _timed(name: str, limit: float, work: Awaitable[SmokeResult]) -> SmokeResult:
    """`work`'s result; a failure of `name` if it raises or runs longer than `limit` seconds."""
    started = time.perf_counter()
    try:
        async with asyncio.timeout(limit):
            return await work
    except TimeoutError:
        return SmokeResult(name, False, "timed out", elapsed_ms(started))
    except Exception as exc:  # smoke() should not raise, and a probe reports through this
        return SmokeResult(name, False, describe(exc), elapsed_ms(started))


async def run_source(live: Live, name: str) -> list[str]:
    """The smoke test of the active source `name`, as `thalamus smoke` prints it, within the largest timeout of its
    tools plus MARGIN."""
    source = live.current.sources.get(name)
    if source is None:
        return smoke_lines(SmokeResult(name, False, "not an active source"))
    limit = max((cap.timeout for cap in source.capabilities()), default=0.0) + MARGIN
    return smoke_lines(await _timed(name, limit, source.smoke()))


async def _embed(client: TeiClient, timeout: float) -> SmokeResult:
    started = time.perf_counter()
    vectors = await client.embed([PROBE], timeout)
    return SmokeResult("embeddings", True, f"{len(vectors[0])} dimensions", elapsed_ms(started))


async def _rerank(client: TeiClient, timeout: float) -> SmokeResult:
    started = time.perf_counter()
    scores = await client.rerank(PROBE, [PROBE], timeout)
    return SmokeResult("reranker", True, f"score {scores[0]:.2f}", elapsed_ms(started))


async def run_semantic(config: AppConfig) -> list[str]:
    """One embed and one rerank of PROBE against `config`'s `[semantic]`, side by side, each within its
    query_timeout plus MARGIN: a line for the embeddings, one for the reranker."""
    if config.semantic is None:
        return smoke_lines(SmokeResult(SEMANTIC, False, "not set up"))
    try:
        client = semantic_client(config.semantic, config.path.parent)
    except ConfigError as exc:
        return smoke_lines(SmokeResult(SEMANTIC, False, str(exc)))
    timeout = client.config.query_timeout
    try:
        results = await asyncio.gather(
            _timed("embeddings", timeout + MARGIN, _embed(client, timeout)),
            _timed("reranker", timeout + MARGIN, _rerank(client, timeout)),
        )
    finally:
        await client.close()
    return [line for result in results for line in smoke_lines(result)]


def _state(lines: list[str]) -> Literal["ok", "warn", "fail"]:
    """The worst status of the result lines (smoke_lines starts each with it)."""
    if any(line.startswith("FAIL") for line in lines):
        return "fail"
    return "warn" if any(line.startswith("WARN") for line in lines) else "ok"


async def _run(check: Check, work: Callable[[], Awaitable[list[str]]]) -> None:
    begin_check()  # this task's context and the tasks it starts, until end_check
    handler = _Lines(check.lines)
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        lines = await work()
    except Exception as exc:  # run_source and run_semantic report failures as lines; the panel must not hang
        lines = smoke_lines(SmokeResult(check.title, False, describe(exc)))
    finally:
        end_check()
        root.removeHandler(handler)
    check.lines.extend(lines)
    check.state = _state(lines)


def start(state: WebState, title: str, work: Callable[[], Awaitable[list[str]]]) -> Check | None:
    """Start `work` as the app's check of `title`; None while another one runs."""
    if state.check is not None and state.check.state == "running":
        return None
    check = Check(title, datetime.now(UTC), [], "running", None)
    check.task = asyncio.create_task(_run(check, work))
    state.check = check
    return check


async def _back(request: Request) -> str:
    """The tab the button was on (the form's `back`), else /sources."""
    target = local_target(str((await request.form()).get("back", "")))
    return target if target.startswith(BACK) else "/sources"


async def check_source(request: Request) -> Response:
    state = web_state(request)
    name = request.path_params["name"]
    if name not in state.live.current.sources:
        raise HTTPException(404)
    back = await _back(request)
    start(state, name, lambda: run_source(state.live, name))
    return RedirectResponse(back, status_code=303)


async def check_semantic(request: Request) -> Response:
    state = web_state(request)
    config = state.live.current.config
    if config.semantic is None:
        raise HTTPException(404)
    back = await _back(request)
    start(state, SEMANTIC, lambda: run_semantic(config))
    return RedirectResponse(back, status_code=303)


async def check_connection(request: Request) -> Response:
    state = web_state(request)
    kind, name = request.path_params["kind"], request.path_params["name"]
    stand = state.live.current
    if find_connection(stand, kind, name) is None:
        raise HTTPException(404)
    back = await _back(request)
    start(state, f"[{kind}.{name}]", lambda: run_connection(stand, kind, name))
    return RedirectResponse(back, status_code=303)


async def panel(request: Request) -> Response:
    # The panel alone, for its poll (htmx) while the check runs.
    return render(request, "_check.html", check=web_state(request).check)


routes = [
    Route("/check", panel),
    Route("/check/source/{name}", check_source, methods=["POST"]),
    Route("/check/semantic", check_semantic, methods=["POST"]),
    Route("/check/connection/{kind}/{name}", check_connection, methods=["POST"]),
]
