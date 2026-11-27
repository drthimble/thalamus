"""The forms of `[semantic]` and `[search_all]`, linked from the page Sources: a save writes the own file (only what
differs from the defaults, after the probe) and returns to the section's card; a refusal shows the form again with
the message at its field and the file untouched. A pasted token goes to secrets/ and is never shown again."""

import os
import stat
import tomllib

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
EMBED = "http://tei:8080/v1/embeddings"
RERANK = "http://llama:8081/v1/rerank"
SEMANTIC = f'\n[semantic]\nembed_url = "{EMBED}"\nrerank_url = "{RERANK}"\n'
SEARCH_ALL = '\n[search_all]\npurpose = "Search every memory source."\n'
FORM = {"adv.embed_url": EMBED, "adv.rerank_url": RERANK, "embed_token_mode": "none", "rerank_token_mode": "none"}


def _doc(path) -> dict:
    return tomllib.loads(path.read_text(encoding="utf-8"))


async def _open(make_web, login, toml=TOML):
    state, client = await make_web(toml=toml)
    await login(client, state)
    return state, client, state.instance.config_path


async def test_semantic_form_creates_section(make_web, login, post):
    state, client, path = await _open(make_web, login)
    form = await client.get(f"/sources/search?open=settings-semantic")
    assert form.status_code == 200 and 'action="/settings/semantic#' in form.text
    assert 'name="adv.embed_url"' in form.text and 'required' in form.text.split('name="adv.embed_url"')[1][:120]
    assert 'name="embed_token_mode"' in form.text and 'name="adv.embed_token_env"' not in form.text
    assert 'action="/settings/semantic/delete"' not in form.text  # nothing to remove yet
    r = await post(client, "/settings/semantic", {**FORM, "adv.batch_size": "32", "adv.query_timeout": "10s"})
    assert r.status_code == 303 and r.headers["location"] == "/sources/search?saved=1#settings-semantic"
    assert _doc(path)["semantic"] == {"embed_url": EMBED, "rerank_url": RERANK}  # the defaults stay out
    assert state.live.current.config.semantic == {"embed_url": EMBED, "rerank_url": RERANK}
    form = (await client.get(f"/sources/search?open=settings-semantic")).text
    assert f'value="{EMBED}"' in form and 'action="/settings/semantic/delete#' in form


async def test_semantic_form_changes_and_removes(make_web, login, post):
    state, client, path = await _open(make_web, login, TOML + SEMANTIC + "batch_size = 16\n")
    form = (await client.get(f"/sources/search?open=settings-semantic")).text
    batch_size = form.split('data-field="batch_size"')[1].split("</div>")[0]
    embed_url = form.split('data-field="embed_url"')[1].split("</div>")[0]
    assert "data-chip" in batch_size and "data-chip" not in embed_url  # a required key is always set
    r = await post(client, "/settings/semantic", {**FORM, "adv.max_concurrent": "4"})
    assert r.status_code == 303
    assert _doc(path)["semantic"] == {"embed_url": EMBED, "rerank_url": RERANK, "max_concurrent": 4}
    r = await post(client, "/settings/semantic/delete", {})
    assert r.status_code == 303 and r.headers["location"] == "/sources/search?saved=1#settings-semantic"
    assert "semantic" not in _doc(path) and state.live.current.config.semantic is None


async def test_semantic_tokens_pasted(make_web, login, post):
    state, client, path = await _open(make_web, login)
    tokens = {"embed_token_mode": "paste", "embed_token_value": "t1", "rerank_token_mode": "env"}
    form = {**FORM, **tokens, "rerank_token_env": "RERANK_KEY"}
    r = await post(client, "/settings/semantic", form)
    assert r.status_code == 303 and "t1" not in r.text
    secret = path.parent / "secrets" / "semantic-embed_token"
    assert secret.read_text(encoding="ascii") == "t1"
    if os.name != "nt":
        assert stat.S_IMODE(secret.stat().st_mode) == 0o600
    semantic = _doc(path)["semantic"]
    assert semantic["embed_token_file"] == "secrets/semantic-embed_token"
    assert semantic["rerank_token_env"] == "RERANK_KEY"
    page = (await client.get(f"/sources/search?open=settings-semantic")).text
    assert "t1" not in page and 'value="keep" selected' in page and "RERANK_KEY" in page
    r = await post(client, "/settings/semantic", {**FORM, "embed_token_mode": "keep", "rerank_token_mode": "keep"})
    assert r.status_code == 303 and _doc(path)["semantic"] == semantic  # kept as they were


async def test_refused_semantic_form_never_refills_tokens(make_web, login, post):
    state, client, path = await _open(make_web, login)
    before = path.read_bytes()
    tokens = {"embed_token_mode": "paste", "embed_token_value": "t1", "rerank_token_mode": "env"}
    form = {**FORM, **tokens, "adv.embed_url": "nope", "rerank_token_env": "sk-rerank t2secret"}
    r = await post(client, "/settings/semantic", form)
    assert r.status_code == 400 and path.read_bytes() == before
    assert "t1" not in r.text and "t2secret" not in r.text  # nor a token_env that is no variable name
    assert not (path.parent / "secrets" / "semantic-embed_token").exists()


