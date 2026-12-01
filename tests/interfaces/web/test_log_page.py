"""The page "Log": problems and amount (the tiles are on the Overview); with [server] log_queries also the
latest calls of the call log, newest first, with filters for user, tool and outcome, and the rows alone for htmx's
"Refresh" (GET /log/rows)."""

import json
import threading
from datetime import UTC, datetime, timedelta

from markupsafe import escape

from thalamus.app.instance import LOG_NAME
from thalamus.core.observability import read_all
from thalamus.interfaces.web import log

TOML = """\
[server]
port = 8700

[wikis.w]
web_url = "https://g.x/a/w"
forge = "forgejo"

[sources.facts_wiki]
wiki = "w"
purpose = "Facts."
"""
TOML_ON = TOML.replace("port = 8700\n", "port = 8700\nlog_queries = true\n")
NOW = datetime.now(UTC)


def _ago(minutes: int) -> str:
    return (NOW - timedelta(minutes=minutes)).isoformat()


ENTRIES = [
    {"ts": _ago(3), "user": "me", "token": "laptop", "tool": "facts_wiki_search", "source": "facts_wiki",
     "args": {"query": "q_ports"}, "outcome": "ok", "items": 3, "warnings": [], "stale": None, "ms": 41},
    {"ts": _ago(2), "user": "hermes", "token": "bot", "tool": "hindsight_recall", "source": "hindsight",
     "args": {"query": "q_first"}, "outcome": "error", "error": "SourceError", "ms": 1200},
    {"ts": _ago(1), "user": "hermes", "token": "bot", "tool": "facts_wiki_search", "source": "facts_wiki",
     "args": {"query": "q_second"}, "outcome": "ok", "items": 0, "ms": 7},
]


def write_log(state, entries=ENTRIES):
    state.call_log.parent.mkdir(parents=True, exist_ok=True)
    with state.call_log.open("w", encoding="utf-8") as handle:
        for entry in entries:
            handle.write(json.dumps(entry) + "\n")


async def _open(make_web, login, entries=ENTRIES, toml=TOML_ON, **kwargs):
    state, client = await make_web(toml=toml, **kwargs)
    await login(client, state)
    write_log(state, entries)
    return state, client


async def test_old_entries_show_no_user_data(make_web, login):
    _, client = await _open(make_web, login, toml=TOML)
    page = await client.get("/log")
    assert page.status_code == 200
    for value in ("q_ports", "q_first", "q_second", "laptop", "hermes"):
        assert value not in page.text
    assert 'data-tool="facts_wiki_search"' in page.text  # in the amount
    assert 'hx-get="/log/rows"' not in page.text and "Queries are logged" not in page.text
    assert (await client.get("/log/rows")).status_code == 404


async def test_amount_cards_show_bars_and_errors(make_web, login):
    """The amount: three cards (per day, tool, source); a row's bar is its share of the card's most calls, its failed
    part red, and its errors a red chip; a day without calls is dimmed."""
    _, client = await _open(make_web, login, toml=TOML)
    page = (await client.get("/log")).text
    for card in ("amount-day", "amount-tool", "amount-source"):
        assert f'data-card="{card}"' in page
    assert 'id="amount"' in page  # the Overview's tile links to /log#amount
    hindsight = page[page.index('<tr data-source="hindsight"'):]
    hindsight = hindsight[: hindsight.index("</tr>")]
    # facts_wiki has 2 calls, hindsight 1 that failed: half the longest bar, all of it red
    assert '<span class="err" style="width:50.0%">' in hindsight and 'class="ok"' in hindsight
    assert '<span class="chip red" data-chip>1 error</span>' in hindsight
    facts = page[page.index('<tr data-source="facts_wiki"'):]
    assert '<span class="ok" style="width:100.0%">' in facts[: facts.index("</tr>")]
    assert 'class="none"' in page  # the six days before today have no calls


async def test_call_message_only_with_switch(make_web, login):
    old = [{**ENTRIES[1], "ts": _ago(1), "message": "page q_secret not found"}]
    _, client = await _open(make_web, login, old, toml=TOML)
    page = await client.get("/log")
    assert "q_secret" not in page.text and "SourceError" in page.text  # the problem by its class alone
    _, client = await _open(make_web, login, old)
    assert "page q_secret not found" in (await client.get("/log")).text


async def test_switch_on_shows_calls_and_banner(make_web, login):
    _, client = await _open(make_web, login)
    page = await client.get("/log")
    assert page.status_code == 200
    text = page.text
    assert "Queries are logged (<code>[server] log_queries</code>)." in text
    assert text.index("q_second") < text.index("q_first") < text.index("q_ports")
    assert "laptop" in text and "41 ms" in text and "SourceError" in text
    assert 'hx-get="/log/rows"' in text and 'hx-include="#log-filter"' in text and 'hx-target="#log-rows"' in text
    assert '<tbody id="log-rows"' in text
    for value in ("me", "hermes", "facts_wiki_search", "hindsight_recall", "ok", "error"):
        assert f'<option value="{value}"' in text
    german = await client.get("/log", headers={"Accept-Language": "de"})
    assert "Fragen werden mitgeschrieben (<code>[server] log_queries</code>)." in german.text


