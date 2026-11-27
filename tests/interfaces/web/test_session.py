"""The session of one start: start URL, health check, quitting, language, sidebar and the frame of every page."""

import re
from pathlib import Path

import thalamus
from thalamus.app.instance import health_proof
from thalamus.interfaces.web.language import language_cookie, local_target
from thalamus.interfaces.web.security import cookie_name
from thalamus.interfaces.web.sidebar import sidebar_cookie

NONCE = "0123456789abcdef0123456789abcdef"


async def test_start_with_wrong_key_refused(web):
    state, client = web
    for query in ("?key=wrong", "", "?key=" + state.token):  # the cookie's value is no key
        r = await client.get("/start" + query)
        assert r.status_code == 403 and "does not match" in r.text, query
        assert "set-cookie" not in r.headers


async def test_start_sets_cookie_and_hides_key(web):
    state, client = web
    r = await client.get(f"/start?key={state.secret}")
    assert r.status_code == 303 and r.headers["location"] == "/sources"
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie and "Max-Age=31536000" in cookie
    assert cookie.startswith(f"{cookie_name(state.instance)}={state.token};") and state.secret not in cookie
    r = await client.get("/sources")
    assert r.status_code == 200


async def test_root_leads_to_sources(web, login):
    state, client = web
    await login(client, state)
    r = await client.get("/")
    assert r.status_code == 303 and r.headers["location"] == "/sources"


async def test_health_proves_the_secret(web):
    state, client = web
    r = await client.get("/health")
    assert r.json() == {"app": "thalamus", "instance": state.instance.instance_id}
    r = await client.get(f"/health?nonce={NONCE}")
    assert r.json()["proof"] == health_proof(state.secret, NONCE)
    assert "proof" not in (await client.get("/health?nonce=xyz")).json()  # no nonce of the launcher


async def test_quit_shuts_down_after_the_page(web, login, post):
    state, client = web
    await login(client, state)
    state.shutdown.assert_not_called()
    page = (await client.get("/sources")).text
    assert 'title="Stops Thalamus: the pages and /mcp for every client."' in page  # more than this page
    r = await post(client, "/quit")
    assert r.status_code == 200 and "Thalamus has quit" in r.text
    state.shutdown.assert_called_once_with()


async def test_language_from_cookie_and_header(web, login, post):
    state, client = web
    await login(client, state)
    r = await client.get("/sources", headers={"Accept-Language": "de-DE,de;q=0.9,en;q=0.8"})
    assert '<html lang="de">' in r.text and "Quellen" in r.text
    r = await client.get("/sources")
    assert '<html lang="en">' in r.text and "Sources" in r.text
    r = await post(client, "/language", {"lang": "de", "next": "/users"})
    assert r.status_code == 303 and r.headers["location"] == "/users"
    cookie = r.headers["set-cookie"]
    assert cookie.startswith(f"{language_cookie(state.instance)}=de;") and "SameSite=Strict" in cookie
    r = await client.get("/sources", headers={"Accept-Language": "en"})  # the cookie wins
    assert '<html lang="de">' in r.text and "Nutzer &amp; Gruppen" in r.text
    assert (await post(client, "/language", {"lang": "fr"})).status_code == 400


async def test_switch_returns_to_local_paths_only(web, login, post):
    state, client = web
    await login(client, state)
    r = await post(client, "/language", {"lang": "en", "next": "//evil.example/x"})
    assert r.headers["location"] == "/"
    assert local_target("/log?user=x") == "/log?user=x"
    for target in ("https://evil.example", "//evil", "/\\evil", "/\tx", "relative"):
        assert local_target(target) == "/", target


async def test_sidebar_fold(web, login, post):
    state, client = web
    await login(client, state)
    assert 'class="window"' in (await client.get("/sources")).text
    r = await post(client, "/sidebar", {"folded": "1", "next": "/log"})
    assert r.status_code == 303 and r.headers["location"] == "/log"
    assert r.headers["set-cookie"].startswith(f"{sidebar_cookie(state.instance)}=1;")
    page = (await client.get("/log")).text
    assert 'class="window folded"' in page and "Expand sidebar" in page
    await post(client, "/sidebar", {"folded": "0", "next": "/log"})
    assert 'class="window"' in (await client.get("/log")).text
    assert (await post(client, "/sidebar", {"folded": "x"})).status_code == 400


