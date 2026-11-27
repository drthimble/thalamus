"""The page "Sources" (edit): the forms of own connections, own sources (with the generated "Advanced" part) and
overrides of included sources. A save writes the own file (comments kept, only after the probe), reloads the live
state and returns to the page; a refusal shows the form again with the inputs and the message, the file untouched.
A pasted token goes to secrets/ and is never shown again."""

import os
import re
import stat
import tomllib

from fakes import FakeSource
from markupsafe import escape

from thalamus.core.config import optional_secret
from thalamus.core.envelope import Trust
from thalamus.interfaces.web.sources_edit import _Pending, _Secret, _token
from thalamus.sources.lightrag.config import DEFAULT_PURPOSE as LIGHTRAG_PURPOSE
from thalamus.sources.wiki.config import CURATED_PURPOSE, NOTES_PURPOSE

TOML = """\
# The proxy's own file: a comment that every save keeps.
[server]
port = 8700

[wikis.w]
web_url = "https://g.x/a/w"
forge = "forgejo"

[hindsight.mini]
url = "http://h:8888"

[sources.facts_wiki]
wiki = "w"
purpose = "Facts."

[sources.hs]
hindsight = "mini"
bank = "knowledge"
purpose = "Memory."  # the purpose of hs
"""
SPINE = '[wikis.team]\nweb_url = "https://g.x/a/team"\nforge = "forgejo"\n'
WITH_SPINE = 'include = ["spine.toml"]\n\n' + TOML
NEW_WIKI = {
    "new": "1",
    "name": "team2",
    "web_url": "https://g.x/a/team2",
    "forge": "forgejo",
    "branch": "",
    "description": "",
    "token_mode": "none",
}
HS = {"connection": "mini", "bank": "knowledge", "purpose": "Memory.", "trust": "", "enabled": "true"}


def _builders():
    """Fake builders that take the section's trust (else curated) and purpose, as the real ones do."""

    def build(name, section, app):
        trust = Trust(section.get("trust", "curated"))
        return FakeSource(name, trust=trust, purpose=section.get("purpose", "Default."))

    return {"wiki": build, "hindsight": build, "lightrag": build}


def _doc(state) -> dict:
    return tomllib.loads(state.instance.config_path.read_text(encoding="utf-8"))


async def _open(make_web, login, toml=TOML, **kwargs):
    kwargs.setdefault("builders", _builders())
    state, client = await make_web(toml=toml, **kwargs)
    await login(client, state)
    return state, client, state.instance.config_path


async def test_create_connection_and_source(make_web, login, post):
    state, client, _ = await _open(make_web, login)
    form = await client.get("/sources/connections?add=wikis")
    assert form.status_code == 200 and 'name="web_url"' in form.text
    assert 'action="/sources/connection/wikis/new#' in form.text
    assert '<option value="forgejo" selected>Forgejo</option><option value="gitlab">GitLab</option>' in form.text
    r = await post(client, "/sources/connection/wikis/new", NEW_WIKI)
    assert r.status_code == 303 and r.headers["location"] == "/sources/connections?saved=1#connection-wikis-team2"
    page = await client.get("/sources?add=wiki")
    assert page.status_code == 200 and '<option value="team2"' in page.text and 'name="adv.pull_ttl"' in page.text
    source = {"new": "1", "kind": "wiki", "name": "team2_wiki", "connection": "team2", "purpose": "Team wiki."}
    r = await post(client, "/sources/source/new", {**source, "trust": "", "enabled": "true", "mode": "read"})
    assert r.status_code == 303 and r.headers["location"] == "/sources?saved=1#source-team2_wiki"
    doc = _doc(state)
    team2 = {"web_url": "https://g.x/a/team2", "forge": "forgejo"}
    assert doc["wikis"]["team2"] == team2
    assert doc["sources"]["team2_wiki"] == {"wiki": "team2", "purpose": "Team wiki."}
    assert "team2_wiki" in state.live.current.sources
    page = (await client.get("/sources?saved=1")).text
    assert "Saved and applied" in page and 'id="source-team2_wiki"' in page
    assert 'id="connection-wikis-team2"' in (await client.get("/sources/connections")).text


