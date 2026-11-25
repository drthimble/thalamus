"""The page "Log" (GET /log?user=&tool=&outcome=): the latest tool calls of the call log (calls.jsonl, the MCP server's
CallLog), newest first. Filters choose a user, a tool and an outcome among those of the entries read; the table shows
at most MAX_ROWS of the calls that match: time, user, token, tool, arguments (JSON, cut to ARGS_CHARS), outcome, number
of items and duration. "Refresh" fetches the rows alone (GET /log/rows, same filters) with htmx and puts them into the
table.

The log holds no results and no secrets: a client's token by its name, the arguments as the server shortened them.
They come from the clients and are shown as text (autoescaped). As on the other pages, the data comes from a function
without a request (log_view); the routes only render."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from thalamus.core.observability import read_recent
from thalamus.interfaces.web.render import render
from thalamus.interfaces.web.state import web_state

READ = 500  # entries read from the log; the filters offer their values
MAX_ROWS = 200  # rows shown of those that match
ARGS_CHARS = 120  # the arguments' JSON is cut to this many characters
FILTERS = ("user", "tool", "outcome")
OUTCOMES = ("ok", "pending", "error", "cancelled")  # the outcomes with a text; another one is shown as it is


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


def log_view(path: Path, chosen: Mapping[str, str]) -> LogView:
    """The latest READ entries of the call log at `path`, filtered by `chosen` (filter -> value, "" or missing = any):
    at most MAX_ROWS rows, newest first, and the values each filter offers, a chosen one among them."""
    entries = read_recent(path, READ)
    picked = {name: chosen.get(name, "") for name in FILTERS}
    options = {}
    for name in FILTERS:
        values = {_text(entry.get(name)) for entry in entries} | {picked[name]}
        options[name] = sorted(values - {""})
    matching = [entry for entry in entries if all(not v or _text(entry.get(n)) == v for n, v in picked.items())]
    rows = [_row(entry) for entry in matching[:MAX_ROWS]]
    return LogView(rows=rows, matched=len(matching), read=len(entries), chosen=picked, options=options)


# --- the routes ---


def _view(request: Request) -> LogView:
    return log_view(web_state(request).call_log, request.query_params)


async def page(request: Request) -> Response:
    return render(request, "log.html", nav="log", view=_view(request), outcomes=OUTCOMES)


async def rows(request: Request) -> Response:
    """The table's rows alone, for htmx's "Refresh"."""
    return render(request, "_log_rows.html", view=_view(request), outcomes=OUTCOMES)


routes = [Route("/log", page), Route("/log/rows", rows)]
