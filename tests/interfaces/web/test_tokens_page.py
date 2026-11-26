"""The page "Access": every user's tokens, the forms that make one for Claude Code, Claude Desktop or another client,
and the answer that shows a new token once with its snippets. Only the token's hash is stored; deleting a token
locks it."""

import re
import sqlite3

from thalamus.core.access import hash_token

TOKEN = re.compile(r'id="token">([A-Za-z0-9_-]+)<')


def extract_token(page: str) -> str:
    (token,) = TOKEN.findall(page)
    return token


def raw_hashes(db_path) -> set[str]:
    con = sqlite3.connect(db_path)
    try:
        return {row[0] for row in con.execute("SELECT sha256 FROM tokens")}
    finally:
        con.close()


def db_bytes(state) -> bytes:
    """The database's files as they lie on disk: the file and its write-ahead log."""
    path = state.instance.db_path
    files = [path, path.with_name(path.name + "-wal")]
    return b"".join(file.read_bytes() for file in files if file.exists())


async def _open(web, login):
    state, client = web
    await login(client, state)
    return state, client


async def test_page_lists_tokens(web, login):
    state, client = await _open(web, login)
    state.db.add_token("me", "laptop", "claude_desktop", 40.0)
    page = await client.get("/access")
    assert page.status_code == 200
    assert 'data-token="me.laptop"' in page.text and "Claude Desktop" in page.text and "40s" in page.text
    assert 'action="/access/me/laptop/delete"' in page.text


async def test_page_without_tokens(web, login):
    _, client = await _open(web, login)
    page = await client.get("/access")
    assert page.status_code == 200 and "No tokens yet." in page.text


async def test_form_has_the_kinds_defaults(web, login):
    _, client = await _open(web, login)
    form = await client.get("/access?add=claude_desktop")
    assert form.status_code == 200
    assert 'name="name" value="claude_desktop"' in form.text and 'name="wait" value="40s"' in form.text
    assert '<option value="me" selected>' in form.text
    form = await client.get("/access?add=claude_code")
    assert 'name="name" value="claude_code"' in form.text and 'name="wait" value=""' in form.text
    assert 'action="/access/new"' not in (await client.get("/access?add=nope")).text


async def test_create_token_shows_it_once(web, login, post):
    state, client = await _open(web, login)
    r = await post(client, "/access/new", {"kind": "claude_code", "user": "me", "name": "laptop"})
    assert r.status_code == 200
    token = extract_token(r.text)
    assert r.headers["cache-control"] == "no-store" and len(token) >= 43
    assert "claude mcp add-json thalamus" in r.text and f"Bearer {token}" in r.text
    page = await client.get("/access")
    assert 'data-token="me.laptop"' in page.text and token not in page.text
    assert hash_token(token) in raw_hashes(state.instance.db_path)
    assert token.encode() not in db_bytes(state)


async def test_desktop_default_wait(web, login, post):
    state, client = await _open(web, login)
    r = await post(client, "/access/new", {"kind": "claude_desktop", "user": "me", "name": "desk"})
    assert r.status_code == 200 and "claude_desktop_config.json" in r.text
    r = await post(client, "/access/new", {"kind": "other", "user": "me", "name": "other", "wait": "2m"})
    assert r.status_code == 200 and "URL: http://127.0.0.1:8700/mcp" in r.text
    r = await post(client, "/access/new", {"kind": "claude_code", "user": "me", "name": "code", "wait": ""})
    assert r.status_code == 200
    assert {row.name: row.wait for row in state.db.tokens()} == {"desk": 40.0, "other": 120.0, "code": None}


async def test_token_name_rules(web, login, post):
    state, client = await _open(web, login)
    r = await post(client, "/access/new", {"kind": "claude_code", "user": "me", "name": "Laptop"})
    assert r.status_code == 400 and 'name="name" value="Laptop" aria-invalid="true"' in r.text
    assert "lowercase letters" in r.text and "no-store" not in r.headers.get("cache-control", "")
    assert (await post(client, "/access/new", {"kind": "claude_code", "user": "me", "name": "a"})).status_code == 200
    r = await post(client, "/access/new", {"kind": "claude_code", "user": "me", "name": "a"})
    assert r.status_code == 400 and "This user already has a token named a." in r.text
    assert [row.name for row in state.db.tokens()] == ["a"]