async def test_source_purpose_default(make_web, login, post):
    state, client, _ = await _open(make_web, login, toml=TOML + '\n[lightrag.books]\nurl = "http://rag:9621"\n')
    form = (await client.get("/sources?add=wiki")).text
    assert f'placeholder="{escape(CURATED_PURPOSE)}"' in form  # the default for the default trust
    form = (await client.get("/sources?add=lightrag")).text
    assert f'placeholder="{escape(LIGHTRAG_PURPOSE)}"' in form
    base = {"connection": "w", "trust": "unverified", "enabled": "true", "mode": "read"}
    r = await post(client, "/sources/source/facts_wiki", {**base, "purpose": ""})  # empty: the default
    assert r.status_code == 303 and "purpose" not in _doc(state)["sources"]["facts_wiki"]
    form = (await client.get("/sources?open=source-facts_wiki")).text
    assert f'placeholder="{escape(NOTES_PURPOSE)}"' in form  # the default for its trust
    r = await post(client, "/sources/source/facts_wiki", {**base, "purpose": NOTES_PURPOSE})  # equal: left out
    assert r.status_code == 303 and "purpose" not in _doc(state)["sources"]["facts_wiki"]
    r = await post(client, "/sources/source/facts_wiki", {**base, "purpose": CURATED_PURPOSE})  # another trust's
    assert r.status_code == 303 and _doc(state)["sources"]["facts_wiki"]["purpose"] == CURATED_PURPOSE


async def test_comment_in_file_survives_save(make_web, login, post):
    state, client, path = await _open(make_web, login)
    r = await post(client, "/sources/source/hs", {**HS, "trust": "selected"})
    assert r.status_code == 303
    text = path.read_text(encoding="utf-8")
    assert "# The proxy's own file: a comment that every save keeps." in text
    assert 'purpose = "Memory."  # the purpose of hs' in text and _doc(state)["sources"]["hs"]["trust"] == "selected"
    assert state.live.current.sources["hs"].trust is Trust.SELECTED


async def test_invalid_value_shows_error_and_writes_nothing(make_web, login, post):
    state, client, path = await _open(make_web, login)
    before = path.read_bytes()
    r = await post(client, "/sources/source/hs", {**HS, "adv.timeout": "abc"})
    assert r.status_code == 400 and "timeout" in r.text and 'value="abc"' in r.text and path.read_bytes() == before
    assert 'aria-invalid="true"' in r.text and "expected a duration" in r.text


async def test_probe_refusal_shows_message_and_inputs(make_web, login, post):
    state, client, path = await _open(make_web, login)
    before = path.read_bytes()
    r = await post(client, "/sources/connection/wikis/new", {**NEW_WIKI, "web_url": "https://g.x/only-owner"})
    assert r.status_code == 400 and path.read_bytes() == before
    assert "web_url must be the repository" in r.text and 'value="https://g.x/only-owner"' in r.text
    assert "errors.pydantic.dev" not in r.text
    r = await post(client, "/sources/connection/wikis/new", {**NEW_WIKI, "name": "Team"})
    assert r.status_code == 400 and 'aria-invalid="true"' in r.text and path.read_bytes() == before
    german = await post(
        client, "/sources/connection/wikis/new", {**NEW_WIKI, "name": "Team"}, headers={"Accept-Language": "de"}
    )
    assert "Wähle einen Namen" in german.text  # a refusal speaks the request's language
    r = await post(client, "/sources/connection/wikis/new", {**NEW_WIKI, "name": "w"})
    assert r.status_code == 400 and "already" in r.text and path.read_bytes() == before


