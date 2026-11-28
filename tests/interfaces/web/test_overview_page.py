"""The page "Overview", the start page: the tiles of health, problems and calls (moved from the page Log), the tile
Access (users, groups, tokens), the live state's warnings, the card Endpoint and the card Companion apps."""

import json
import re
import threading
from datetime import UTC, datetime
from pathlib import Path

from fakes import FakeSource
from markupsafe import escape

from thalamus.app.instance import LOG_NAME
from thalamus.core.source import SourceStatus
from thalamus.core.userdb import Group, Rights
from thalamus.interfaces.web import spine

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
NOW = datetime.now(UTC)
FAILED = {"ts": NOW.isoformat(), "tool": "hindsight_recall", "source": "hindsight", "outcome": "error",
          "error": "SourceError", "ms": 1200}


class Unreachable(FakeSource):
    """A source whose upstream check fails."""

    async def status(self) -> SourceStatus:
        return SourceStatus("unreachable", "ConnectError", NOW)


def write_log(state, entries):
    state.call_log.parent.mkdir(parents=True, exist_ok=True)
    state.call_log.write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")


async def _overview(make_web, login, **kwargs):
    state, client = await make_web(**kwargs)
    await login(client, state)
    return state, client


async def test_home_leads_to_overview(web, login):
    state, client = web
    start = await client.get(f"/start?key={state.secret}")
    assert start.status_code == 303 and start.headers["location"] == "/overview"
    root = await client.get("/")
    assert root.status_code == 303 and root.headers["location"] == "/overview"


async def test_tiles_moved_from_log(make_web, login):
    builders = {kind: lambda name, section, app: Unreachable(name) for kind in ("wiki", "hindsight", "lightrag")}
    state, client = await _overview(make_web, login, builders=builders)
    write_log(state, [FAILED, FAILED])
    page = (await client.get("/overview")).text
    assert 'data-count="unreachable">1 unreachable<' in page and 'data-count="ready"' not in page
    assert 'data-count="errors">2 errors<' in page and 'data-count="warnings">0 warnings<' in page
    assert '<a class="v" href="/sources" data-count="sources">1</a>' in page
    assert '<a class="v" href="/log#problems" data-count="problems">2</a>' in page
    assert '<a class="v" href="/log#amount" data-count="today">2</a>' in page
    german = (await client.get("/overview", headers={"Accept-Language": "de"})).text
    assert 'data-count="unreachable">1 nicht erreichbar<' in german and 'data-count="errors">2 Fehler<' in german
    assert "data-tile=" not in (await client.get("/log")).text


async def test_access_tile_counts_users_groups_tokens(make_web, login):
    state, client = await _overview(make_web, login)
    state.db.save_group(Group("team", Rights(read=("facts_wiki",))))
    state.db.add_token("me", "laptop", "claude_code", None)
    state.db.add_token("me", "desk", "claude_code", None)
    page = (await client.get("/overview")).text
    tile = re.search(r'<div class="stat" data-tile="access">(.*?)</div>\s*</div>', page, re.S).group(1)
    users, groups, tokens = len(state.db.users()), len(state.db.groups()), len(state.db.tokens())
    assert tokens == 2
    assert f'<a href="/users" data-count="users">{users} user' in tile
    assert f'<a href="/users/groups" data-count="groups">{groups} group' in tile
    assert '<a class="v" href="/access" data-count="tokens">2</a>' in tile
    german = (await client.get("/overview", headers={"Accept-Language": "de"})).text
    assert '<div class="k">Zugang</div>' in german and "1 Gruppe" in german


async def test_stand_warnings_on_overview_not_log(make_web, login):
    toml = TOML + '\n[sources.lost]\nwiki = "missing"\npurpose = "Lost."\n'
    state, client = await _overview(make_web, login, toml=toml)
    assert state.live.current.warnings
    overview = (await client.get("/overview")).text
    log = (await client.get("/log")).text
    for warning in state.live.current.warnings:
        assert str(escape(warning)) in overview and str(escape(warning)) not in log


