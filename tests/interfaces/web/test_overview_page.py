"""The page "Overview", the start page: the tiles of health, problems and calls (moved from the page Log), the tile
Access (users, groups, tokens), the live state's warnings, the card Endpoint and the card Companion apps."""

import json
import re
from datetime import UTC, datetime

from fakes import FakeSource
from markupsafe import escape

from thalamus.app.instance import LOG_NAME
from thalamus.core.source import SourceStatus
from thalamus.core.userdb import Group, Rights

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


async def test_endpoint_local(web, login):
    state, client = web
    await login(client, state)
    card = _card((await client.get("/overview")).text, "endpoint")
    assert '<code id="endpoint-url">http://127.0.0.1:8700/mcp</code>' in card and 'data-copy="endpoint-url"' in card
    assert "Only this computer reaches it." in card and 'href="/access"' in card
    assert 'data-chip="restart"' not in card and "log_queries" not in card
    german = _card((await client.get("/overview", headers={"Accept-Language": "de"})).text, "endpoint")
    assert "Nur dieser Rechner erreicht ihn." in german


async def test_endpoint_public_host(make_web, login):
    toml = TOML.replace("port = 8700\n", 'port = 8700\npublic_host = "myhost.local"\n')
    state, client = await _overview(make_web, login, toml=toml)
    card = _card((await client.get("/overview")).text, "endpoint")
    assert "http://myhost.local:8700/mcp" in card


async def test_endpoint_everywhere(make_web, login):
    state, client = await _overview(make_web, login)
    state.address = "0.0.0.0"  # the app listens on every address
    card = _card((await client.get("/overview")).text, "endpoint")
    assert "Clients on other computers reach it too." in card and 'data-chip="restart"' in card  # the file says 127.0.0.1


async def test_endpoint_restart_needed(make_web, login):
    # The file asks for every address; the app still listens where it started: it says so, and that a restart is needed.
    toml = TOML.replace("port = 8700\n", 'port = 8700\nhost = "0.0.0.0"\n')
    state, client = await _overview(make_web, login, toml=toml)
    card = _card((await client.get("/overview")).text, "endpoint")
    assert "Only this computer reaches it." in card
    assert 'data-chip="restart"' in card and ">restart needed<" in card
    german = _card((await client.get("/overview", headers={"Accept-Language": "de"})).text, "endpoint")
    assert ">Neustart nötig<" in german


async def test_endpoint_queries_note(make_web, login):
    toml = TOML.replace("port = 8700\n", "port = 8700\nlog_queries = true\n")
    state, client = await _overview(make_web, login, toml=toml)
    card = _card((await client.get("/overview")).text, "endpoint")
    assert "Queries are logged (<code>[server] log_queries</code>)." in card