async def test_valid_but_harsh_value_is_written(make_web, login, post):
    state, client, path = await _open(make_web, login)
    r = await post(client, "/sources/source/hs", {**HS, "adv.timeout": "1s", "adv.explore.timeout": "90s"})
    assert r.status_code == 303 and r.headers["location"] == "/sources?saved=1#source-hs"
    hs = _doc(state)["sources"]["hs"]
    assert hs["timeout"] == "1s" and "explore" not in hs  # 90s is the default: no key


async def test_pasted_token_goes_to_secrets(make_web, login, post):
    state, client, path = await _open(make_web, login)
    pasted = {"token_mode": "paste", "token_value": "tok-xyz"}
    r = await post(client, "/sources/connection/wikis/new", {**NEW_WIKI, **pasted})
    assert r.status_code == 303 and "tok-xyz" not in r.text
    secret = path.parent / "secrets" / "wikis-team2-token"
    assert secret.read_text(encoding="ascii") == "tok-xyz"
    if os.name != "nt":
        assert stat.S_IMODE(secret.stat().st_mode) == 0o600
    assert _doc(state)["wikis"]["team2"]["token_file"] == "secrets/wikis-team2-token"
    form = (await client.get("/sources/connections?open=connection-wikis-team2")).text
    page = (await client.get("/sources")).text
    assert "tok-xyz" not in form and "tok-xyz" not in page and 'value="keep" selected' in form
    # A refused form with a pasted token never shows it again either.
    pasted = {"token_mode": "paste", "token_value": "tok-abc", "adv.timeout": "x"}
    r = await post(client, "/sources/source/hs", {**HS, **pasted})
    assert r.status_code == 400 and "tok-abc" not in r.text


async def test_token_from_environment_and_none(make_web, login, post):
    state, client, path = await _open(make_web, login)
    r = await post(client, "/sources/source/hs", {**HS, "token_mode": "env", "token_env": "HS_TOKEN"})
    assert r.status_code == 303 and _doc(state)["sources"]["hs"]["token_env"] == "HS_TOKEN"
    before = path.read_bytes()
    r = await post(client, "/sources/source/hs", {**HS, "token_mode": "env", "token_env": "not a name!"})
    assert r.status_code == 400 and "not a name!" not in r.text and path.read_bytes() == before
    r = await post(client, "/sources/source/hs", {**HS, "token_mode": "keep"})
    assert r.status_code == 303 and _doc(state)["sources"]["hs"]["token_env"] == "HS_TOKEN"
    r = await post(client, "/sources/source/hs", {**HS, "token_mode": "none"})
    assert r.status_code == 303 and "token_env" not in _doc(state)["sources"]["hs"]


async def test_token_pasted_again_takes_effect_at_once(make_web, login, post):
    built: list[str] = []
    read: list[str | None] = []

    def build(name, section, app):
        built.append(name)
        read.append(optional_secret(section, "token", f"source {name!r}"))
        return FakeSource(name, purpose=section.get("purpose", "Default."))

    builders = {"wiki": build, "hindsight": build, "lightrag": build}
    state, client, path = await _open(make_web, login, builders=builders)
    first = await post(client, "/sources/source/hs", {**HS, "token_mode": "paste", "token_value": "tok-first"})
    assert first.status_code == 303
    before = len(built)
    # same length: only the stamp tells them apart
    again = await post(client, "/sources/source/hs", {**HS, "token_mode": "paste", "token_value": "tok-again"})
    assert again.status_code == 303
    assert read[-1] == "tok-again"
    assert built[before:] == ["hs"]  # the second paste rebuilds only the source that reads the token


async def test_override_included_source(make_web, login, post):
    state, client, path = await _open(make_web, login, toml=WITH_SPINE, files={"spine.toml": SPINE})
    spine = (path.parent / "spine.toml").read_bytes()
    default = state.live.current.sources["team"].purpose
    form = await client.get("/sources?open=source-team")
    assert form.status_code == 200 and "as included: conversational" in form.text
    data = {"trust": "curated", "purpose": default, "enabled": "true", "token_mode": "none"}
    r = await post(client, "/sources/override/team", data)
    assert r.status_code == 303 and r.headers["location"] == "/sources?saved=1#source-team"
    assert _doc(state)["sources"]["team"] == {"trust": "curated"}  # the default purpose is left out
    assert (path.parent / "spine.toml").read_bytes() == spine
    assert state.live.current.sources["team"].trust is Trust.CURATED


