"""The page "Sources" (view): the sources of the live state with their state, the connections, the file's own
settings, and above them what went wrong (the last error, the state's warnings, the notices)."""

import re
from datetime import UTC, datetime

from markupsafe import escape

from fakes import FakeSource
from pages import fold_of
from thalamus.core import lan
from thalamus.core.access import Rights
from thalamus.core.envelope import Trust
from thalamus.core.source import SourceStatus
from thalamus.core.userdb import User
from thalamus.interfaces.web.sources import ConnectionRow, connection_rows, source_rows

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
SPINE = '[wikis.team]\nweb_url = "https://g.x/a/team"\nforge = "forgejo"\n'
WITH_SPINE = 'include = ["spine.toml"]\n\n' + TOML


class Broken(FakeSource):
    """A source whose last check found errors."""

    async def status(self) -> SourceStatus:
        return SourceStatus("error", "check: 2 errors")


class Unreachable(FakeSource):
    """A source whose upstream has not answered since `since` (a test may set it)."""

    since = datetime(2026, 11, 20, 21, 12).astimezone(UTC)

    async def status(self) -> SourceStatus:
        return SourceStatus("unreachable", "ConnectError", self.since)


def _row(page: str, name: str, attr: str = "data-source") -> str:
    """The row of the source (or with `attr="data-connection"` the connection `kind.name`) `name` on the page: up to
    its form's fold, the next row or the end of its card."""
    end = r'(?=<details class="edit|<div class="row|</section>)'
    match = re.search(rf'<div class="row" {attr}="{name}"[^>]*>(.*?){end}', page, re.DOTALL)
    assert match, name
    return match.group(1)


def _chips(row: str) -> list[str]:
    """The texts of a row's chips, in order."""
    return re.findall(r'<span class="chip[^"]*"[^>]*>([^<]*)</span>', row)


async def test_lists_own_and_included_sources(make_web, login):
    state, client = await make_web(toml=WITH_SPINE, files={"spine.toml": SPINE})
    await login(client, state)
    rows = await source_rows(state.live)
    assert [(row.name, row.kind, row.active, row.reason) for row in rows] == [
        ("facts_wiki", "wiki", True, None),
        ("team", "wiki", True, None),
    ]
    own, team = rows
    assert own.origin is None and own.trust is Trust.CURATED and own.tools == ("facts_wiki_echo",)
    assert team.origin == state.live.current.config.include[0] and team.origin.name == "spine.toml"
    assert own.status == SourceStatus("ready") and own.purpose == "Facts." and not team.overridden
    page = (await client.get("/sources")).text
    assert _chips(_row(page, "facts_wiki")) == ["ready", "curated", "no token"]  # no origin: the own file
    assert "spine.toml" in _chips(_row(page, "team"))
    assert '<div class="t">facts_wiki<span' in _row(page, "facts_wiki")  # its name; "Edit" folds out below
    assert "<summary>Edit</summary>" in fold_of(page, "source-facts_wiki") and fold_of(page, "source-team")
    assert '<span class="sub">facts_wiki_echo</span>' in _row(page, "facts_wiki")
    german = (await client.get("/sources", headers={"Accept-Language": "de"})).text
    assert _chips(_row(german, "facts_wiki")) == ["bereit", "curated", "kein Token"]


async def test_state_and_detail_shown(make_web, login):
    builders = {kind: lambda name, section, app: Broken(name) for kind in ("wiki", "hindsight", "lightrag")}
    state, client = await make_web(builders=builders)
    await login(client, state)
    assert (await source_rows(state.live))[0].status == SourceStatus("error", "check: 2 errors")
    page = (await client.get("/sources")).text
    row = _row(page, "facts_wiki")
    assert '<span class="chip red" data-chip>error</span> <span class="hint" data-detail>check: 2 errors</span>' in row
    assert '<h3>Wiki</h3><span class="state" data-state>1 source · error (facts_wiki)</span>' in page  # its card's head


