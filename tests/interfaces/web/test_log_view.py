"""log_view: the call log and the app log read into problems (bundled, newest first) and amounts (days, tools,
sources) for the page "Log"."""

from datetime import date, datetime, timedelta, timezone

import pytest

from thalamus.core.observability import read_all
from thalamus.interfaces.web.log_view import amount, problems, read_app_log

NOW = datetime(2026, 11, 26, 9, 0).astimezone()  # local time, as the page passes it


def _local(hour, minute=0, second=0, day=26):
    return datetime(2026, 11, day, hour, minute, second).astimezone()


def _ts(moment):
    """A call's `ts` as CallLog writes it: UTC, ISO."""
    return moment.astimezone(timezone.utc).isoformat(timespec="milliseconds")


DRIFT = "WARNING thalamus.core.drift: test_install: drift check failed: RuntimeError"


def test_problems_bundle_repeats_and_skip_tracebacks():
    lines = [
        f"2026-11-26 07:00:19,419 {DRIFT}",
        "2026-11-26 07:00:30,000 INFO thalamus.app.launcher: started",
        f"2026-11-26 07:01:19,419 {DRIFT}",
        f"2026-11-26 08:01:19,419 {DRIFT}",
        "Traceback (most recent call last):",
    ]
    found = problems([], lines, NOW, messages=False)
    assert len(found) == 1
    problem = found[0]
    assert problem.count == 3
    assert problem.first == _local(7, 0, 19) + timedelta(milliseconds=419)
    assert problem.last == _local(8, 1, 19) + timedelta(milliseconds=419)
    assert (problem.where, problem.kind) == ("core.drift", "WARNING")
    assert problem.text == "test_install: drift check failed: RuntimeError"
    assert problem.ms is None
    assert "Traceback" not in repr(found)


def test_problems_merge_calls_and_log():
    calls = [
        {"ts": _ts(_local(8, 30)), "tool": "hindsight_recall", "source": "hindsight", "outcome": "error",
         "error": "SourceError", "message": "upstream answered 502", "ms": 1200},
        {"ts": _ts(_local(8, 40)), "tool": "facts_wiki_search", "source": "facts_wiki", "outcome": "ok", "ms": 7},
    ]
    lines = [f"2026-11-26 07:00:19,419 {DRIFT}"]
    found = problems(calls, lines, NOW, messages=True)
    assert [p.where for p in found] == ["hindsight", "core.drift"]
    call = found[0]
    assert (call.kind, call.text, call.ms, call.count) == ("SourceError", "upstream answered 502", 1200, 1)
    assert call.last == _local(8, 30)


def test_problems_bundle_calls_without_a_message_and_keep_the_last_ms():
    calls = [
        {"ts": _ts(_local(8, 0)), "tool": "memory_search_all", "source": None, "outcome": "error",
         "error": "TimeoutError", "ms": 100, "user": "me", "token": "laptop", "args": {"query": "secret"}},
        {"ts": _ts(_local(8, 30)), "tool": "memory_search_all", "source": None, "outcome": "error",
         "error": "TimeoutError", "ms": 300},
    ]
    [problem] = problems(calls, [], NOW, messages=True)
    assert (problem.where, problem.kind, problem.text) == ("memory_search_all", "TimeoutError", "")
    assert (problem.count, problem.ms) == (2, 300)
    assert (problem.first, problem.last) == (_local(8, 0), _local(8, 30))
    assert not {"me", "laptop", "secret"} & {str(value) for value in vars(problem).values()}


def test_problems_only_last_24_hours():
    calls = [
        {"ts": _ts(NOW - timedelta(hours=25)), "tool": "hindsight_recall", "source": "hindsight",
         "outcome": "error", "error": "SourceError"},
        {"ts": _ts(NOW - timedelta(hours=23)), "tool": "stories_ask", "source": "stories",
         "outcome": "error", "error": "SourceError"},
    ]
    lines = [
        "2026-11-25 07:59:00,000 ERROR thalamus.core.drift: too old",
        "2026-11-25 09:30:00,000 ERROR thalamus.core.drift: recent",
    ]
    found = problems(calls, lines, NOW, messages=True)
    assert [(p.where, p.text) for p in found] == [("stories", ""), ("core.drift", "recent")]


def test_amount_counts_days_tools_sources():
    def call(day, tool, source, outcome="ok"):
        return {"ts": _ts(_local(10, day=day)), "tool": tool, "source": source, "outcome": outcome}

    calls = [
        call(18, "hindsight_recall", "hindsight"),  # 8 days back: outside the week
        call(20, "hindsight_recall", "hindsight"),
        call(24, "hindsight_recall", "hindsight", "error"),
        call(24, "facts_wiki_search", "facts_wiki"),
        call(24, "memory_search_all", None),
        call(25, "hindsight_recall", "hindsight"),
    ]
    view = amount(calls, NOW.replace(hour=23))
    assert [day for day, _, _ in view.days] == [date(2026, 11, d) for d in range(20, 27)]
    assert {day.day: (n, errors) for day, n, errors in view.days} == {
        20: (1, 0), 21: (0, 0), 22: (0, 0), 23: (0, 0), 24: (3, 1), 25: (1, 0), 26: (0, 0)
    }
    assert view.tools == [("hindsight_recall", 3, 1), ("facts_wiki_search", 1, 0), ("memory_search_all", 1, 0)]
    assert view.sources == [("hindsight", 3, 1), ("facts_wiki", 1, 0)]


def test_missing_files_give_empty_view(tmp_path):
    assert read_all(tmp_path / "calls.jsonl") == []
    assert read_app_log(tmp_path / "thalamus.log") == []
    assert problems([], [], NOW, messages=False) == []


def test_read_app_log_oldest_first_across_rotation(tmp_path):
    path = tmp_path / "thalamus.log"
    path.with_name("thalamus.log.1").write_text("one\ntwo\n", encoding="utf-8")
    path.write_text("three\n", encoding="utf-8")
    assert read_app_log(path) == ["one", "two", "three"]


def test_problems_without_messages_bundle_calls_by_where_and_kind():
    calls = [
        {"ts": _ts(_local(8, 0)), "tool": "hindsight_recall", "source": "hindsight", "outcome": "error",
         "error": "SourceError", "message": "upstream answered 502"},
        {"ts": _ts(_local(8, 30)), "tool": "hindsight_recall", "source": "hindsight", "outcome": "error",
         "error": "SourceError", "message": "upstream answered 503"},
    ]
    lines = [f"2026-11-26 07:00:19,419 {DRIFT}"]
    call, log_line = problems(calls, lines, NOW, messages=False)
    assert (call.where, call.count, call.text) == ("hindsight", 2, "")
    assert log_line.text == "test_install: drift check failed: RuntimeError"


def test_problems_needs_the_switch_said():
    with pytest.raises(TypeError):
        problems([], [], NOW)  # type: ignore[call-arg]