async def test_disable_and_reenable_included_source(make_web, login, post):
    state, client, path = await _open(make_web, login, toml=WITH_SPINE, files={"spine.toml": SPINE})
    data = {"trust": "", "purpose": "", "token_mode": "none"}
    r = await post(client, "/sources/override/team", {**data, "enabled": "false"})
    assert r.status_code == 303 and _doc(state)["sources"]["team"] == {"enabled": False}
    assert "team" not in state.live.current.sources
    assert (await client.get("/sources?open=source-team")).status_code == 200  # disabled, still editable
    r = await post(client, "/sources/override/team", {**data, "enabled": "true"})
    assert r.status_code == 303 and "team" not in _doc(state)["sources"]  # an empty override is gone
    assert "team" in state.live.current.sources


async def test_delete_override_returns_to_the_included_source(make_web, login, post):
    toml = WITH_SPINE + '\n[sources.team]\ntrust = "curated"\nenabled = false\n'
    state, client, path = await _open(make_web, login, toml=toml, files={"spine.toml": SPINE})
    spine = (path.parent / "spine.toml").read_bytes()
    assert "team" not in state.live.current.sources
    form = (await client.get("/sources?open=source-team")).text
    assert 'action="/sources/override/team/delete#source-team"' in form
    r = await post(client, "/sources/override/team/delete")
    assert r.status_code == 303 and r.headers["location"] == "/sources?saved=1"
    assert "team" not in _doc(state)["sources"] and (path.parent / "spine.toml").read_bytes() == spine
    assert state.live.current.sources["team"].trust is Trust.CONVERSATIONAL  # the included trust again
    form = (await client.get("/sources?open=source-team")).text
    assert "/sources/override/team/delete" not in form  # nothing left to delete


async def test_delete_override_refused_when_the_name_became_an_own_source(make_web, login, post):
    toml = WITH_SPINE + '\n[sources.team]\ntrust = "curated"\n'
    state, client, path = await _open(make_web, login, toml=toml, files={"spine.toml": SPINE})
    # changed behind the page's back: now an own source of that name
    path.write_text(WITH_SPINE + '\n[sources.team]\nwiki = "w"\npurpose = "Own."\n', encoding="utf-8")
    before = path.read_bytes()
    r = await post(client, "/sources/override/team/delete")
    assert r.status_code == 400 and "The file has changed" in r.text and path.read_bytes() == before


async def test_reset_advanced_field_removes_key(make_web, login, post):
    toml = TOML + 'timeout = "5s"\n\n[sources.hs.explore]\ntimeout = "30s"\n'
    state, client, path = await _open(make_web, login, toml=toml)
    form = (await client.get("/sources?open=source-hs")).text
    assert 'name="reset" value="explore.timeout"' in form and 'value="30s"' in form and "Default: 1m" in form
    r = await post(client, "/sources/source/hs", {"reset": "explore.timeout"})
    assert r.status_code == 303 and r.headers["location"] == "/sources?saved=1&open=source-hs#advanced"
    hs = _doc(state)["sources"]["hs"]
    assert "explore" not in hs and hs["timeout"] == "5s" and hs["purpose"] == "Memory."
    r = await post(client, "/sources/source/hs", {"reset": "purpose"})
    assert r.status_code == 400


async def test_delete_own_source(make_web, login, post):
    state, client, path = await _open(make_web, login)
    r = await post(client, "/sources/source/facts_wiki/delete")
    assert r.status_code == 303 and r.headers["location"] == "/sources?saved=1"
    assert "facts_wiki" not in _doc(state)["sources"] and "facts_wiki" not in state.live.current.sources
    gone = await client.get("/sources?open=source-facts_wiki")
    assert gone.status_code == 200 and "data-open=" not in gone.text  # a deleted entry opens nothing