async def test_cards_fold_open_where_needed(make_web, login):
    builders = {kind: lambda name, section, app: Broken(name) for kind in ("wiki", "hindsight", "lightrag")}
    state, client = await make_web(builders=builders)
    await login(client, state)
    page = (await client.get("/sources")).text
    folds = re.findall(r'<section class="card" id="([^"]+)" data-card="[^"]+"><details class="fold"( open)?>', page)
    assert folds == [("sources-wiki", " open"), ("sources-hindsight", ""), ("sources-lightrag", "")]  # its error
    page = (await client.get("/sources/connections?open=new-connection-lightrag")).text
    folds = re.findall(r'<section class="card" id="([^"]+)" data-card="[^"]+"><details class="fold"( open)?>', page)
    assert folds == [("connections-wikis", ""), ("connections-hindsight", ""), ("connections-lightrag", " open")]
    page = (await client.get("/sources/search?open=settings-server")).text
    folds = re.findall(r'<section class="card" id="([^"]+)" data-card="[^"]+"><details class="fold"( open)?>', page)
    assert folds == [("settings-semantic", ""), ("settings-search_all", ""), ("settings-server", " open")]
    assert '<span class="state" data-state>127.0.0.1:' in page  # the server's state line, while folded


async def test_a_card_per_kind(make_web, login):
    gone = "\n[sources.gone]\nenabled = false\n"  # an override whose included source no file yields
    state, client = await make_web(toml=TOML + gone)
    await login(client, state)
    page = (await client.get("/sources", headers={"Accept-Language": "de"})).text
    cards = re.findall(r'<section class="card" id="(sources-[a-z]+)"', page)
    assert cards == ["sources-wiki", "sources-hindsight", "sources-lightrag", "sources-orphans"]
    assert '<h3>Wiki</h3><span class="state" data-state>1 Quelle</span>' in page
    assert '<h3>LightRAG</h3><span class="state" data-state>keine</span>' in page
    assert "Noch keine Hindsight-Quellen." in page  # an empty kind keeps its card and its form that adds one
    assert page.index('id="sources-orphans"') < page.index('data-source="gone"')
    page = (await client.get("/sources/connections")).text
    cards = re.findall(r'<section class="card" id="(connections-[a-z]+)"', page)
    assert cards == ["connections-wikis", "connections-hindsight", "connections-lightrag"]
    assert page.index('id="connections-wikis"') < page.index('data-connection="wikis.w"') < page.index(
        'id="connections-hindsight"'
    )
    assert '<h3>Wiki</h3><span class="state" data-state>1 connection</span>' in page
    assert "No Hindsight connections yet." in page


async def test_warnings_notices_and_last_error(make_web, login):
    ghost = '\n[sources.ghost]\nwiki = "nope"\npurpose = "Ghost."\n'
    state, client = await make_web(toml=TOML + ghost + '\n[sources.other]\nwiki = "w"\npurpose = "Other."\n')
    await login(client, state)
    page = (await client.get("/sources")).text
    assert "no connection [wikis.nope]" in page and "not applied" not in page
    assert "inactive" in _row(page, "ghost")
    config = state.instance.config_path
    config.write_text(TOML + ghost, encoding="utf-8")  # "other" goes, then "facts_wiki"
    assert await state.live.reload()
    config.write_text(TOML.replace("[sources.facts_wiki]", "[sources.facts]") + ghost, encoding="utf-8")
    assert await state.live.reload()
    config.write_text("[server\n", encoding="utf-8")
    assert not await state.live.reload()
    page = (await client.get("/sources")).text
    assert state.live.last_error and "The file has an error; the last good state stays" in page
    assert page.index("facts_wiki removed (own file)") < page.index("other removed (own file)")  # newest first
    assert "invalid TOML in " in page
    german = (await client.get("/sources", headers={"Accept-Language": "de"})).text
    assert "facts_wiki entfällt (eigene Datei)" in german
    assert "Ungültiges TOML in " in german  # the coded error in the page's language
    assert "no connection [wikis.nope]" in page  # the warnings of the last good state