async def test_repeated_problem_since_yesterday_has_its_date(make_web, login):
    midnight = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    first = midnight - timedelta(seconds=1)  # yesterday, within the last 24 hours
    failed = [{**ENTRIES[1], "ts": first.isoformat()}, {**ENTRIES[1], "ts": NOW.isoformat()}]
    _, client = await _open(make_web, login, failed, toml=TOML)
    page = (await client.get("/log")).text
    assert f"2× since {first.day} {first:%B %Y, %H:%M}<" in page


async def test_problems_from_app_log(web, login):
    state, client = web
    await login(client, state)
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S,000")
    record = f"{stamp} WARNING thalamus.drift: contract of hindsight drifted\n"
    (state.instance.logs_dir / LOG_NAME).write_text(record * 3, encoding="utf-8")
    page = (await client.get("/log")).text
    assert page.count("<tr data-problem>") == 1 and "contract of hindsight drifted" in page and "3× since" in page


async def test_log_page_filters(make_web, login):
    _, client = await _open(make_web, login)
    page = await client.get("/log?user=hermes&tool=&outcome=")
    assert page.status_code == 200
    assert "q_second" in page.text and "q_first" in page.text and "q_ports" not in page.text
    assert '<option value="hermes" selected>' in page.text
    page = await client.get("/log?user=hermes&outcome=ok")
    assert "q_second" in page.text and "q_first" not in page.text and "q_ports" not in page.text
    page = await client.get("/log?tool=hindsight_recall")
    assert "q_first" in page.text and "q_second" not in page.text


async def test_rows_partial(make_web, login):
    _, client = await _open(make_web, login)
    rows = await client.get("/log/rows?user=me", headers={"HX-Request": "true"})
    assert rows.status_code == 200
    assert rows.text.lstrip().startswith("<tr") and "<html" not in rows.text
    assert "q_ports" in rows.text and "q_second" not in rows.text


async def test_log_page_escapes_arguments(make_web, login):
    _, client = await _open(make_web, login, [{**ENTRIES[0], "args": {"q": "<script>x</script>"}}])
    page = await client.get("/log")
    assert "&lt;script&gt;" in page.text and "<script>x" not in page.text


async def test_a_corrupt_edge_time_shows_as_it_is(make_web, login):
    """A call-log line with a naive edge time (no local time exists for it) shows its text; the page stays up."""
    edge = {**ENTRIES[0], "ts": "9999-12-31T23:59:59"}
    _, client = await _open(make_web, login, [edge, ENTRIES[2]])
    page = await client.get("/log")
    assert page.status_code == 200 and "<td>9999-12-31T23:59:59</td>" in page.text


async def test_long_arguments_are_shortened(make_web, login):
    _, client = await _open(make_web, login, [{**ENTRIES[0], "args": {"q": "x" * 300}}])
    page = await client.get("/log")
    shown = escape(json.dumps({"q": "x" * 300})[:119] + "…")
    assert shown in page.text and "x" * 120 not in page.text


async def test_at_most_200_rows(make_web, login):
    entries = [{**ENTRIES[0], "args": {"n": i}} for i in range(250)]
    _, client = await _open(make_web, login, entries)
    rows = await client.get("/log/rows")
    assert rows.text.count("<tr data-call") == 200
    assert escape('{"n": 249}') in rows.text and escape('{"n": 49}') not in rows.text
    assert "250" in rows.text  # how many matched


async def test_empty_log(make_web, login):
    state, client = await make_web(toml=TOML_ON)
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


async def test_unreadable_logs_show_a_note(make_web, login):
    state, client = await make_web(toml=TOML_ON)
    await login(client, state)
    state.call_log.mkdir(parents=True)  # reading it fails with an OSError on every platform
    (state.instance.logs_dir / LOG_NAME).mkdir()
    page = await client.get("/log")
    assert page.status_code == 200 and "The call log cannot be read" in page.text and "No calls yet." not in page.text
    assert "The app log cannot be read" in page.text
    rows = await client.get("/log/rows")
    assert rows.status_code == 200 and "The call log cannot be read" in rows.text
    german = await client.get("/log", headers={"Accept-Language": "de"})
    assert "Das Log der Aufrufe ist nicht lesbar" in german.text and "Das Log der App ist nicht lesbar" in german.text


async def test_log_read_off_the_event_loop(make_web, login, monkeypatch):
    _, client = await _open(make_web, login)
    threads = []

    def every(path):
        threads.append(threading.current_thread())
        return read_all(path)

    monkeypatch.setattr(log, "read_all", every)
    assert "q_first" in (await client.get("/log")).text and "q_first" in (await client.get("/log/rows")).text
    assert len(threads) == 2 and threading.main_thread() not in threads  # /mcp is served on the loop meanwhile


def test_log_view_takes_the_latest_entries_newest_first(monkeypatch):
    monkeypatch.setattr(log, "READ", 3)
    view = log.log_view([{"tool": f"t{i}"} for i in range(5)], {})
    assert [row.tool for row in view.rows] == ["t4", "t3", "t2"] and view.read == 3 and not view.unreadable
