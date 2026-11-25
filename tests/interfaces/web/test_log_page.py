"""The page "Log": the latest calls of the call log, newest first, with filters for user, tool and outcome, and the
rows alone for htmx's "Refresh" (GET /log/rows)."""

import json
import threading

from markupsafe import escape

from thalamus.core.observability import read_recent
from thalamus.interfaces.web import log

ENTRIES = [
    {"ts": "2026-11-25T08:00:00.000+00:00", "user": "me", "token": "laptop", "tool": "facts_wiki_search",
     "args": {"query": "q_ports"}, "outcome": "ok", "items": 3, "warnings": [], "stale": None, "ms": 41},
    {"ts": "2026-11-25T08:01:00.000+00:00", "user": "hermes", "token": "bot", "tool": "hindsight_recall",
     "args": {"query": "q_first"}, "outcome": "error", "error": "SourceError", "ms": 1200},
    {"ts": "2026-11-25T08:02:00.000+00:00", "user": "hermes", "token": "bot", "tool": "facts_wiki_search",
     "args": {"query": "q_second"}, "outcome": "ok", "items": 0, "ms": 7},
]


def write_log(state, entries=ENTRIES):
    state.call_log.parent.mkdir(parents=True, exist_ok=True)
    with state.call_log.open("w", encoding="utf-8") as handle:
        for entry in entries:
            handle.write(json.dumps(entry) + "\n")


async def _open(web, login, entries=ENTRIES):
    state, client = web
    await login(client, state)
    write_log(state, entries)
    return state, client


async def test_log_page_lists_calls_newest_first(web, login):
    _, client = await _open(web, login)
    page = await client.get("/log")
    assert page.status_code == 200
    text = page.text
    assert text.index("q_second") < text.index("q_first") < text.index("q_ports")
    assert "laptop" in text and "41 ms" in text and "SourceError" in text
    assert 'hx-get="/log/rows"' in text and 'hx-include="#log-filter"' in text and 'hx-target="#log-rows"' in text
    assert '<tbody id="log-rows"' in text
    for value in ("me", "hermes", "facts_wiki_search", "hindsight_recall", "ok", "error"):
        assert f'<option value="{value}"' in text


async def test_log_page_filters(web, login):
    _, client = await _open(web, login)
    page = await client.get("/log?user=hermes&tool=&outcome=")
    assert page.status_code == 200
    assert "q_second" in page.text and "q_first" in page.text and "q_ports" not in page.text
    assert '<option value="hermes" selected>' in page.text
    page = await client.get("/log?user=hermes&outcome=ok")
    assert "q_second" in page.text and "q_first" not in page.text and "q_ports" not in page.text
    page = await client.get("/log?tool=hindsight_recall")
    assert "q_first" in page.text and "q_second" not in page.text


async def test_rows_partial(web, login):
    _, client = await _open(web, login)
    rows = await client.get("/log/rows?user=me", headers={"HX-Request": "true"})
    assert rows.status_code == 200
    assert rows.text.lstrip().startswith("<tr") and "<html" not in rows.text
    assert "q_ports" in rows.text and "q_second" not in rows.text


async def test_log_page_escapes_arguments(web, login):
    _, client = await _open(web, login, [{**ENTRIES[0], "args": {"q": "<script>x</script>"}}])
    page = await client.get("/log")
    assert "&lt;script&gt;" in page.text and "<script>x" not in page.text


async def test_long_arguments_are_shortened(web, login):
    _, client = await _open(web, login, [{**ENTRIES[0], "args": {"q": "x" * 300}}])
    page = await client.get("/log")
    shown = escape(json.dumps({"q": "x" * 300})[:119] + "…")
    assert shown in page.text and "x" * 120 not in page.text


async def test_at_most_200_rows(web, login):
    entries = [{**ENTRIES[0], "args": {"n": i}} for i in range(250)]
    _, client = await _open(web, login, entries)
    rows = await client.get("/log/rows")
    assert rows.text.count("<tr data-call") == 200
    assert escape('{"n": 249}') in rows.text and escape('{"n": 49}') not in rows.text
    assert "250" in rows.text  # how many matched


async def test_empty_log(web, login):
    state, client = web
    await login(client, state)
    page = await client.get("/log")
    assert page.status_code == 200 and "No calls yet." in page.text
    write_log(state, ENTRIES)
    page = await client.get("/log?user=nobody")
    assert "No call matches the filter." in page.text


async def test_rows_without_cookie_refresh_the_page(web):
    _, client = web
    rows = await client.get("/log/rows", headers={"HX-Request": "true"})
    assert rows.status_code == 401 and rows.headers["HX-Refresh"] == "true"


async def test_unreadable_log_shows_a_note(web, login):
    state, client = web
    await login(client, state)
    state.call_log.mkdir(parents=True)  # reading it fails with an OSError on every platform
    page = await client.get("/log")
    assert page.status_code == 200 and "The call log cannot be read" in page.text and "No calls yet." not in page.text
    rows = await client.get("/log/rows")
    assert rows.status_code == 200 and "The call log cannot be read" in rows.text
    german = await client.get("/log", headers={"Accept-Language": "de"})
    assert "Das Log der Aufrufe ist nicht lesbar" in german.text


async def test_log_read_off_the_event_loop(web, login, monkeypatch):
    state, client = await _open(web, login)
    threads = []

    def read(path, limit):
        threads.append(threading.current_thread())
        return read_recent(path, limit)

    monkeypatch.setattr(log, "read_recent", read)
    assert "q_first" in (await client.get("/log")).text and "q_first" in (await client.get("/log/rows")).text
    assert len(threads) == 2 and threading.main_thread() not in threads  # /mcp is served on the loop meanwhile