async def test_notice_names_origin_and_users(make_web, login):
    state, client = await make_web(toml=WITH_SPINE, files={"spine.toml": SPINE})
    await login(client, state)
    state.db.save_user(User("anna", rights=Rights(read=("team",))))
    state.db.add_token("anna", "laptop", "claude_code", None)
    (state.instance.config_path.parent / "spine.toml").write_text("", encoding="utf-8")
    assert await state.live.reload()
    spine = f'<span title="{state.live.current.config.include[0]}">spine.toml</span>'
    english = (await client.get("/sources")).text
    assert f"team removed ({spine}), granted to anna</li>" in english
    german = (await client.get("/sources", headers={"Accept-Language": "de"})).text
    assert f"team entfällt ({spine}), freigegeben für anna</li>" in german


async def test_disabled_source_listed_inactive(make_web, login):
    old = '\n[sources.old]\nwiki = "w"\npurpose = "Old."\nenabled = false\n'
    toml = WITH_SPINE + "\n[sources.team]\nenabled = false\n" + old
    state, client = await make_web(toml=toml, files={"spine.toml": SPINE})
    await login(client, state)
    rows = {row.name: row for row in await source_rows(state.live)}
    assert list(rows) == ["facts_wiki", "old", "team"]
    old = rows["old"]
    assert (old.active, old.reason, old.kind, old.origin, old.overridden) == (False, "disabled", "wiki", None, False)
    team = rows["team"]
    assert (team.active, team.reason, team.kind, team.overridden) == (False, "disabled", "wiki", True)
    assert team.origin is not None and team.origin.name == "spine.toml" and team.tools == () and team.status is None
    page = (await client.get("/sources")).text
    assert "disabled" in _chips(_row(page, "team")) and "disabled" in _chips(_row(page, "old"))
    german = (await client.get("/sources", headers={"Accept-Language": "de"})).text
    assert "deaktiviert" in _chips(_row(german, "old")) and "kein Token" not in _row(german, "old")


async def test_overridden_source_marked(make_web, login):
    toml = WITH_SPINE + '\n[sources.team]\ntrust = "curated"\n'
    state, client = await make_web(toml=toml, files={"spine.toml": SPINE})
    await login(client, state)
    team = (await source_rows(state.live))[1]
    assert team.active and team.overridden and team.trust is Trust.CURATED
    assert "Override" in _chips(_row((await client.get("/sources")).text, "team"))


async def test_server_card(make_web, login):
    state, client = await make_web(toml=TOML.replace("port = 8700", "port = 8700\nmax_jobs = 25"))
    await login(client, state)
    page = (await client.get("/sources/search")).text
    server = _row(page, "server", "data-section")
    assert _chips(server)[:4] == ["127.0.0.1", "Port 8700", "Name thalamus", "log_queries off"]
    assert "max_jobs = 25" in server and "port = " not in server and "public_host" not in server
    german = (await client.get("/sources/search", headers={"Accept-Language": "de"})).text
    assert "log_queries aus" in _chips(_row(german, "server", "data-section"))
    for section in ("semantic", "search_all", "server"):
        assert f'<section class="card" id="settings-{section}"' in page
    card = page.split('id="settings-server"', 1)[1].split("</section>", 1)[0]
    assert 'data-entry="settings-server"' in card  # its form folds under it
    assert 'data-hint="clients"' not in page  # the file has no [clients]


async def test_clients_in_the_file_get_a_notice(make_web, login):
    """`thalamus app` passes [clients.*] over unread: the page says so, the start does not fail."""
    toml = TOML + '\n[clients.hermes]\ntoken_sha256 = "x"\nread = ["@all"]\n\n[clients.desktop]\nread = []\n'
    state, client = await make_web(toml=toml)
    await login(client, state)
    assert state.live.current.config.clients == {}
    server = _row((await client.get("/sources/search")).text, "server", "data-section")
    hint = "(used by thalamus serve only; the app's tokens are on Access)"
    assert f'<code>[clients]</code> hermes, desktop <span class="hint" data-hint="clients">{escape(hint)}</span>' in server
    german = (await client.get("/sources/search", headers={"Accept-Language": "de"})).text
    assert "gilt nur für thalamus serve; die Tokens der Oberfläche stehen unter Zugänge" in german