async def test_delete_connection(make_web, login, post):
    state, client, path = await _open(make_web, login)
    before = path.read_bytes()
    r = await post(client, "/sources/connection/hindsight/mini/delete")
    assert r.status_code == 400 and "still use this connection: hs" in r.text and path.read_bytes() == before
    await post(client, "/sources/source/hs/delete")
    r = await post(client, "/sources/connection/hindsight/mini/delete")
    assert r.status_code == 303 and "mini" not in _doc(state).get("hindsight", {})


async def test_delete_connection_an_included_bank_uses(make_web, login, post):
    sink = '[sinks.team_memory]\nprovider = "hindsight"\nhindsight = "mini"\nbank = "team"\n'
    state, client, path = await _open(make_web, login, toml=WITH_SPINE, files={"spine.toml": SPINE + sink})
    await post(client, "/sources/source/hs/delete")
    assert state.live.current.specs["team_memory"].origin is not None  # resolved through the own [hindsight.mini]
    before = path.read_bytes()
    r = await post(client, "/sources/connection/hindsight/mini/delete")
    assert r.status_code == 400 and "still use this connection: team_memory" in r.text and path.read_bytes() == before


async def test_delete_connection_an_included_file_also_defines(make_web, login, post):
    spine = SPINE + '[hindsight.mini]\nurl = "http://spine:8888"\n'
    spine += '[sinks.team_memory]\nprovider = "hindsight"\nhindsight = "mini"\nbank = "team"\n'
    state, client, _ = await _open(make_web, login, toml=WITH_SPINE, files={"spine.toml": spine})
    await post(client, "/sources/source/hs/delete")
    r = await post(client, "/sources/connection/hindsight/mini/delete")  # the bank falls back on the included one
    assert r.status_code == 303 and "team_memory" in state.live.current.sources


async def test_save_that_fails_reload_shows_last_error(make_web, login, post, monkeypatch):
    monkeypatch.delenv("UNSET_VAR", raising=False)

    def build(name, section, app):  # reads the token as the real builders do
        optional_secret(section, "token", f"source {name!r}")
        return FakeSource(name, purpose=section.get("purpose", "Default."))

    builders = {"wiki": build, "hindsight": build, "lightrag": build}
    state, client, path = await _open(make_web, login, builders=builders)
    data = {"connection": "w", "purpose": "Facts.", "trust": "", "enabled": "true", "mode": "pr_only"}
    r = await post(client, "/sources/source/facts_wiki", {**data, "token_mode": "env", "token_env": "UNSET_VAR"})
    assert r.status_code == 303 and _doc(state)["sources"]["facts_wiki"]["mode"] == "pr_only"
    assert state.live.last_error and "UNSET_VAR" in state.live.last_error
    page = (await client.get(r.headers["location"])).text
    assert "Saved, but not applied" in page and "UNSET_VAR" in page


async def test_post_without_session_changes_nothing(make_web, post):
    state, client = await make_web(toml=TOML)
    path = state.instance.config_path
    before = path.read_bytes()
    r = await post(client, "/sources/source/hs", {**HS, "trust": "curated"})
    assert r.status_code == 401 and path.read_bytes() == before
    r = await post(client, "/sources/source/hs/delete")
    assert r.status_code == 401 and path.read_bytes() == before


async def test_source_form_shows_advanced_part_and_links(make_web, login):
    state, client, _ = await _open(make_web, login, toml=WITH_SPINE, files={"spine.toml": SPINE})
    form = (await client.get("/sources?open=source-hs")).text
    assert '<select name="adv.explore.prefer_observations"' in form and "Default: true" in form
    assert 'placeholder="1m"' in form and "Time limit of a reflect." in form and "Default (conversational)" in form
    assert 'action="/sources/source/hs/delete#' in form
    german = (await client.get("/sources?open=source-hs", headers={"Accept-Language": "de"})).text
    assert "Erweitert" in german and "Vorgabe: 1m" in german
    page = (await client.get("/sources")).text
    assert 'href="/sources?open=source-hs#source-hs"' in page and 'href="/sources?open=source-team#source-team"' in page
    page = (await client.get("/sources/connections")).text
    assert 'href="/sources/connections?open=connection-hindsight-mini#connection-hindsight-mini"' in page
    assert '<option value="wikis">Wiki</option>' in page
    assert "open=connection-wikis-team" not in page  # an included connection has no form