async def test_refused_user_and_wait(web, login, post):
    state, client = await _open(web, login)
    r = await post(client, "/access/new", {"kind": "other", "user": "ghost", "name": "x"})
    assert r.status_code == 400 and "There is no such user." in r.text
    for wait in ("soon", "0s", "-5"):
        r = await post(client, "/access/new", {"kind": "other", "user": "me", "name": "x", "wait": wait})
        assert r.status_code == 400 and f'name="wait" value="{wait}" aria-invalid="true"' in r.text
    assert (await post(client, "/access/new", {"kind": "nope", "user": "me", "name": "x"})).status_code == 404
    assert state.db.tokens() == []


async def test_delete_token(web, login, post):
    state, client = await _open(web, login)
    state.db.add_token("me", "laptop", "claude_code", None)
    r = await post(client, "/access/me/laptop/delete")
    assert r.status_code == 303 and r.headers["location"] == "/access?deleted=1#tokens"
    assert state.db.tokens() == []
    page = await client.get("/access?deleted=1")
    assert "Token deleted." in page.text


async def test_german_page(web, login):
    _, client = await _open(web, login)
    page = await client.get("/access?add=claude_code", headers={"Accept-Language": "de"})
    assert page.status_code == 200 and "Claude Code anbinden" in page.text



# --- plan 20: one select, the form inline, Hermes Agent ---


async def test_page_offers_four_kinds_in_one_select(web, login):
    _, client = await _open(web, login)
    page = (await client.get("/access")).text
    select = re.search(r'<select name="add">(.*?)</select>', page, re.DOTALL).group(1)
    assert re.findall(r'<option value="(\w+)"', select) == ["claude_code", "claude_desktop", "hermes", "other"]
    assert "Hermes Agent" in select and "btn primary" not in page and "/access/new?kind=" not in page


async def test_add_opens_form_inline(web, login):
    _, client = await _open(web, login)
    page = (await client.get("/access?add=hermes")).text
    assert 'action="/access/new#' in page and 'name="kind" value="hermes"' in page
    assert 'href="/access#new-token">Cancel</a>' in page
    assert (await client.get("/access?add=nope")).status_code == 200


async def test_created_token_on_top_once(web, login, post):
    state, client = await _open(web, login)
    r = await post(client, "/access/new", {"kind": "hermes", "user": "me", "name": "hermes"})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    token = extract_token(r.text)
    assert f"MCP_THALAMUS_API_KEY={token}" in r.text and "${MCP_THALAMUS_API_KEY}" in r.text
    assert r.text.index(token) < r.text.index('data-token="me.hermes"')  # the token above the list


async def test_token_not_shown_again(web, login, post):
    state, client = await _open(web, login)
    r = await post(client, "/access/new", {"kind": "claude_code", "user": "me", "name": "laptop"})
    token = extract_token(r.text)
    for address in ("/access", "/access?add=claude_code"):
        assert token not in (await client.get(address)).text


async def test_refused_token_form_renders_page(web, login, post):
    state, client = await _open(web, login)
    r = await post(client, "/access/new", {"kind": "hermes", "user": "me", "name": ""})
    assert r.status_code == 400 and 'action="/access/new#' in r.text and 'role="alert"' in r.text
    assert 'name="kind" value="hermes"' in r.text


async def test_select_shows_the_open_kind(web, login):
    _, client = await _open(web, login)
    page = (await client.get("/access?add=hermes")).text
    assert '<option value="hermes" selected>' in page and '<option value="claude_code" selected>' not in page



async def test_token_form_posts_to_its_place(web, login):
    _, client = await _open(web, login)
    assert 'action="/access/new#new-token"' in (await client.get("/access?add=hermes")).text
