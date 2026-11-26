"""The page "Log" (GET /log): how Thalamus is doing, in three tiles (the sources by state and the last switch, the
problems of the last 24 hours, the calls today and yesterday), the live state's warnings, the problems of the last 24
hours bundled (log_view.problems) and the amount of calls of the last 7 days (log_view.amount). The page reads the
call log (calls.jsonl, with .1) and the app log (logs/thalamus.log, with .1) on every request, in a thread.

Only with [server] log_queries the card "Calls" lists the latest tool calls (GET /log?user=&tool=&outcome=), newest
first: filters choose a user, a tool and an outcome among those of the entries read; the table shows at most MAX_ROWS
of the calls that match: time, user, token, tool, arguments (JSON, cut to ARGS_CHARS), outcome, number of items and
duration. "Refresh" fetches the rows alone (GET /log/rows, same filters) with htmx; without the switch that route is
404. Without the switch the page shows no user, token, arguments or call message of any line, old ones included.

The log holds no results and no secrets: a client's token by its name, the arguments as the server shortened them.
They come from the clients and are shown as text (autoescaped). As on the other pages, the data comes from functions
without a request (read_calls, log_view, read_logs, tiles); the routes only render."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from thalamus.app.instance import LOG_NAME
from thalamus.core.observability import read_all
from thalamus.core.source import SourceStatus, source_status
from thalamus.core.stand import rights_warnings
from thalamus.interfaces.web.log_view import Amount, Problem, amount, problems, read_app_log
from thalamus.interfaces.web.render import render
from thalamus.interfaces.web.state import web_state

READ = 500  # entries read from the log; the filters offer their values
MAX_ROWS = 200  # rows shown of those that match
ARGS_CHARS = 120  # the arguments' JSON is cut to this many characters
FILTERS = ("user", "tool", "outcome")
OUTCOMES = ("ok", "pending", "error", "cancelled")  # the outcomes with a text; another one is shown as it is
STATES = ("ready", "warming", "error", "unreachable")  # a source's states (SourceStatus.state), in the tile's order
WARNING = "WARNING"  # the one kind of problem that is a warning; any other (a failure's class, ERROR) is an error


@dataclass(frozen=True)
class CallRow:
    """A call as the table shows it; "" where the entry has no value."""

    time: str  # local time, to the second
    user: str
    token: str
    tool: str
    args: str  # JSON, cut to ARGS_CHARS
    outcome: str
    error: str  # the failure's class name of an outcome "error"
    items: str
    ms: str


@dataclass(frozen=True)
class LogView:
    rows: list[CallRow]
    matched: int  # calls that match the filters, of those read
    read: int  # entries read
    chosen: dict[str, str]  # filter -> chosen value ("" = any)
    options: dict[str, list[str]]  # filter -> the values to choose from
    unreadable: bool = False  # the log exists but cannot be read (permissions, a directory): no entries


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def _time(stamp: Any) -> str:
    """The entry's UTC time in local time, to the second; an unreadable one as it is."""
    try:
        return datetime.fromisoformat(stamp).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return _text(stamp)


def _args(args: Any) -> str:
    if args is None:
        return ""
    shown = json.dumps(args, ensure_ascii=False, default=str)
    return shown if len(shown) <= ARGS_CHARS else shown[: ARGS_CHARS - 1] + "…"


def _row(entry: Mapping[str, Any]) -> CallRow:
    return CallRow(
        time=_time(entry.get("ts")),
        user=_text(entry.get("user")),
        token=_text(entry.get("token")),
        tool=_text(entry.get("tool")),
        args=_args(entry.get("args")),
        outcome=_text(entry.get("outcome")),
        error=_text(entry.get("error")),
        items=_text(entry.get("items")),
        ms=_text(entry.get("ms")),
    )


def read_calls(path: Path) -> tuple[list[dict[str, Any]], bool]:
    """The entries of the call log at `path`, oldest first (read_all), and whether it is there but cannot be read
    (then there are none; a missing log is no error). Reads the file: the routes call it in a thread, off the loop
    that serves /mcp."""
    try:
        return read_all(path), False
    except OSError:
        return [], True


