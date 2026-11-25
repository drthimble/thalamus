"""Fixtures of the web pages: a WebState on a live config in tmp_path, and a client of the app.

`make_web(toml=..., files=..., builders=..., mcp=False)` builds one: `files` (name -> text) are written beside the
thalamus.toml first (an included spine.toml, a token file), `builders` replace the fake builders, and `mcp=True` mounts
the MCP app under /mcp. `web` is make_web() with the defaults. Missing texts fail (render.STRICT) in every web test.
The client is not logged in: `await login(client, state)` opens the start URL, `await post(client, path, data)` sends
a form as the app's own pages do (with Origin)."""

from __future__ import annotations

from unittest.mock import Mock

import httpx2
import pytest
from fakes import FakeSource

from thalamus.app.instance import open_instance
from thalamus.core.config import ServerConfig
from thalamus.core.observability import CallLog
from thalamus.core.stand import Live
from thalamus.core.userdb import DbAccess, UserDb
from thalamus.interfaces.mcp.server import build_server
from thalamus.interfaces.web import build_app, render
from thalamus.interfaces.web.state import WebState

PORT = 8700
OWN = f"http://127.0.0.1:{PORT}"  # the app's origin, as the client's base_url
SECRET = "test-secret"

TOML = """\
[server]
port = 8700

[wikis.w]
web_url = "https://g.x/a/w"
repo_url = "https://g.x/a/w.git"
forge = "forgejo"

[sources.facts_wiki]
wiki = "w"
purpose = "Facts."
"""


def fake_builders():
    """A FakeSource for every source kind, with the section's purpose."""

    def build(name, section, app):
        return FakeSource(name, purpose=section.get("purpose", "Fake source."))

    return {"wiki": build, "hindsight": build, "lightrag": build}


@pytest.fixture(autouse=True)
def strict_texts(monkeypatch):
    """A page that renders a key without a text fails its test (render.STRICT) instead of falling back."""
    monkeypatch.setattr(render, "STRICT", True)


@pytest.fixture
async def make_web(tmp_path):
    """Factory: `await make_web(toml=TOML, files=None, builders=None, mcp=False)` -> (state, client)."""
    opened: list[tuple[Live, UserDb, httpx2.AsyncClient]] = []

    async def make(toml=TOML, files=None, builders=None, mcp=False):
        for name, text in (files or {}).items():
            (tmp_path / name).write_text(text, encoding="utf-8")
        config = tmp_path / "thalamus.toml"
        config.write_text(toml, encoding="utf-8")
        instance = open_instance(str(config))
        db = UserDb(instance.db_path)
        db.ensure_first_user("me")
        store = DbAccess(db)
        live = await Live.start(
            instance.config_path,
            access=lambda _: store,
            env={},
            builders=fake_builders() if builders is None else builders,
            clients=False,
        )
        call_log = instance.data_dir / "logs" / "calls.jsonl"
        state = WebState(
            instance=instance,
            secret=SECRET,
            token="cookie-of-this-start",
            port=PORT,
            live=live,
            db=db,
            call_log=call_log,
            shutdown=Mock(),
        )
        mcp_app = None
        if mcp:
            server = build_server(live, lambda: store, CallLog(call_log), server=ServerConfig())
            mcp_app = server.http_app(path="/mcp")
        app = build_app(state, mcp_app)
        client = httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url=OWN)
        opened.append((live, db, client))
        return state, client

    yield make
    for live, db, client in opened:
        await client.aclose()
        await live.close()
        db.close()


@pytest.fixture
async def web(make_web):
    return await make_web()


async def _login(client, state):
    response = await client.get(f"/start?key={state.secret}")
    assert response.status_code == 303
    return response


async def _post(client, path, data=None, **kwargs):
    headers = {"Origin": OWN, **kwargs.pop("headers", {})}
    return await client.post(path, data=data or {}, headers=headers, **kwargs)


@pytest.fixture
def login():
    """`await login(client, state)`: the start URL with the secret; the client keeps the cookie."""
    return _login


@pytest.fixture
def post():
    """`await post(client, path, data)`: a form sent from the app's own page (Origin of the app)."""
    return _post
