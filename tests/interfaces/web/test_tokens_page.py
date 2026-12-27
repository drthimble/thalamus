"""The page "Access": a card per client (Claude Code, Claude Desktop, Hermes Agent, another) with its tokens of
every user, the most recently used first, and its form (folded under its tokens), and the answer that shows a new
token once with its snippets. Only the token's hash is stored; deleting a token locks it. A user's page lists its
tokens too."""

import re
import sqlite3

from pages import duplicate_ids, fold_of, folds, open_folds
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
    assert page.status_code == 200 and "No tokens for Claude Code yet." in page.text
    assert "No tokens for Other clients yet." in page.text


async def test_form_has_the_kinds_defaults(web, login):
    _, client = await _open(web, login)
    page = (await client.get("/access")).text
    form = fold_of(page, "new-token-claude_desktop")
    assert 'name="name" value="claude_desktop"' in form and 'name="wait" value="40s"' in form
    assert '<option value="me" selected>' in form
    form = fold_of(page, "new-token-claude_code")
    assert 'name="name" value="claude_code"' in form and 'name="wait" value=""' in form


async def test_create_token_shows_it_once(web, login, post):
    state, client = await _open(web, login)
    r = await post(client, "/access/new", {"kind": "claude_code", "user": "me", "name": "laptop"})
    assert r.status_code == 200
    token = extract_token(r.text)
    assert r.headers["cache-control"] == "no-store" and len(token) >= 43
    assert "claude mcp add" in r.text and f"Bearer {token}" in r.text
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
    assert r.headers["location"] == "/access?deleted=1&open=tokens-claude_code#tokens-claude_code"  # its card, open
    assert r.status_code == 303
    assert state.db.tokens() == []
    page = await client.get("/access?deleted=1")
    assert "Token deleted." in page.text


async def test_german_page(web, login):
    _, client = await _open(web, login)
    page = (await client.get("/access", headers={"Accept-Language": "de"})).text
    assert "<summary>Claude Code anbinden</summary>" in fold_of(page, "new-token-claude_code")
    assert "<summary>Anderen Client anbinden</summary>" in fold_of(page, "new-token-other")



# --- D8: the forms fold under the list, one per client ---


async def test_page_offers_four_kinds_folded_under_the_list(web, login):
    state, client = await _open(web, login)
    state.db.add_token("me", "laptop", "claude_code", None)
    page = (await client.get("/access")).text
    kinds = ["claude_code", "claude_desktop", "hermes", "other"]
    assert folds(page) == [f"new-token-{kind}" for kind in kinds] and open_folds(page) == []
    assert duplicate_ids(page) == [] and "?add=" not in page and "<select name=\"add\">" not in page
    assert page.index('data-token="me.laptop"') < page.index('data-entry="new-token-claude_code"')
    form = fold_of(page, "new-token-hermes")
    assert form.startswith('<details class="edit add" id="new-token-hermes"')
    assert "<summary>Connect Hermes Agent</summary>" in form
    assert 'action="/access/new#new-token-hermes"' in form and 'name="kind" value="hermes"' in form
    assert 'id="new-token-hermes-wait-help"' in form


async def test_created_token_on_top_once(web, login, post):
    state, client = await _open(web, login)
    r = await post(client, "/access/new", {"kind": "hermes", "user": "me", "name": "hermes"})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    token = extract_token(r.text)
    assert "hermes mcp add thalamus --url http://" in r.text
    assert r.text.count(token) == 1  # beside the command, not in it
    assert r.text.index(token) < r.text.index('data-token="me.hermes"')  # the token above the list


async def test_token_not_shown_again(web, login, post):
    state, client = await _open(web, login)
    r = await post(client, "/access/new", {"kind": "claude_code", "user": "me", "name": "laptop"})
    token = extract_token(r.text)
    assert token not in (await client.get("/access")).text


async def test_refused_token_form_renders_page(web, login, post):
    state, client = await _open(web, login)
    r = await post(client, "/access/new", {"kind": "hermes", "user": "me", "name": ""})
    assert r.status_code == 400 and open_folds(r.text) == ["new-token-hermes"] and duplicate_ids(r.text) == []
    form = fold_of(r.text, "new-token-hermes")
    assert 'role="alert"' in form and 'id="new-token-hermes_error"' in form and 'name="name" value=""' in form