async def test_override_shows_inherited_purpose_as_placeholder(make_web, login, post):
    state, client, path = await _open(make_web, login, toml=WITH_SPINE, files={"spine.toml": SPINE})
    inherited = state.live.current.sources["team"].purpose
    form = (await client.get("/sources?open=source-team")).text
    assert f'placeholder="{escape(inherited)}" aria-describedby="purpose-help"></textarea>' in form  # empty field
    assert "as included: conversational" in form
    r = await post(client, "/sources/override/team", {"trust": "", "purpose": "", "enabled": "", "token_mode": "none"})
    assert r.status_code == 303 and "team" not in _doc(state)["sources"]


async def test_override_token_via_connection(make_web, login):
    spine = SPINE + 'token_file = "spine-tok.txt"\n'
    files = {"spine.toml": spine, "spine-tok.txt": "t0psecret"}
    state, client, _ = await _open(make_web, login, toml=WITH_SPINE, files=files)
    form = (await client.get("/sources?open=source-team")).text
    assert "Token: set through the connection" in form and "Token: not set" not in form and "t0psecret" not in form
    german = (await client.get("/sources?open=source-team", headers={"Accept-Language": "de"})).text
    assert "über die Verbindung gesetzt" in german and "nicht gesetzt" not in german


async def test_override_enabled_inherit_option(make_web, login, post):
    state, client, _ = await _open(make_web, login, toml=WITH_SPINE, files={"spine.toml": SPINE})
    form = (await client.get("/sources?open=source-team")).text
    select = '<select name="enabled" aria-describedby="enabled-help">'
    assert select + '<option value="" selected>as included: yes</option>' in form
    data = {"trust": "curated", "purpose": "", "token_mode": "none"}
    r = await post(client, "/sources/override/team", {**data, "enabled": ""})
    assert r.status_code == 303 and _doc(state)["sources"]["team"] == {"trust": "curated"}
    r = await post(client, "/sources/override/team", {**data, "enabled": "true"})
    assert r.status_code == 303 and _doc(state)["sources"]["team"] == {"trust": "curated"}  # true is the default
    r = await post(client, "/sources/override/team", {**data, "enabled": "false"})
    assert r.status_code == 303 and _doc(state)["sources"]["team"] == {"trust": "curated", "enabled": False}
    form = (await client.get("/sources?open=source-team")).text
    assert '<option value="false" selected>' in form


async def test_token_texts(make_web, login):
    state, client, _ = await _open(make_web, login)
    german = (await client.get("/sources?open=source-hs", headers={"Accept-Language": "de"})).text
    assert ">Lokales Token</option>" in german and ">Aus Umgebungsvariable (Server)</option>" in german
    assert "Für die App auf diesem Rechner." in german and "eine Änderung braucht einen Neustart." in german
    assert "Ohne eigenes Token nimmt die Quelle das ihrer Verbindung." in german
    english = (await client.get("/sources?open=source-hs")).text
    assert ">Local token</option>" in english and ">From an environment variable (server)</option>" in english
    de = {"Accept-Language": "de"}
    connection = (await client.get("/sources/connections?open=connection-hindsight-mini", headers=de)).text
    assert "Für die App auf diesem Rechner." in connection and "Ohne eigenes Token" not in connection


