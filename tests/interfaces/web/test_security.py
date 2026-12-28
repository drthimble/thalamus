"""The guard of the pages: host, origin and cookie; /mcp and the System One proxy untouched."""

import httpx2
import pytest
from starlette.routing import Route

from thalamus.core.access import hash_token
from thalamus.experimental.systemone_proxy import PATH as SYSTEMONE_PATH
from thalamus.interfaces.web import create_app
from thalamus.interfaces.web.security import NO_FRAMING, allowed_hosts, cookie_name, matches

OWN = "http://127.0.0.1:8700"  # the app's origin (conftest.OWN)


async def test_helpers(web):
    state, _ = web
    assert cookie_name(state.instance) == f"thalamus_{state.instance.instance_id}"
    assert allowed_hosts(8700) == {"127.0.0.1:8700", "localhost:8700"}
    assert matches("abc", "abc") and not matches("abd", "abc") and not matches(None, "abc")
    assert not matches("äbc", "abc")  # not ASCII: refused, not an error


async def test_foreign_host_refused(web, login):
    state, client = web
    await login(client, state)
    r = await client.get("/sources", headers={"Host": "evil.example:8700"})
    assert r.status_code == 403 and r.headers["X-Frame-Options"] == "DENY"
    assert "another host name" in r.text
    r = await client.get("/sources", headers={"Host": "127.0.0.1:8701"})  # another port is another app
    assert r.status_code == 403


@pytest.mark.parametrize("address", ["192.168.1.7", "172.17.0.1", "not-an-address"])
async def test_a_request_from_another_computer_refused(make_web, login, address):
    """With `[server] host = "0.0.0.0"` another computer reaches the port and may send any Host; /mcp is for it."""
    state, client = await make_web(mcp=True)
    await login(client, state)
    elsewhere = httpx2.ASGITransport(app=create_app(state), client=(address, 5000))
    async with httpx2.AsyncClient(transport=elsewhere, base_url=OWN, cookies=client.cookies) as other:
        for path in ("/", "/sources", "/health", "/start", "/static/base.css"):
            r = await other.get(path)
            assert r.status_code == 403 and "from another computer" in r.text, path
    mcp = httpx2.ASGITransport(app=client._transport.app, client=(address, 5000))
    async with httpx2.AsyncClient(transport=mcp, base_url=OWN) as other:
        assert (await other.post("/mcp", json={})).status_code == 401  # FastMCP's answer: only the token is missing


async def test_post_from_foreign_origin_refused(web, login):
    state, client = web
    await login(client, state)
    data = {"lang": "de", "next": "/sources"}
    r = await client.post("/language", data=data, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403 and "did not come from a page of the app" in r.text
    assert (await client.post("/language", data=data)).status_code == 403  # neither Origin nor Referer
    r = await client.post("/language", data=data, headers={"Referer": "http://evil.example/sources"})
    assert r.status_code == 403
    r = await client.post("/language", data=data, headers={"Referer": OWN + "/sources"})
    assert r.status_code == 303
    r = await client.post("/language", data=data, headers={"Origin": OWN})
    assert r.status_code == 303


async def test_without_cookie_locked(web):
    _, client = web
    r = await client.get("/sources")
    assert r.status_code == 401 and "Please open Thalamus" in r.text and "HX-Refresh" not in r.headers
    assert r.headers["X-Frame-Options"] == "DENY"
    r = await client.get("/sources", headers={"HX-Request": "true"})
    assert r.status_code == 401 and r.headers["HX-Refresh"] == "true"
    r = await client.post("/quit", headers={"Origin": OWN})
    assert r.status_code == 401


async def test_wrong_cookie_locked(web):
    state, client = web
    client.cookies.set(cookie_name(state.instance), state.secret)  # the secret is not the cookie's value
    assert (await client.get("/sources")).status_code == 401


async def test_open_paths_without_cookie(web):
    _, client = web
    assert (await client.get("/health")).status_code == 200
    for name in ("base.css", "app.css"):
        r = await client.get(f"/static/{name}")
        assert r.status_code == 200 and r.headers["X-Frame-Options"] == "DENY"
        assert r.headers["content-type"].startswith("text/css") and r.text.strip()
    for name in ("thalamus-logo.svg", "thalamus-day.svg", "thalamus-favicon.svg", "spine-day.svg",
                 "spine-logo.svg"):
        assert (await client.get(f"/static/{name}")).status_code == 200
    ico = await client.get("/static/thalamus.ico")
    assert ico.status_code == 200 and ico.content[:4] == b"\x00\x00\x01\x00"  # an icon file (ICONDIR)


async def test_every_answer_forbids_framing(web, login):
    state, client = web
    await login(client, state)
    for path in ("/sources", "/access", "/users", "/log", "/health", "/"):
        r = await client.get(path)
        assert all(r.headers[name] == value for name, value in NO_FRAMING.items()), path


async def test_mcp_not_guarded(make_web):
    _, client = await make_web(mcp=True)
    r = await client.post("/mcp", json={}, headers={"Host": "evil.example"})  # foreign host, no cookie, no Origin
    assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Bearer")
    assert "X-Frame-Options" not in r.headers
    r = await client.get("/mcp/other", headers={"Host": "evil.example"})  # below /mcp: FastMCP's answer too
    assert r.status_code == 404 and "X-Frame-Options" not in r.headers


async def test_systemone_proxy_not_guarded(make_web):
    toml = f"""\
unlock = ["experimental"]

[server]
port = 8700

[experimental.systemone_proxy]
upstream_url = "https://llm.example.com"
upstream_model = "decision-model"
clients = {{ hindsight = "{hash_token("right")}" }}
"""
    _, client = await make_web(toml=toml, mcp=True)
    # Foreign host, no cookie, no Origin: the proxy's own answer, not the guard's (wrong token, so no upstream call).
    r = await client.post(SYSTEMONE_PATH, json={}, headers={"Host": "evil.example", "Authorization": "Bearer wrong"})
    assert r.status_code == 401 and r.json() == {"detail": "invalid token"}
    assert "X-Frame-Options" not in r.headers


async def test_other_scopes_refused(web):
    state, _ = web
    app = create_app(state)
    sent = []

    async def receive():
        return {"type": "websocket.connect"}

    async def send(message):
        sent.append(message)

    await app({"type": "websocket", "path": "/sources", "headers": [], "query_string": b""}, receive, send)
    assert sent == [{"type": "websocket.close", "code": 1008}]


async def test_lifespan_passes(web):
    state, _ = web
    app = create_app(state)
    events = iter([{"type": "lifespan.startup"}, {"type": "lifespan.shutdown"}])
    sent = []

    async def receive():
        return next(events)

    async def send(message):
        sent.append(message["type"])

    await app({"type": "lifespan", "state": {}}, receive, send)
    assert sent == ["lifespan.startup.complete", "lifespan.shutdown.complete"]


async def test_server_error_forbids_framing(web):
    state, _ = web
    app = create_app(state)

    async def boom(request):
        raise RuntimeError("boom")

    app.router.routes.append(Route("/boom", boom))
    transport = httpx2.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx2.AsyncClient(transport=transport, base_url=OWN) as client:
        client.cookies.set(cookie_name(state.instance), state.token)
        r = await client.get("/boom")
    assert r.status_code == 500 and "boom" not in r.text
    assert all(r.headers[name] == value for name, value in NO_FRAMING.items())
