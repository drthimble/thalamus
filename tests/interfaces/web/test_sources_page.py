"""The page "Sources" (view): the sources of the live state with their state, the connections, the file's own
settings, and above them what went wrong (the last error, the state's warnings, the notices)."""

import re

from fakes import FakeSource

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
repo_url = "https://g.x/a/w.git"
forge = "forgejo"

[sources.facts_wiki]
wiki = "w"
purpose = "Facts."
"""
SPINE = '[wikis.team]\nweb_url = "https://g.x/a/team"\nrepo_url = "https://g.x/a/team.git"\nforge = "forgejo"\n'
WITH_SPINE = 'include = ["spine.toml"]\n\n' + TOML


class Broken(FakeSource):
    """A source whose last check found errors."""

    async def status(self) -> SourceStatus:
        return SourceStatus("error", "check: 2 errors")


def _row(page: str, name: str) -> str:
    """The table row of the source `name` on the page."""
    match = re.search(rf'<tr data-source="{name}"[^>]*>(.*?)</tr>', page, re.DOTALL)
    assert match, name
    return match.group(1)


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
    assert "own file" in _row(page, "facts_wiki") and "spine.toml" in _row(page, "team")
    assert "facts_wiki_echo" in _row(page, "facts_wiki") and "curated" in _row(page, "facts_wiki")
    german = (await client.get("/sources", headers={"Accept-Language": "de"})).text
    assert "eigene Datei" in _row(german, "facts_wiki") and "bereit" in _row(german, "facts_wiki")


async def test_state_and_detail_shown(make_web, login):
    builders = {kind: lambda name, section, app: Broken(name) for kind in ("wiki", "hindsight", "lightrag")}
    state, client = await make_web(builders=builders)
    await login(client, state)
    assert (await source_rows(state.live))[0].status == SourceStatus("error", "check: 2 errors")
    row = _row((await client.get("/sources")).text, "facts_wiki")
    assert "check: 2 errors" in row and '<span class="chip red" data-chip>error</span>' in row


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
    german = (await client.get("/sources", headers={"Accept-Language": "de"})).text
    assert "facts_wiki entfällt (eigene Datei)" in german
    assert "no connection [wikis.nope]" in page  # the warnings of the last good state


async def test_notice_names_origin_and_users(make_web, login):
    state, client = await make_web(toml=WITH_SPINE, files={"spine.toml": SPINE})
    await login(client, state)
    state.db.save_user(User("anna", rights=Rights(read=("team",))))
    state.db.add_token("anna", "laptop", "claude_code", None)
    (state.instance.config_path.parent / "spine.toml").write_text("", encoding="utf-8")
    assert await state.live.reload()
    spine = '<span title="{}">spine.toml</span>'.format(state.live.current.config.include[0])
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
    assert "disabled" in _row(page, "team") and "disabled" in _row(page, "old")


async def test_overridden_source_marked(make_web, login):
    toml = WITH_SPINE + '\n[sources.team]\ntrust = "curated"\n'
    state, client = await make_web(toml=toml, files={"spine.toml": SPINE})
    await login(client, state)
    team = (await source_rows(state.live))[1]
    assert team.active and team.overridden and team.trust is Trust.CURATED
    assert "overridden" in _row((await client.get("/sources")).text, "team")


async def test_server_sections_read_only(make_web, login):
    state, client = await make_web(toml=TOML.replace("port = 8700", "port = 8700\nmax_jobs = 25"))
    await login(client, state)
    page = (await client.get("/sources")).text
    assert "port = 8700" in page and "max_jobs = 25" in page and "[server]" in page
    hint = '<span class="hint" data-hint="host">(used by thalamus serve; the app listens on 127.0.0.1 only)'
    assert f"host = 127.0.0.1 {hint}" in page
    german = (await client.get("/sources", headers={"Accept-Language": "de"})).text
    assert "gilt für thalamus serve; die Oberfläche lauscht nur auf 127.0.0.1" in german
    assert "[semantic]" in page and "[search_all]" in page
    assert 'name="port"' not in page and "<input" not in page.split("<main", 1)[1]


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
    assert rows[0] == ConnectionRow(
        "wikis",
        "w",
        None,
        {"web_url": "https://g.x/a/w", "repo_url": "https://g.x/a/w.git", "forge": "forgejo", "token": "set"},
    )
    assert rows[1].settings["token"] == "env:MINI_TOKEN" and rows[2].settings["token"] == "set"
    assert rows[2].origin is not None and rows[2].origin.name == "spine.toml"
    page = (await client.get("/sources")).text
    assert "s3cret" not in page and "t0psecret" not in page and "tok.txt" not in page
    assert "set (environment variable MINI_TOKEN)" in page and "https://g.x/a/team.git" in page


async def test_url_credentials_never_shown(make_web, login):
    semantic = '\n[semantic]\nbase_url = "https://someone:s3cr3tpw@emb.x/v1"\nmodel = "m"\n'
    state, client = await make_web(toml=TOML + semantic)
    await login(client, state)
    page = (await client.get("/sources")).text
    assert "base_url = https://emb.x/v1" in page and "s3cr3tpw" not in page and "someone" not in page