async def test_connection_token_never_shown(make_web, login):
    toml = (
        WITH_SPINE.replace('forge = "forgejo"\n', 'forge = "forgejo"\ntoken_file = "tok.txt"\n', 1)
        + '\n[hindsight.mini]\nurl = "http://h:8888"\ntoken_env = "MINI_TOKEN"\n'
    )
    spine = SPINE + 'token_file = "spine-tok.txt"\n'
    files = {"spine.toml": spine, "tok.txt": "s3cret", "spine-tok.txt": "t0psecret"}
    state, client = await make_web(toml=toml, files=files)
    await login(client, state)
    rows = connection_rows(state.live.current)
    assert [(row.kind, row.name) for row in rows] == [("wikis", "w"), ("hindsight", "mini"), ("wikis", "team")]
    wiki = {"address": "https://g.x/a/w", "forge": "Forgejo", "branch": "main"}
    assert rows[0] == ConnectionRow("wikis", "w", None, **wiki, description="", token="set")
    assert rows[1] == ConnectionRow("hindsight", "mini", None, "http://h:8888", "", "", "", "env:MINI_TOKEN")
    assert rows[2].token == "set" and rows[2].origin is not None and rows[2].origin.name == "spine.toml"
    page = (await client.get("/sources/connections")).text
    assert "s3cret" not in page and "t0psecret" not in page and "tok.txt" not in page
    assert "token from $MINI_TOKEN" in _chips(_row(page, "hindsight.mini", "data-connection"))
    assert ".git" not in _row(page, "wikis.team", "data-connection")


async def test_url_credentials_never_shown(make_web, login):
    semantic = '\n[semantic]\nbase_url = "https://someone:s3cr3tpw@emb.x/v1"\nmodel = "m"\n'
    state, client = await make_web(toml=TOML + semantic)
    await login(client, state)
    page = (await client.get("/sources/search")).text
    assert "base_url = https://emb.x/v1" in page and "s3cr3tpw" not in page and "someone" not in page
    semantic = _row(page, "semantic", "data-section")
    assert _chips(semantic) == [] and "<summary>Edit</summary>" in fold_of(page, "settings-semantic")


async def test_rows_use_chips(make_web, login):
    spine = SPINE + 'token_file = "spine-tok.txt"\n'
    toml = WITH_SPINE + '\n[sources.team]\npurpose = "Team."\n'
    state, client = await make_web(toml=toml, files={"spine.toml": spine, "spine-tok.txt": "t0psecret"})
    await login(client, state)
    rows = {row.name: row for row in await source_rows(state.live)}
    assert (rows["team"].token, rows["facts_wiki"].token) == ("connection", "none")
    page = (await client.get("/sources", headers={"Accept-Language": "de"})).text
    assert "<table" not in page
    team = _row(page, "team")
    assert _chips(team) == ["spine.toml", "Override", "bereit", "curated", "Token über Verbindung"]
    assert '<span class="chip" data-chip title="{}">spine.toml</span>'.format(rows["team"].origin) in team
    assert '<div class="row" data-source="team" id="source-team">' in page and "t0psecret" not in page


async def test_source_token_states(make_web, login, monkeypatch):
    own = '\n[sources.mine]\nwiki = "w"\npurpose = "Mine."\ntoken_file = "mine.txt"\n'
    env = '\n[sources.env]\nwiki = "w"\npurpose = "Env."\ntoken_env = "ENV_TOKEN"\n'
    monkeypatch.setenv("ENV_TOKEN", "e1")
    state, client = await make_web(toml=TOML + own + env, files={"mine.txt": "m1"})
    await login(client, state)
    rows = {row.name: row.token for row in await source_rows(state.live)}
    assert rows == {"facts_wiki": "none", "mine": "set", "env": "env:ENV_TOKEN"}
    page = (await client.get("/sources")).text
    assert "token set" in _chips(_row(page, "mine")) and "token from $ENV_TOKEN" in _chips(_row(page, "env"))