async def test_empty_instance_renders(make_web, login):
    _, client = await _overview(make_web, login, toml="[server]\nport = 8700\n")
    page = await client.get("/overview")
    assert page.status_code == 200 and 'data-count="sources">0<' in page.text


async def test_unreadable_logs_note_on_overview(make_web, login):
    state, client = await _overview(make_web, login)
    state.call_log.mkdir(parents=True)  # reading it fails with an OSError on every platform
    (state.instance.logs_dir / LOG_NAME).mkdir()
    page = await client.get("/overview")
    assert page.status_code == 200
    assert "The call log cannot be read" in page.text and "The app log cannot be read" in page.text


async def test_nav_marks_overview(web, login):
    state, client = web
    await login(client, state)
    page = (await client.get("/overview")).text
    nav = re.search(r'<nav class="nav">(.*?)</nav>', page, re.S).group(1)
    assert re.findall(r'href="([^"]+)"', nav) == ["/overview", "/sources", "/access", "/users", "/log"]
    assert re.findall(r'class="on" aria-current="page" href="([^"]+)"', nav) == ["/overview"]
    assert "<h2>Overview</h2>" in page and "<title>Overview · Thalamus" in page
    assert "<h2>Übersicht</h2>" in (await client.get("/overview", headers={"Accept-Language": "de"})).text


def _card(page, name):
    return re.search(rf'<section class="card"[^>]*data-card="{name}">(.*?)</section>', page, re.S).group(1)


async def test_server_card_local(web, login):
    # What the card says is the state: where Thalamus listens and who reaches it; the address for a client comes with
    # its token on Access, so the card has no address of /mcp to copy, only the way there.
    state, client = web
    await login(client, state)
    card = _card((await client.get("/overview")).text, "server")
    assert "<h3>Server</h3>" in card and "<code>127.0.0.1:8700</code>" in card
    assert "Only this computer reaches it." in card
    assert '<a class="btn plain small" href="/access">Connect a client</a>' in card
    assert "/mcp" not in card and "data-copy" not in card
    assert 'data-chip="restart"' not in card and "log_queries" not in card
    german = _card((await client.get("/overview", headers={"Accept-Language": "de"})).text, "server")
    assert "Nur dieser Rechner erreicht ihn." in german and ">Client anbinden</a>" in german


async def test_server_card_everywhere(make_web, login):
    state, client = await _overview(make_web, login)
    state.address = "0.0.0.0"  # the app listens on every address
    card = _card((await client.get("/overview")).text, "server")
    assert "<code>0.0.0.0:8700</code>" in card and "Clients on other computers reach it too." in card
    assert 'data-chip="restart"' in card  # the file says 127.0.0.1


async def test_server_card_restart_needed(make_web, login):
    # The file asks for every address; the app still listens where it started: it says so, and that a restart is needed.
    toml = TOML.replace("port = 8700\n", 'port = 8700\nhost = "0.0.0.0"\n')
    state, client = await _overview(make_web, login, toml=toml)
    card = _card((await client.get("/overview")).text, "server")
    assert "Only this computer reaches it." in card
    assert 'data-chip="restart"' in card and ">restart needed<" in card
    german = _card((await client.get("/overview", headers={"Accept-Language": "de"})).text, "server")
    assert ">Neustart nötig<" in german


async def test_server_card_queries_note(make_web, login):
    toml = TOML.replace("port = 8700\n", "port = 8700\nlog_queries = true\n")
    state, client = await _overview(make_web, login, toml=toml)
    card = _card((await client.get("/overview")).text, "server")
    assert "Queries are logged (<code>[server] log_queries</code>)." in card


SPINE = '[wikis.team]\nweb_url = "https://g.x/a/team"\nforge = "forgejo"\n'
WITH_SPINE = 'include = ["spine.toml"]\n\n' + TOML
SPINE_URL = "http://127.0.0.1:47117/start?key=k"


