"""The guard of the pages: host, origin and cookie; /mcp untouched."""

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
    r = await client.get("/static/app.css")
    assert r.status_code == 200 and r.headers["X-Frame-Options"] == "DENY"
    assert (await client.get("/static/thalamus-logo.svg")).status_code == 200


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