async def test_unreachable_chip(make_web, login, monkeypatch):
    builders = {kind: lambda name, section, app: Unreachable(name) for kind in ("wiki", "hindsight", "lightrag")}
    state, client = await make_web(builders=builders)
    await login(client, state)
    german = _row((await client.get("/sources", headers={"Accept-Language": "de"})).text, "facts_wiki")
    chip = '<span class="chip red" data-chip title="ConnectError">nicht erreichbar seit 20. November 2026, 21:12</span>'
    assert chip in german  # not today: with the date
    assert "bereit" not in german
    today = datetime.now().astimezone().replace(second=0, microsecond=0)
    monkeypatch.setattr(Unreachable, "since", today)  # today: the time alone
    english = _row((await client.get("/sources")).text, "facts_wiki")
    assert f"not reachable since {today:%H:%M}<" in english


class LocalNetwork(Unreachable):
    """Unreachable at a local address with a connect error, on macOS: the Local Network permission may block it."""

    async def status(self) -> SourceStatus:
        return SourceStatus("unreachable", "ConnectError", self.since, local_network=True)


async def test_local_network_hint(make_web, login):
    builders = {kind: lambda name, section, app: LocalNetwork(name) for kind in ("wiki", "hindsight", "lightrag")}
    state, client = await make_web(builders=builders)
    await login(client, state)
    german = _row((await client.get("/sources", headers={"Accept-Language": "de"})).text, "facts_wiki")
    assert "Lokales Netzwerk" in german and 'data-hint="local-network"' in german
    assert lan.interpreter() in german
    english = _row((await client.get("/sources")).text, "facts_wiki")
    assert "Local Network" in english
    plain = await make_web(builders={k: lambda n, s, a: Unreachable(n) for k in ("wiki", "hindsight", "lightrag")})
    await login(plain[1], plain[0])
    assert "local-network" not in _row((await plain[1].get("/sources")).text, "facts_wiki")


class Embedding(FakeSource):
    """A wiki whose background embedding is under way (`done` of `total`; total 0: not counted yet)."""

    progress = (1200, 7528)

    async def status(self) -> SourceStatus:
        return SourceStatus("ready", embedding=self.progress)


async def test_embedding_progress_chip(make_web, login):
    builders = {kind: lambda name, section, app: Embedding(name) for kind in ("wiki", "hindsight", "lightrag")}
    state, client = await make_web(builders=builders)
    await login(client, state)
    row = _row((await client.get("/sources")).text, "facts_wiki")
    assert "embedding 1200/7528" in _chips(row) and 'data-chip="embedding"' in row
    german = _row((await client.get("/sources", headers={"Accept-Language": "de"})).text, "facts_wiki")
    assert "Einbettung 1200/7528" in _chips(german)
    Embedding.progress = (0, 0)
    try:
        assert "embedding starts" in _chips(_row((await client.get("/sources")).text, "facts_wiki"))
    finally:
        Embedding.progress = (1200, 7528)


async def test_connection_row_shows_address_and_token_state(make_web, login):
    # A URL with userinfo is refused when the file loads; the page drops it anyway (test_url_credentials_never_shown).
    extra = 'forge = "gitlab"\nbranch = "wiki"\ndescription = "Team notes."\ntoken_file = "t.txt"'
    toml = TOML.replace('forge = "forgejo"', extra)
    state, client = await make_web(toml=toml, files={"t.txt": "tok-value"})
    await login(client, state)
    page = (await client.get("/sources/connections", headers={"Accept-Language": "de"})).text
    row = _row(page, "wikis.w", "data-connection")
    assert '<div class="d">https://g.x/a/w · Team notes.</div>' in row
    assert _chips(row) == ["GitLab", "wiki", "Token gesetzt"]  # no `key = value`
    assert '<div class="t">w<span' in row and "<summary>Ändern</summary>" in fold_of(page, "connection-wikis-w")
    assert "tok-value" not in row


async def test_page_and_cards_have_help(make_web, login):
    state, client = await make_web()
    await login(client, state)
    every = []
    for tab in ("/sources/connections", "/sources", "/sources/search"):
        main = (await client.get(tab)).text.split("<main", 1)[1]
        head, *cards = main.split('<section class="card"')
        assert '<div class="help plain" data-help>' in head and '<details class="more">' in head
        assert "Spine writes these wikis and banks (there: sinks)" in head  # Spine's word for them
        assert all("data-help" in card for card in cards)
        every.append((head, cards))
    assert [len(cards) for _, cards in every] == [3, 3, 3]  # a card per kind, as Spine's sinks
    # One help above the cards, its details under one "More": the page's, and on Connections and Sources what their
    # cards share, as Spine's "shared" help.
    assert all(head.count('<div class="help plain" data-help>') == 1 for head, _ in every)
    assert all(head.count('<details class="more">') == 1 for head, _ in every)
    (connections, _), (sources, _), _ = every
    assert "sources name it" in connections and "Each source gives the agents its tools" in sources