async def _with_spine(make_web, login, monkeypatch, *, installed=True, running=False):
    """An app whose config includes a spine.toml, with Spine installed or not and running or not (find_spine_app and
    running_url replaced); the state, the client and the spine.toml's path."""
    state, client = await _overview(make_web, login, toml=WITH_SPINE, files={"spine.toml": SPINE})
    config = state.instance.config_path.parent / "spine.toml"
    monkeypatch.setattr(spine, "find_spine_app", lambda: Path("/bin/spine-app") if installed else None)
    monkeypatch.setattr(spine, "running_url", lambda exe, cfg: SPINE_URL if running and cfg == config else None)
    return state, client, config


def _row(page):
    return re.search(r'<div class="row" data-companion="spine" data-state="([a-z_]+)"(.*)', page, re.S)


async def test_companions_card_only_with_spine_include(make_web, login, post, monkeypatch):
    called = []
    monkeypatch.setattr(spine, "start", lambda *args, **kwargs: called.append(args))
    state, client = await _overview(make_web, login)
    assert 'data-card="companions"' not in (await client.get("/overview")).text
    assert (await client.get("/overview/companions")).status_code == 404
    assert (await post(client, "/overview/spine/start")).status_code == 404
    assert not called


async def test_overview_loads_the_row_on_its_own(make_web, login, monkeypatch):
    asked = []
    state, client, _ = await _with_spine(make_web, login, monkeypatch)
    monkeypatch.setattr(spine, "running_url", lambda exe, cfg: asked.append(cfg))
    page = (await client.get("/overview")).text
    card = _card(page, "companions")
    assert 'hx-get="/overview/companions" hx-trigger="load" hx-swap="outerHTML"' in card
    assert not asked  # the page does not wait for spine-app --url


async def test_companions_row_states(make_web, login, monkeypatch):
    state, client, _ = await _with_spine(make_web, login, monkeypatch, installed=False)
    row = _row((await client.get("/overview/companions")).text)
    assert row.group(1) == "not_installed" and "Spine is not installed." in row.group(2) and "<form" not in row.group(2)

    state, client, _ = await _with_spine(make_web, login, monkeypatch, running=True)
    text = (await client.get("/overview/companions")).text
    row = _row(text)
    assert row.group(1) == "running" and "Spine is running." in row.group(2)
    assert '<a class="btn plain small" href="/spine" target="_blank" rel="noreferrer">Open ↗</a>' in row.group(2)
    assert "<form" not in text and "Stop" not in text

    state, client, _ = await _with_spine(make_web, login, monkeypatch)
    row = _row((await client.get("/overview/companions", headers={"Accept-Language": "de"})).text)
    assert row.group(1) == "not_running" and "Spine läuft nicht oder antwortet nicht." in row.group(2)
    assert '<form method="post" action="/overview/spine/start">' in row.group(2) and ">Starten</button>" in row.group(2)


async def test_start_button_starts_once(make_web, login, post, monkeypatch):
    state, client, config = await _with_spine(make_web, login, monkeypatch)
    go, calls = threading.Event(), []

    def start(exe, cfg, log, timeout=spine.START_TIMEOUT):
        calls.append((exe, cfg, log))
        go.wait(5)
        return None

    monkeypatch.setattr(spine, "start", start)
    for _ in range(2):  # a double click, or a second tab
        response = await post(client, "/overview/spine/start")
        assert response.status_code == 303 and response.headers["location"] == "/overview"
    row = (await client.get("/overview/companions")).text
    assert 'data-state="starting"' in row and "Spine is starting …" in row
    assert 'hx-get="/overview/companions" hx-trigger="every 1s" hx-swap="outerHTML"' in row
    go.set()
    await state.spine_start
    assert calls == [(Path("/bin/spine-app"), config, state.instance.logs_dir / "spine.log")]