async def test_semantic_invalid_url_refused(make_web, login, post):
    state, client, path = await _open(make_web, login)
    before = path.read_bytes()
    r = await post(client, "/settings/semantic", {**FORM, "adv.embed_url": "nope"})
    assert r.status_code == 400 and path.read_bytes() == before
    field = r.text.split('data-field="embed_url"')[1].split("</div>")[0]
    assert 'aria-invalid="true"' in field and 'class="hint error"' in field and 'value="nope"' in field
    r = await post(client, "/settings/semantic", {**FORM, "adv.rerank_url": ""}, headers={"Accept-Language": "de"})
    field = r.text.split('data-field="rerank_url"')[1].split("</div>")[0]
    assert r.status_code == 400 and "Pflichtfeld" in field and path.read_bytes() == before


async def test_help_names_api_formats(make_web, login):
    state, client, _ = await _open(make_web, login)
    for language in ("de", "en"):
        page = (await client.get(f"/sources/search?open=settings-semantic", headers={"Accept-Language": language})).text
        for text in ("/v1/embeddings", "data[].embedding", "/v1/rerank", "relevance_score"):
            assert text in page, (language, text)
        lang = {"Accept-Language": language}
        page = (await client.get("/sources/search?open=settings-search_all", headers=lang)).text
        assert "memory_search_all" in page and "[semantic]" in page
    page = (await client.get(f"/sources/search?open=settings-semantic")).text
    assert "API key of the embedding server" in page  # a field's help is a catalog text, in the page's language
    lang = {"Accept-Language": "de"}
    page_de = (await client.get("/sources/search?open=settings-semantic", headers=lang)).text
    assert "API-Schlüssel des Embedding-Servers" in page_de and "Geht als <code>model</code>" in page_de
    assert "Sent as <code>model</code>" in page and "`model`" not in page  # its code marked as on every page
    assert '<a href="/sources">' in page  # the crumb


async def test_search_all_needs_semantic(make_web, login, post):
    state, client, path = await _open(make_web, login)
    before = path.read_bytes()
    r = await post(client, "/settings/search_all", {"adv.purpose": "Search every memory source."})
    assert r.status_code == 400 and "needs [semantic]" in r.text and path.read_bytes() == before
    state, client, path = await _open(make_web, login, TOML + SEMANTIC)
    r = await post(client, "/settings/search_all", {"adv.purpose": "Search all.", "adv.rerank_texts": "32"})
    assert r.status_code == 303 and r.headers["location"] == "/sources/search?saved=1#settings-search_all"
    assert _doc(path)["search_all"] == {"purpose": "Search all.", "rerank_texts": 32}
    r = await post(client, "/settings/search_all", {"adv.purpose": ""})  # empty: the default purpose
    assert r.status_code == 303 and _doc(path)["search_all"] == {}


async def test_remove_semantic_refused_while_search_all(make_web, login, post):
    state, client, path = await _open(make_web, login, TOML + SEMANTIC + SEARCH_ALL)
    before = path.read_bytes()
    r = await post(client, "/settings/semantic/delete", {}, headers={"Accept-Language": "de"})
    assert r.status_code == 400 and path.read_bytes() == before and "[search_all]" in r.text
    r = await post(client, "/settings/search_all/delete", {})
    assert r.status_code == 303 and "search_all" not in _doc(path)


async def test_unknown_section_is_404(make_web, login, post):
    state, client, _ = await _open(make_web, login)
    page = await client.get("/sources/search?open=settings-server")
    assert page.status_code == 200 and "data-open=" not in page.text  # [server] has no form
    assert (await post(client, "/settings/server", {})).status_code == 404


async def test_sources_page_links_settings(make_web, login):
    state, client, _ = await _open(make_web, login)
    page = (await client.get("/sources/search")).text
    for section in ("semantic", "search_all"):
        assert f'href="/sources/search?open=settings-{section}#settings-{section}"' in page
        assert (await client.get(f"/sources/search?open=settings-{section}")).status_code == 200


# --- plan 20: inline on the tab Search & server ---


async def test_semantic_form_opens_inline(make_web, login):
    state, client, _ = await _open(make_web, login)
    page = (await client.get("/sources/search?open=settings-semantic")).text
    assert 'action="/settings/semantic#' in page and 'action="/settings/search_all#' not in page
    assert 'href="/sources/search#settings-semantic">Cancel</a>' in page
    assert 'href="/sources/search?open=settings-search_all#settings-search_all"' in page


async def test_settings_saved_returns_to_search_tab(make_web, login, post):
    state, client, _ = await _open(make_web, login)
    r = await post(client, "/settings/semantic", FORM)
    assert r.status_code == 303 and r.headers["location"] == "/sources/search?saved=1#settings-semantic"


async def test_refused_settings_render_search_tab(make_web, login, post):
    state, client, path = await _open(make_web, login)
    before = path.read_bytes()
    r = await post(client, "/settings/semantic", {"embed_token_mode": "none", "rerank_token_mode": "none"})
    assert r.status_code == 400 and path.read_bytes() == before
    assert 'href="/sources/search" aria-current="page"' in r.text and 'action="/settings/semantic#' in r.text
    assert 'role="alert"' in r.text


async def test_old_settings_pages_are_gone(make_web, login):
    state, client, _ = await _open(make_web, login)
    assert (await client.get("/settings/semantic")).status_code == 405


async def test_settings_form_posts_to_its_card(make_web, login):
    state, client, _ = await _open(make_web, login)
    page = (await client.get("/sources/search?open=settings-semantic")).text
    assert 'action="/settings/semantic#settings-semantic"' in page