# --- a card per client, the most recently used first ---


def _card(page: str, kind: str) -> str:
    start = page.index(f'<section class="card" id="tokens-{kind}"')
    return page[start : page.index("</section>", start)]


async def test_a_card_per_client_with_its_tokens_and_form(web, login):
    state, client = await _open(web, login)
    state.db.add_token("me", "laptop", "claude_code", None)
    state.db.add_token("me", "nas", "hermes", None)
    page = (await client.get("/access")).text
    cards = ["claude_code", "claude_desktop", "hermes", "other"]
    places = [page.index(f'id="tokens-{kind}"') for kind in cards]
    assert places == sorted(places)
    code, hermes, other = _card(page, "claude_code"), _card(page, "hermes"), _card(page, "other")
    assert 'data-token="me.laptop"' in code and 'data-token="me.nas"' not in code
    assert 'data-token="me.nas"' in hermes and 'data-entry="new-token-hermes"' in hermes
    assert '<span class="state" data-state>1 token · 1 never used</span>' in code
    assert '<h3>Other clients</h3><span class="state" data-state>none</span>' in other
    assert "No tokens for Other clients yet." in other and 'data-entry="new-token-other"' in other


async def test_most_recently_used_first_never_used_last(web, login):
    state, client = await _open(web, login)
    old = state.db.add_token("me", "old", "claude_code", None)
    state.db.add_token("me", "fresh", "claude_code", None)
    new = state.db.add_token("me", "new", "claude_code", None)
    state.db.touch(hash_token(old), "2026-01-01T10:00:00+00:00")
    state.db.touch(hash_token(new), "2026-11-01T10:00:00+00:00")
    card = _card((await client.get("/access")).text, "claude_code")
    order = [card.index(f'data-token="me.{name}"') for name in ("new", "old", "fresh")]
    assert order == sorted(order)
    assert '<span class="state" data-state>3 tokens · 1 never used</span>' in card


async def test_german_cards(web, login):
    _, client = await _open(web, login)
    page = (await client.get("/access", headers={"Accept-Language": "de"})).text
    assert '<h3>Andere Clients</h3><span class="state" data-state>keine</span>' in _card(page, "other")
    assert "Noch keine Tokens für Claude Code." in _card(page, "claude_code")


# --- a user's page lists its tokens ---


async def test_users_page_links_count_to_the_users_tokens(web, login):
    state, client = await _open(web, login)
    state.db.add_token("me", "laptop", "claude_desktop", 40.0)
    page = (await client.get("/users")).text
    assert '<a href="/users/user/me#tokens">1</a>' in page
    page = (await client.get("/users/user/me")).text
    card = page[page.index('data-card="tokens" id="tokens"') :]
    assert 'data-token="me.laptop"' in card and "<td>Claude Desktop</td>" in card and 'href="/access"' in card
    assert '<input type="hidden" name="back" value="user">' in card


async def test_delete_from_the_users_page_comes_back_to_it(web, login, post):
    state, client = await _open(web, login)
    state.db.add_token("me", "laptop", "claude_code", None)
    r = await post(client, "/access/me/laptop/delete", {"back": "user"})
    assert r.status_code == 303 and r.headers["location"] == "/users/user/me?deleted=1#tokens"
    assert state.db.tokens() == []
    page = (await client.get("/users/user/me?deleted=1")).text
    assert "Token deleted." in page and "No tokens yet." in page


FOLD = r'<section class="card" id="(tokens-[a-z_]+)" data-card="[^"]+"><details class="fold"( open)?>'


async def test_cards_fold_open_where_needed(web, login, post):
    state, client = await _open(web, login)
    assert all(not opened for _, opened in re.findall(FOLD, (await client.get("/access")).text))  # all folded
    page = (await client.get("/access?open=tokens-hermes")).text
    assert dict(re.findall(FOLD, page))["tokens-hermes"] == " open"
    r = await post(client, "/access/new", {"kind": "claude_desktop", "user": "me", "name": "laptop"})
    assert [card for card, opened in re.findall(FOLD, r.text) if opened] == ["tokens-claude_desktop"]  # the new one
    r = await post(client, "/access/new", {"kind": "other", "user": "nobody", "name": "x"})
    assert [card for card, opened in re.findall(FOLD, r.text) if opened] == ["tokens-other"]  # the refused form
