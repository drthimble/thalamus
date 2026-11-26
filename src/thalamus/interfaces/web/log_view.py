"""What the page "Log" shows of the two logs: the problems of the last hours (failed calls from the call log
calls.jsonl, warnings and errors from the app log thalamus.log), bundled and newest first, and the amount of calls of
the last 7 days, per day, tool and source.

Pure functions over what read_all and read_app_log read; the routes call them in a thread. A call's user, token and
arguments are never copied into what they return. A failed call's `message` becomes the problem's text only with
messages=True (the page passes [server] log_queries); without it calls bundle by where and kind alone."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

DAYS = 7  # days the amount covers, today among them
LEVELS = ("WARNING", "ERROR", "CRITICAL")  # the app log's levels that count as a problem
# The start of a record of thalamus.log ("%(asctime)s %(levelname)s %(name)s: %(message)s", local time); a line that
# does not start so continues the record before it (a traceback).
_RECORD = re.compile(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3}) ([A-Z]+) (\S+): (.*)")


@dataclass(frozen=True)
class Problem:
    last: datetime  # local time of the latest occurrence
    first: datetime  # local time of the first occurrence in the period
    count: int
    where: str  # the source or, without one, the tool (calls.jsonl); else the logger's name without "thalamus."
    kind: str  # the failure's class (calls.jsonl) or "WARNING"/"ERROR"/"CRITICAL"
    text: str  # the call's message ("" without one or without messages) or the first line of the log record
    ms: int | None  # duration (calls only; of the latest when bundled)


@dataclass(frozen=True)
class Amount:
    days: list[tuple[date, int, int]]  # the last DAYS days (local), each (day, calls, errors), oldest first
    tools: list[tuple[str, int, int]]  # per tool (calls, errors) in those days, most calls first
    sources: list[tuple[str, int, int]]  # per source, as tools; calls without a source are left out here


@dataclass(frozen=True)
class _Event:
    at: datetime
    where: str
    kind: str
    text: str
    ms: int | None


def _call_time(entry: Mapping[str, Any]) -> datetime | None:
    """The call's UTC `ts` in local time; None if it is missing or unreadable."""
    try:
        return datetime.fromisoformat(entry["ts"]).astimezone()
    except (KeyError, TypeError, ValueError):
        return None


def _call_events(calls: Iterable[Mapping[str, Any]], messages: bool) -> Iterable[_Event]:
    """The failed calls; without `messages` a call's message is left out, so calls bundle by where and kind alone."""
    for entry in calls:
        at = _call_time(entry)
        if at is None or entry.get("outcome") != "error":
            continue
        ms = entry.get("ms")
        yield _Event(
            at=at,
            where=str(entry.get("source") or entry.get("tool") or ""),
            kind=str(entry.get("error") or ""),
            text=str(entry.get("message") or "") if messages else "",
            ms=ms if isinstance(ms, int) else None,
        )


def _log_events(lines: Iterable[str]) -> Iterable[_Event]:
    for line in lines:
        match = _RECORD.fullmatch(line)
        if match is None or match[2] not in LEVELS:
            continue
        try:
            at = datetime.strptime(match[1], "%Y-%m-%d %H:%M:%S,%f").astimezone()
        except ValueError:
            continue
        name = match[3].removeprefix("thalamus.")
        yield _Event(at=at, where=name, kind=match[2], text=match[4], ms=None)


def problems(
    calls: list[dict], log_lines: list[str], now: datetime, hours: int = 24, *, messages: bool
) -> list[Problem]:
    """The failed calls and the app log's warnings and errors of the last `hours` before `now`, bundled: the same
    where, kind and text make one Problem with its count, first and last time. Newest first. Without `messages`
    ([server] log_queries off) the calls' messages are left out before bundling; the app log's texts stay. The caller
    must say which (no default), so a new caller cannot show messages by mistake."""
    since = now.astimezone() - timedelta(hours=hours)
    bundles: dict[tuple[str, str, str], list[_Event]] = {}
    for event in (*_call_events(calls, messages), *_log_events(log_lines)):
        if event.at >= since:
            bundles.setdefault((event.where, event.kind, event.text), []).append(event)
    found = []
    for (where, kind, text), events in bundles.items():
        events.sort(key=lambda event: event.at)
        latest = events[-1]
        found.append(Problem(latest.at, events[0].at, len(events), where, kind, text, latest.ms))
    return sorted(found, key=lambda problem: problem.last, reverse=True)


def _ranked(calls: Counter[str], errors: Counter[str]) -> list[tuple[str, int, int]]:
    return [(name, n, errors[name]) for name, n in sorted(calls.items(), key=lambda item: (-item[1], item[0]))]


def amount(calls: list[dict], now: datetime) -> Amount:
    """The calls of the last DAYS days up to `now` (local days, today among them): per day, per tool and per source,
    each with its errors (outcome "error")."""
    today = now.astimezone().date()
    days = [today - timedelta(days=back) for back in range(DAYS - 1, -1, -1)]
    per_day: Counter[date] = Counter()
    day_errors: Counter[date] = Counter()
    per_tool: Counter[str] = Counter()
    tool_errors: Counter[str] = Counter()
    per_source: Counter[str] = Counter()
    source_errors: Counter[str] = Counter()
    for entry in calls:
        at = _call_time(entry)
        if at is None or not days[0] <= at.date() <= today:
            continue
        failed = entry.get("outcome") == "error"
        day, tool, source = at.date(), entry.get("tool"), entry.get("source")
        per_day[day] += 1
        day_errors[day] += failed
        if tool:
            per_tool[str(tool)] += 1
            tool_errors[str(tool)] += failed
        if source:
            per_source[str(source)] += 1
            source_errors[str(source)] += failed
    return Amount(
        days=[(day, per_day[day], day_errors[day]) for day in days],
        tools=_ranked(per_tool, tool_errors),
        sources=_ranked(per_source, source_errors),
    )


def read_app_log(path: Path) -> list[str]:
    """The lines of the app log at `path` (thalamus.log), oldest first: from `<name>.1`, the newest rotated one (no
    older one is read), then from the file. Empty lines are dropped; a missing file gives nothing, another OSError is
    raised."""
    lines: list[str] = []
    for file in (path.with_name(f"{path.name}.1"), path):
        try:
            text = file.read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            continue
        lines.extend(line for line in text.split("\n") if line)
    return lines