def log_view(calls: list[dict[str, Any]], chosen: Mapping[str, str], unreadable: bool = False) -> LogView:
    """The latest READ of `calls` (the call log's entries, oldest first), filtered by `chosen` (filter -> value, "" or
    missing = any): at most MAX_ROWS rows, newest first, and the values each filter offers, a chosen one among them.
    `unreadable`: the call log is there but cannot be read."""
    entries = calls[-READ:][::-1]  # newest first
    picked = {name: chosen.get(name, "") for name in FILTERS}
    options = {}
    for name in FILTERS:
        values = {_text(entry.get(name)) for entry in entries} | {picked[name]}
        options[name] = sorted(values - {""})
    matching = [entry for entry in entries if all(not v or _text(entry.get(n)) == v for n, v in picked.items())]
    rows = [_row(entry) for entry in matching[:MAX_ROWS]]
    read = len(entries)
    return LogView(rows=rows, matched=len(matching), read=read, chosen=picked, options=options, unreadable=unreadable)


@dataclass(frozen=True)
class Logs:
    """What the page shows of both logs, whatever the switch."""

    problems: list[Problem]
    amount: Amount
    calls: list[dict[str, Any]]  # the call log's entries, oldest first
    calls_unreadable: bool  # calls.jsonl is there and cannot be read: no calls
    app_unreadable: bool  # thalamus.log likewise: no records


@dataclass(frozen=True)
class Tiles:
    sources: dict[str, int]  # state (STATES) -> how many sources of the live state are in it
    switched_at: datetime  # local time of the last switch: the start or the last reload that worked
    errors: int  # occurrences among the problems: failed calls, ERROR and CRITICAL records
    warnings: int  # occurrences of WARNING records
    today: int  # calls today (local day)
    yesterday: int


def read_logs(call_log: Path, app_log: Path, now: datetime, messages: bool) -> Logs:
    """The problems of the last 24 hours before `now` and the amount of calls of the last days, from the call log at
    `call_log` and the app log at `app_log`. `messages` ([server] log_queries) lets a failed call's message into the
    problems. A log that cannot be read counts as empty and is marked. Reads the files: the route calls it in a
    thread, off the loop that serves /mcp."""
    calls, calls_unreadable = read_calls(call_log)
    try:
        lines, app_unreadable = read_app_log(app_log), False
    except OSError:
        lines, app_unreadable = [], True
    found = problems(calls, lines, now, messages=messages)
    return Logs(found, amount(calls, now), calls, calls_unreadable, app_unreadable)


def tiles(statuses: list[SourceStatus], switched_at: datetime, logs: Logs) -> Tiles:
    """The three tiles: the sources by state (`statuses`, one per source of the live state), the last switch in local
    time, the problems' errors and warnings, and the calls of today and yesterday (the last two days of the amount)."""
    warnings = sum(problem.count for problem in logs.problems if problem.kind == WARNING)
    errors = sum(problem.count for problem in logs.problems) - warnings
    yesterday, today = (calls for _, calls, _ in logs.amount.days[-2:])
    return Tiles(
        sources={state: sum(status.state == state for status in statuses) for state in STATES},
        switched_at=switched_at.astimezone(),
        errors=errors,
        warnings=warnings,
        today=today,
        yesterday=yesterday,
    )


# --- the routes ---




async def page(request: Request) -> Response:
    state = web_state(request)
    live = state.live
    stand = live.current  # one state for the whole page
    queries = stand.config.server.log_queries
    now = datetime.now().astimezone()
    logs = await asyncio.to_thread(read_logs, state.call_log, state.instance.logs_dir / LOG_NAME, now, queries)
    statuses = await asyncio.gather(*(source_status(source) for source in stand.sources.values()))
    return render(
        request,
        "log.html",
        nav="log",
        queries=queries,
        tiles=tiles(statuses, live.switched_at, logs),
        warnings=[*stand.warnings, *rights_warnings(live.access, stand.info)],  # as on /sources
        problems=logs.problems,
        amount=logs.amount,
        calls_unreadable=logs.calls_unreadable,
        app_unreadable=logs.app_unreadable,
        view=log_view(logs.calls, dict(request.query_params), logs.calls_unreadable) if queries else None,
        outcomes=OUTCOMES,
    )


async def rows(request: Request) -> Response:
    """The table's rows alone, for htmx's "Refresh"; only with [server] log_queries."""
    if not web_state(request).live.current.config.server.log_queries:
        raise HTTPException(404)
    calls, unreadable = await asyncio.to_thread(read_calls, web_state(request).call_log)  # off the loop of /mcp
    view = log_view(calls, dict(request.query_params), unreadable)
    return render(request, "_log_rows.html", view=view, outcomes=OUTCOMES)


routes = [Route("/log", page), Route("/log/rows", rows)]