def test_token_prefix_writes_own_file():
    pending = _Pending()
    form = {"embed_token_mode": "paste", "embed_token_value": "tok-embed", "token_mode": "none"}
    token = _token(form, {}, "semantic", "", pending, prefix="embed_")
    assert token == {"embed_token_file": "secrets/semantic-embed_token"}
    assert pending.secrets == [_Secret("semantic-embed_token", "tok-embed")]
    assert _token({"token_mode": "paste", "token_value": "t"}, {}, "sources", "hs", pending) == {
        "token_file": "secrets/sources-hs-token"
    }
    keep = {"embed_token_mode": "keep"}
    current = {"embed_token_env": "EMBED", "token_env": "OTHER"}
    assert _token(keep, current, "semantic", "", _Pending(), prefix="embed_") == {"embed_token_env": "EMBED"}


FORM_HELP = {  # a form's address -> the core fields that have a help line under them
    "/sources/connections?add=wikis": ["web_url", "forge", "branch", "description"],
    "/sources/connections?add=hindsight": ["url"],
    "/sources/connections?add=lightrag": ["url"],
    "/sources?add=wiki": ["connection", "trust", "enabled", "mode", "purpose"],
    "/sources?add=hindsight": ["connection", "bank", "trust", "enabled", "purpose"],
    "/sources?add=lightrag": ["connection", "workspace", "trust", "enabled", "purpose"],
    "/sources?open=source-team": ["trust", "enabled", "purpose"],
}


async def test_every_core_field_has_its_help_line(make_web, login):
    toml = WITH_SPINE + '\n[lightrag.books]\nurl = "http://l:9621"\n'
    state, client, _ = await _open(make_web, login, toml=toml, files={"spine.toml": SPINE})
    for lang in ("en", "de"):
        for address, keys in FORM_HELP.items():
            page = (await client.get(address, headers={"Accept-Language": lang})).text
            for key in keys:
                field = re.search(rf'name="{key}"[^>]*aria-describedby="([^"]*)"', page)
                assert field and f"{key}-help" in field.group(1).split(), (lang, address, key)
                line = re.search(rf'<span class="hint wide" id="{key}-help">([^<]+)</span>', page)
                assert line and line.group(1).strip(), (lang, address, key)
    page = (await client.get("/sources/connections?add=lightrag", headers={"Accept-Language": "de"})).text
    assert "Die Adresse des Servers mit Port, z. B. http://localhost:9621." in page


async def test_own_source_token_via_connection(make_web, login):
    toml = TOML.replace('forge = "forgejo"\n', 'forge = "forgejo"\ntoken_file = "tok.txt"\n', 1)
    state, client, _ = await _open(make_web, login, toml=toml, files={"tok.txt": "t0psecret"})
    form = (await client.get("/sources?open=source-facts_wiki")).text
    assert "Token: set through the connection" in form and "Token: not set" not in form and "t0psecret" not in form
    german = (await client.get("/sources?open=source-facts_wiki", headers={"Accept-Language": "de"})).text
    assert "Token: über die Verbindung gesetzt" in german
    assert "Token: not set" in (await client.get("/sources?open=source-hs")).text  # its connection has none


# --- plan 20: one form, inline, with "Cancel" ---

POST_FORMS = re.compile(r'<form[^>]* method="post" action="(/sources/(?:connection|source|override)/[^"#]*)[^"]*"')


def _post_forms(page: str) -> list[str]:
    """The addresses of the page's save forms (not "Remove", not "Check")."""
    return [action for action in POST_FORMS.findall(page) if not action.endswith("/delete")]


async def test_add_connection_opens_form_inline(make_web, login):
    state, client, _ = await _open(make_web, login)
    page = (await client.get("/sources/connections?add=hindsight")).text
    assert _post_forms(page) == ["/sources/connection/hindsight/new"]
    assert 'href="/sources/connections#new-connection">Cancel</a>' in page
    assert '<select name="add">' in page and 'action="/sources/connections#new-connection"' in page