async def test_semantic_card_unset(make_web, login):
    state, client = await make_web()
    await login(client, state)
    page = (await client.get("/sources/search", headers={"Accept-Language": "de"})).text
    semantic = _row(page, "semantic", "data-section")
    assert _chips(semantic) == ["nicht eingerichtet"]
    assert "<summary>Einrichten</summary>" in fold_of(page, "settings-semantic")
    search_all = _row(page, "search_all", "data-section")
    assert _chips(search_all) == ["nicht eingerichtet"]
    assert "<summary>Einrichten</summary>" in fold_of(page, "settings-search_all")


# --- plan 20: the page in tabs, connections first ---

TABS = re.compile(r'<a href="(/sources[^"]*)"( aria-current="page")?>([^<]*)')


async def test_tabs_in_order_and_current(web, login):
    state, client = web
    await login(client, state)
    page = (await client.get("/sources", headers={"Accept-Language": "de"})).text
    bar = re.search(r'<div class="tabs".*?</div>', page, re.DOTALL).group(0)
    tabs = [(href, bool(current), text) for href, current, text in TABS.findall(bar)]
    assert tabs == [
        ("/sources/connections", False, "Verbindungen"),
        ("/sources", True, "Quellen"),
        ("/sources/search", False, "Suche &amp; Server"),
    ]


async def test_connections_tab_lists_connections_only(web, login):
    state, client = web
    await login(client, state)
    page = (await client.get("/sources/connections")).text
    assert 'data-connection="wikis.w"' in page and "data-source=" not in page and "data-section=" not in page
    assert 'href="/sources/connections" aria-current="page"' in page


async def test_sources_tab_lists_sources_only(web, login):
    state, client = web
    await login(client, state)
    page = (await client.get("/sources")).text
    assert 'data-source="facts_wiki"' in page and "data-connection=" not in page and "data-section=" not in page


async def test_search_tab_shows_settings_cards(web, login):
    state, client = web
    await login(client, state)
    page = (await client.get("/sources/search")).text
    for section in ("semantic", "search_all", "server"):
        assert f'data-section="{section}"' in page
    assert "data-source=" not in page and "data-connection=" not in page


async def test_sources_without_any_connection_redirects_to_connections(make_web, login):
    state, client = await make_web(toml="[server]\nport = 8700\n")
    await login(client, state)
    r = await client.get("/sources")
    assert r.status_code == 303 and r.headers["location"] == "/sources/connections"


async def test_attention_chip_on_sources_tab(make_web, login):
    def broken(name, section, app):
        return Broken(name, purpose="Facts.")

    state, client = await make_web(builders={"wiki": broken, "hindsight": broken, "lightrag": broken})
    await login(client, state)
    page = (await client.get("/sources/connections")).text
    tab = re.search(r'<a href="/sources">Sources(.*?)</a>', page, re.DOTALL)
    assert tab and 'class="chip red"' in tab.group(1)
    # Like Spine's: the chip names what is wrong and where; the general sentence is its title.
    chip = re.search(r'<span class="chip red" data-chip title="Needs attention">([^<]*)</span>', tab.group(1))
    names = sorted(row.name for row in state.live.current.sources.values())
    assert chip and chip.group(1) == f"error ({', '.join(names)})"
    assert 'class="chip red"' not in re.search(r'<a href="/sources/connections"[^>]*>(.*?)</a>', page).group(1)


async def test_tabs_stand_under_the_title_above_notes(make_web, login):
    """As in Spine's settings: the tab bar belongs to the page's head, a note like "saved" comes under it."""
    state, client = await make_web()
    await login(client, state)
    page = (await client.get("/sources?saved=1")).text
    assert page.index('class="tabs"') < page.index('role="status"')