async def test_failed_start_shows_reason(make_web, login, post, monkeypatch):
    state, client, _ = await _with_spine(make_web, login, monkeypatch)
    monkeypatch.setattr(spine, "start", lambda *args, **kwargs: "boom <b>")
    await post(client, "/overview/spine/start")
    await state.spine_start
    row = _row((await client.get("/overview/companions")).text)
    assert row.group(1) == "failed" and "Spine did not start:" in row.group(2) and "boom &lt;b&gt;" in row.group(2)
    assert '<form method="post" action="/overview/spine/start">' in row.group(2)  # try again

    monkeypatch.setattr(spine, "start", lambda *args, **kwargs: "")
    await post(client, "/overview/spine/start")
    await state.spine_start
    german = (await client.get("/overview/companions", headers={"Accept-Language": "de"})).text
    assert "keine Ausgabe, siehe logs/spine.log" in german


async def test_start_without_spine_installed_starts_nothing(make_web, login, post, monkeypatch):
    called = []
    state, client, _ = await _with_spine(make_web, login, monkeypatch, installed=False)
    monkeypatch.setattr(spine, "start", lambda *args, **kwargs: called.append(args))
    assert (await post(client, "/overview/spine/start")).status_code == 303
    assert state.spine_start is None and not called


async def test_start_needs_origin(make_web, login, monkeypatch):
    called = []
    state, client, _ = await _with_spine(make_web, login, monkeypatch)
    monkeypatch.setattr(spine, "start", lambda *args, **kwargs: called.append(args))
    assert (await client.post("/overview/spine/start")).status_code == 403
    assert state.spine_start is None and not called


async def test_four_tiles_in_one_row_and_cards_side_by_side(web, login):
    # base.css (byte-identical with Spine's) holds the layout both apps share: four tiles a row on a wide window (its
    # narrower steps, two and then one, stay), two cards side by side, one below 1020px.
    state, client = web
    await login(client, state)
    page = (await client.get("/overview")).text
    assert '<div class="stats four">' in page and '<div class="cols">' in page
    base = (await client.get("/static/base.css")).text
    assert "@media (min-width:1021px){.stats.four{grid-template-columns:repeat(4,1fr)}}" in base
    assert ".cols{display:grid;grid-template-columns:1fr 1fr;gap:20px}" in base and ".cols>*{min-width:0}" in base
    narrow = base[base.index("@media (max-width:1020px){") :]
    assert ".cols{grid-template-columns:1fr}" in narrow[: narrow.index("\n}\n")]
    app = (await client.get("/static/app.css")).text
    assert ".stats.four" not in app and ".cols" not in app  # in one place only


async def test_start_runs_in_a_daemon_thread(make_web, login, post, monkeypatch):
    # A start may take 20 s; quitting Thalamus must not wait for it (asyncio.run joins its default executor's threads,
    # which are no daemons), or `thalamus app --quit` gives up after 15 s.
    state, client, _ = await _with_spine(make_web, login, monkeypatch)
    daemons = []
    monkeypatch.setattr(spine, "start", lambda *args, **kwargs: daemons.append(threading.current_thread().daemon))
    await post(client, "/overview/spine/start")
    await state.spine_start
    assert daemons == [True]


async def test_start_that_raises_is_logged_and_shown(make_web, login, post, monkeypatch, caplog):
    state, client, _ = await _with_spine(make_web, login, monkeypatch)

    def broken(*args, **kwargs):
        raise RuntimeError("kaputt")

    monkeypatch.setattr(spine, "start", broken)
    await post(client, "/overview/spine/start")
    await state.spine_start
    row = _row((await client.get("/overview/companions")).text)
    assert row.group(1) == "failed" and "RuntimeError: kaputt" in row.group(2)
    assert "cannot start Spine" in caplog.text


async def test_start_reason_wraps_in_its_box(web, login):
    state, client = web
    await login(client, state)
    css = (await client.get("/static/app.css")).text
    rule = re.search(r"\.tail\{([^}]*)\}", css).group(1)
    assert "white-space:pre-wrap" in rule and "overflow-wrap:anywhere" in rule