async def test_edit_connection_opens_under_its_row(make_web, login):
    state, client, _ = await _open(make_web, login)
    page = (await client.get("/sources/connections?open=connection-hindsight-mini")).text
    assert _post_forms(page) == ["/sources/connection/hindsight/mini"]
    assert page.index('data-connection="hindsight.mini"') < page.index('action="/sources/connection/hindsight/mini#')
    assert 'action="/sources/connection/hindsight/mini/delete#' in page
    assert 'href="/sources/connections#connection-hindsight-mini">Cancel</a>' in page


async def test_edit_links_in_rows(make_web, login):
    state, client, _ = await _open(make_web, login, toml=WITH_SPINE, files={"spine.toml": SPINE})
    page = (await client.get("/sources")).text
    assert 'href="/sources?open=source-hs#source-hs"' in page and 'href="/sources?open=source-team#source-team"' in page
    assert _post_forms(page) == []
    page = (await client.get("/sources/connections")).text
    assert 'href="/sources/connections?open=connection-hindsight-mini#connection-hindsight-mini"' in page
    assert "open=connection-wikis-team" not in page  # an included connection has no form


async def test_open_unknown_entry_shows_tab(make_web, login):
    state, client, _ = await _open(make_web, login)
    for address in ("/sources?open=source-nope", "/sources?add=nope", "/sources/connections?open=connection-wikis-x"):
        r = await client.get(address)
        assert r.status_code == 200 and _post_forms(r.text) == [], address


async def test_refused_new_source_renders_tab_with_open_form(make_web, login, post):
    state, client, path = await _open(make_web, login)
    before = path.read_bytes()
    source = {
        "new": "1", "kind": "wiki", "name": "", "connection": "w", "purpose": "P.", "trust": "", "enabled": "true"
    }
    r = await post(client, "/sources/source/new", source)
    assert r.status_code == 400 and path.read_bytes() == before
    assert _post_forms(r.text) == ["/sources/source/new"] and 'role="alert"' in r.text
    assert 'href="/sources" aria-current="page"' in r.text  # the tab Sources


async def test_saved_connection_returns_to_connections_tab(make_web, login, post):
    state, client, _ = await _open(make_web, login)
    r = await post(client, "/sources/connection/wikis/new", NEW_WIKI)
    assert r.status_code == 303 and r.headers["location"] == "/sources/connections?saved=1#connection-wikis-team2"


async def test_source_without_connection_points_to_connections(make_web, login):
    state, client, _ = await _open(make_web, login)
    page = (await client.get("/sources?add=lightrag")).text
    assert 'href="/sources/connections?add=lightrag#new-connection"' in page and 'name="purpose"' not in page


async def test_old_form_pages_are_gone(make_web, login):
    state, client, _ = await _open(make_web, login)
    for address in ("/sources/source/facts_wiki", "/sources/connection/new?kind=wikis", "/sources/override/team"):
        assert (await client.get(address)).status_code in (404, 405), address


async def test_select_shows_the_open_kind(make_web, login):
    state, client, _ = await _open(make_web, login)
    assert '<option value="lightrag" selected>' in (await client.get("/sources/connections?add=lightrag")).text


async def test_refused_form_posts_to_its_place(make_web, login, post):
    """A refused POST answers with the whole tab: the form's action carries its anchor, so the browser shows the form
    and its message, not the top of a long list."""
    state, client, _ = await _open(make_web, login)
    source = {
        "new": "1", "kind": "wiki", "name": "", "connection": "w", "purpose": "P.", "trust": "", "enabled": "true"
    }
    r = await post(client, "/sources/source/new", source)
    assert 'action="/sources/source/new#new-source"' in r.text
    assert '<button class="btn primary" type="submit">Save</button>' in r.text  # a new entry is saved, as in Spine
    page = (await client.get("/sources?open=source-hs")).text
    assert 'action="/sources/source/hs#source-hs"' in page and 'action="/sources/source/hs/delete#source-hs"' in page
    page = (await client.get("/sources/connections?open=connection-hindsight-mini")).text
    assert 'action="/sources/connection/hindsight/mini#connection-hindsight-mini"' in page