async def test_brand_and_nav(web, login):
    state, client = web
    await login(client, state)
    page = (await client.get("/users", headers={"Accept-Language": "de"})).text
    assert "<b>Thalamus</b>" in page and "lokal" in page
    assert 'src="/static/thalamus-logo.svg"' in page
    # base.css (shared with Spine) first: app.css builds on its tokens, and a rule of the same weight wins when later
    assert re.findall(r'<link rel="stylesheet" href="([^"]+)">', page) == ["/static/base.css", "/static/app.css"]
    assert '<link rel="icon" href="/static/thalamus.ico" sizes="any">' in page  # for browsers without SVG favicons
    nav = re.search(r'<nav class="nav">(.*?)</nav>', page, re.S).group(1)
    assert re.findall(r'href="([^"]+)"', nav) == ["/sources", "/access", "/users", "/log"]
    assert re.findall(r'class="on" aria-current="page" href="([^"]+)"', nav) == ["/users"]
    assert "Beenden" in page and 'name="next" value="/users"' in page


async def test_sidebar_names_the_release_only(web, login, monkeypatch):
    # The release under the name, never the build of the Dr.Thimble package (Spine's card Instance names that).
    state, client = web
    await login(client, state)

    async def label(lang="en"):
        page = await client.get("/log", headers={"Accept-Language": lang})
        assert page.status_code == 200
        return re.search(r'<div class="label">(.*?)</div>', page.text, re.S).group(1)  # hidden when folded

    monkeypatch.setattr(thalamus, "__version__", "2.0.0rc1+26k26p07")
    shown = await label()
    assert ">2.0.0rc1</small>" in shown and "26k26p07" not in shown and "Build 2" not in shown
    assert (
        'title="Release 2.0.0rc1 of Thalamus. The Dr.Thimble build number is in Spine under Settings › Data &amp; '
        'instance."' in shown
    )
    shown = await label("de")
    assert ">2.0.0rc1</small>" in shown and "26k26p07" not in shown
    assert (
        'title="Release 2.0.0rc1 von Thalamus. Die Build-Nummer von Dr.Thimble steht in Spine unter Einstellungen › '
        'Daten &amp; Instanz."' in shown
    )

    monkeypatch.setattr(thalamus, "__version__", "2.0.0rc1")  # started from the source code: the same
    assert ">2.0.0rc1</small>" in await label()

    monkeypatch.setattr(thalamus, "__version__", thalamus.UNKNOWN_VERSION)  # not installed: no number to explain
    shown = await label()
    assert shown.count("<small") == 1 and "unknown" not in shown


async def test_each_page_has_its_head(web, login):
    state, client = web
    await login(client, state)
    for path, title, tab in (("/sources", "Sources", "Sources · "), ("/sources/connections", "Sources", "Connections · "),
                             ("/access", "Access", ""), ("/users", "Users &amp; groups", "Users · "),
                             ("/users/groups", "Users &amp; groups", "Groups · "), ("/log", "Log", "")):
        r = await client.get(path)
        assert r.status_code == 200 and f"<h2>{title}</h2>" in r.text and f"<title>{tab}{title} · Thalamus" in r.text


def test_every_colour_is_a_token():
    # Dark mode overrides base.css's tokens; a colour named anywhere else would stay light. So a colour (hex, rgb(),
    # rgba()) is only allowed inside a :root{…} block, the tokens.
    web = Path(thalamus.__file__).parent / "interfaces" / "web"
    files = [web / "static" / "base.css", web / "static" / "app.css", web / "static" / "app.js",
             *sorted((web / "templates").glob("*.html"))]
    colour = re.compile(r"#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?(?:[0-9a-fA-F]{2})?\b|\brgba?\(")
    found = {path.name: colour.findall(re.sub(r":root\{[^}]*\}", "", path.read_text(encoding="utf-8"))) for path in files}
    assert {name: hits for name, hits in found.items() if hits} == {}
    # base.css names the tokens for light and for dark; bye.html, which loads no stylesheet, the few it needs.
    for name in ("static/base.css", "templates/bye.html"):
        text = (web / name).read_text(encoding="utf-8")
        assert "color-scheme:light dark" in text and "@media (prefers-color-scheme:dark){" in text
