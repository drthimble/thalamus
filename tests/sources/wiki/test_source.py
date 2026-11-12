import asyncio

import pytest
from fakes import FakeForge
from fastmcp.utilities.tests import asgi_client

from knowledge_proxy.core.auth import ClientRegistry, hash_token
from knowledge_proxy.core.config import AppConfig, ClientConfig, ConfigError, ServerConfig
from knowledge_proxy.core.drift import HasContract
from knowledge_proxy.core.observability import CallLog
from knowledge_proxy.core.registry import build_sources
from knowledge_proxy.core.search_all import Searchable
from knowledge_proxy.core.source import Source, SourceError
from knowledge_proxy.interfaces.mcp.server import build_server
from knowledge_proxy.sources.wiki import WikiSource, build
from knowledge_proxy.sources.wiki.forge import ForgejoForge
from knowledge_proxy.sources.wiki.repo import auth_header
from knowledge_proxy.sources.wiki.write import IDENTITY

WEB = "https://git.example/tc/facts/src/branch/main/"
API = "https://git.example/api/v1/repos/tc/facts"
PR_ONLY = {"mode": "pr_only", "token_env": "KP_TEST_WIKI_TOKEN", "forge": {"type": "forgejo", "api_url": API}}
DIRECT = {"mode": "direct_write", "trust": "unverified", "token_env": "KP_TEST_WIKI_TOKEN"}
BROKEN = "---\ntype: fact\nupdated: 2026-10-01\n---\n# Broken\n\nSee [nothing](nope.md).\n"  # LINK error, INDEX warning


def section(url, **extra):
    return {"type": "wiki", "purpose": "Curated facts.", "repo_url": url, "web_url": WEB, **extra}


def app(tmp_path, sources, semantic=None):
    return AppConfig(server=ServerConfig(), clients={}, sources=sources, data_dir=tmp_path / "data", semantic=semantic)


def make_source(remote, tmp_path, url=None, semantic=None, **extra) -> WikiSource:
    raw = section(url or remote.url, **extra)
    return build("facts_wiki", raw, app(tmp_path, {"facts_wiki": raw}, semantic))


def with_fake_tei(remote, tmp_path, make_semantic, **extra) -> WikiSource:
    built = make_source(remote, tmp_path, **extra)
    return WikiSource(built.name, built.config, built.mirror, make_semantic())


def test_protocols(remote, tmp_path):
    source = make_source(remote, tmp_path)
    assert isinstance(source, Source)
    assert not isinstance(source, HasContract)
    assert isinstance(source, Searchable)
    assert (source.name, source.purpose, source.trust.value) == ("facts_wiki", "Curated facts.", "curated")


def test_build_places_data_under_kp_data_dir(remote, tmp_path):
    source = make_source(remote, tmp_path, semantic={"embed_url": "http://tei:1", "rerank_url": "http://tei:2"})
    data = (tmp_path / "data").absolute()
    assert source.mirror.directory == data / "wikis" / "facts_wiki"
    assert source.mirror.git.home == data / "git-home"
    assert source.semantic.cache.path == data / "wikis" / "facts_wiki.embeddings.sqlite"
    assert not data.exists()  # building does no I/O


def test_build_token_is_optional(remote, tmp_path, monkeypatch):
    assert "GIT_CONFIG_VALUE_0" not in make_source(remote, tmp_path).mirror.git._env
    monkeypatch.setenv("KP_TEST_WIKI_TOKEN", "tok")
    source = make_source(remote, tmp_path, token_env="KP_TEST_WIKI_TOKEN")
    assert source.mirror.git._env["GIT_CONFIG_VALUE_0"] == auth_header("tok")
    monkeypatch.delenv("KP_TEST_WIKI_TOKEN")
    with pytest.raises(ConfigError) as exc:
        make_source(remote, tmp_path, token_env="KP_TEST_WIKI_TOKEN")
    assert "source 'facts_wiki'" in str(exc.value)


@pytest.mark.parametrize("name", ["embed", "rerank"])
def test_build_resolves_the_server_keys(remote, tmp_path, monkeypatch, name):
    base = {"embed_url": "http://tei:1/v1/embeddings", "rerank_url": "http://llama:2/v1/rerank"}
    other = {"embed": "rerank", "rerank": "embed"}[name]

    def tokens(semantic):
        tei = make_source(remote, tmp_path, semantic={**base, **semantic}).semantic.tei
        return getattr(tei, f"_{name}_token"), getattr(tei, f"_{other}_token")

    assert tokens({}) == (None, None)
    monkeypatch.setenv("KP_TEST_SERVER_KEY", "env-key")
    assert tokens({f"{name}_token_env": "KP_TEST_SERVER_KEY"}) == ("env-key", None)  # never the other server's key
    key_file = tmp_path / "server.key"
    key_file.write_text("file-key\n", encoding="utf-8")
    assert tokens({f"{name}_token_file": str(key_file)}) == ("file-key", None)
    monkeypatch.delenv("KP_TEST_SERVER_KEY")
    with pytest.raises(ConfigError) as exc:
        tokens({f"{name}_token_env": "KP_TEST_SERVER_KEY"})
    assert "[semantic]" in str(exc.value) and f"{name}_token_env" in str(exc.value)


@pytest.mark.parametrize(
    ("extra", "write_tool"), [({}, None), (PR_ONLY, "facts_wiki_propose"), (DIRECT, "facts_wiki_write")]
)
def test_write_tools_follow_the_mode(remote, tmp_path, monkeypatch, extra, write_tool):
    monkeypatch.setenv("KP_TEST_WIKI_TOKEN", "tok")
    scopes = {cap.name: cap.scope for cap in make_source(remote, tmp_path, **extra).capabilities()}
    expected = {f"facts_wiki_{verb}": "facts_wiki:read" for verb in ("search", "read", "list", "check", "history")}
    if write_tool:
        expected[write_tool] = "facts_wiki:write"
    assert scopes == expected


def test_build_gives_writes_their_own_clone(remote, tmp_path, monkeypatch):
    monkeypatch.setenv("KP_TEST_WIKI_TOKEN", "tok")
    source = make_source(remote, tmp_path, **PR_ONLY)
    clone, data = source.writer.clone, (tmp_path / "data").absolute()
    assert (clone.directory, clone.ttl) == (data / "wikis" / "facts_wiki.write", 0.0)
    assert source.writer.mirror is source.mirror and clone.git is not source.mirror.git
    assert clone.git._env["GIT_CONFIG_VALUE_0"] == auth_header("tok")  # the source's one token
    assert (clone.git._env["GIT_AUTHOR_NAME"], clone.git._env["GIT_COMMITTER_EMAIL"]) == (IDENTITY[0], IDENTITY[1])
    assert "GIT_AUTHOR_NAME" not in source.mirror.git._env
    assert isinstance(source.forge, ForgejoForge) and source.writer.forge is source.forge
    assert source.forge.api_url == API
    assert make_source(remote, tmp_path).writer is None and make_source(remote, tmp_path).forge is None


def test_build_rejects_invalid_sections(remote, tmp_path):
    with pytest.raises(ConfigError) as exc:
        make_source(remote, tmp_path, web_url="nope")
    assert "source 'facts_wiki'" in str(exc.value) and "web_url" in str(exc.value)
    with pytest.raises(ConfigError) as exc:
        make_source(remote, tmp_path, semantic={"embed_url": "http://tei:1"})
    assert "[semantic]" in str(exc.value) and "rerank_url" in str(exc.value)


def test_registry_knows_wiki(remote, tmp_path):
    raw = section(remote.url)
    assert [type(s).__name__ for s in build_sources(app(tmp_path, {"facts_wiki": raw}))] == ["WikiSource"]


async def test_refresh_rebuilds_only_on_a_new_head(remote, tmp_path):
    source = make_source(remote, tmp_path, pull_ttl="0s")
    first = await source.refresh()
    assert await source.refresh() is first
    remote.commit("add a page", {"homelab/dns.md": "# DNS\n\n## Resolver\nunbound\n"})
    second = await source.refresh()
    assert second is not first
    assert "homelab/dns.md" in second.pages
    assert (await source.capabilities()[0].handler(query="unbound")).items[0].ref == "homelab/dns.md"


async def test_search_items_carry_the_commit_of_their_index(remote, tmp_path, make_semantic):
    source = with_fake_tei(remote, tmp_path, make_semantic, pull_ttl="0s")
    await source.refresh()
    old_head = source.mirror.head
    tei = source.semantic.tei
    embed, inside, release = tei.embed, asyncio.Event(), asyncio.Event()

    async def held(*args):  # the search waits here, like on a slow TEI
        inside.set()
        await release.wait()
        return await embed(*args)

    tei.embed = held
    search = asyncio.create_task(source.capabilities()[0].handler(query="Sauerteig"))
    await inside.wait()
    new_head = remote.commit("rewrite", {"kitchen/weizensauerteig.md": "# Weizensauerteig\n\n## Neu\nNur Roggen.\n"})
    await source.refresh()  # a concurrent tool call pulls the new HEAD
    assert source.mirror.head == new_head
    release.set()
    item = (await search).items[0]
    assert item.ref == "kitchen/weizensauerteig.md" and "Sauerteig ansetzen" in item.content  # the old index
    assert item.meta["commit"] == old_head[:10]


async def test_tools_fail_cleanly_without_a_clone(tmp_path, remote):
    source = make_source(remote, tmp_path, url=(tmp_path / "missing.git").as_uri())
    with pytest.raises(SourceError) as exc:
        await source.capabilities()[0].handler(query="ports")
    assert str(exc.value) == "facts_wiki is unavailable (no successful sync yet)"


async def test_start_returns_at_once_and_warms_up(remote, tmp_path):
    source = make_source(remote, tmp_path)
    await source.start()
    assert source.mirror.head is None  # the clone runs in the background
    await source._task
    assert source.mirror.head is not None and source._index is not None
    await source.stop()
    assert source._task is None


async def test_start_kicks_the_embedding_fill(remote, tmp_path, make_semantic):
    source = with_fake_tei(remote, tmp_path, make_semantic)
    await source.start()
    await source._task
    await source.semantic._task
    assert len(source.semantic.vectors) == len(source._index.sections)
    await source.stop()


async def test_stop_cancels_the_warm_up_and_closes_tei(remote, tmp_path, make_semantic):
    source = with_fake_tei(remote, tmp_path, make_semantic)
    await source.start()
    task = source._task
    await source.stop()
    assert task.cancelled() and source.semantic.tei._http.is_closed
    await source.refresh()
    assert source.semantic._task is None  # stopped: a later refresh starts no fill


async def test_answers_carry_the_check_notice_after_the_background_check(v2_remote, tmp_path):
    v2_remote.commit("break", {"broken.md": BROKEN})
    source = make_source(v2_remote, tmp_path)
    await source.start()
    await source._task  # the warm-up's refresh starts the check
    await source.check._task
    tools = {cap.name: cap.handler for cap in source.capabilities()}
    answers = [
        await tools["facts_wiki_search"](query="Broken"),
        await tools["facts_wiki_read"](path="broken.md"),
        await tools["facts_wiki_list"](),
    ]
    assert [[w.code for w in env.warnings] for env in answers] == [["wiki_issues"]] * 3
    await source.stop()
    assert source.check._task is None


async def test_a_failed_warm_up_is_logged_not_raised(remote, tmp_path, caplog):
    source = make_source(remote, tmp_path, url=(tmp_path / "missing.git").as_uri())
    await source.start()
    await source._task  # does not raise
    await source.stop()
    assert "facts_wiki: warm-up failed: SourceError('facts_wiki is unavailable" in caplog.text


async def test_smoke_ok_without_start(remote, tmp_path, make_semantic):
    source = with_fake_tei(remote, tmp_path, make_semantic, smoke_query="sonnig")
    result = await source.smoke()
    assert result.ok, result.detail
    assert result.detail.startswith("search ok (2 hits) at ")
    assert result.warnings == []
    assert source.semantic._task is None  # no background work outside the server


async def test_smoke_fails_without_a_clone(remote, tmp_path):
    result = await make_source(remote, tmp_path, url=(tmp_path / "missing.git").as_uri()).smoke()
    assert not result.ok
    assert "unavailable" in result.detail and "git clone failed (exit 128)" in result.detail


async def test_smoke_warns_about_a_failed_sync(remote, tmp_path):
    source = make_source(remote, tmp_path, pull_ttl="0s")
    await source.refresh()
    remote.bare.rename(remote.bare.with_name("gone.git"))
    result = await source.smoke()
    assert result.ok
    assert result.warnings == ["sync failed (git fetch failed (exit 128)); serving the last good state"]


async def test_smoke_warns_when_tei_is_unreachable(remote, tmp_path):
    unreachable = {"embed_url": "http://127.0.0.1:9", "rerank_url": "http://127.0.0.1:9", "query_timeout": "2s"}
    result = await make_source(remote, tmp_path, semantic=unreachable).smoke()
    assert result.ok
    assert result.warnings == ["semantic unavailable: TEI or reranker unreachable or failing, search is lexical only"]


async def test_smoke_warns_about_validator_errors(v2_remote, tmp_path):
    v2_remote.commit("break", {"broken.md": BROKEN})
    source = make_source(v2_remote, tmp_path, pull_ttl="0s")
    result = await source.smoke()
    assert result.ok and result.warnings == ["check: 1 errors, 1 warnings; list them with facts_wiki_check"]
    v2_remote.commit("break the schema", {"wiki-schema.toml": "base = 2\n"})
    [warning] = (await source.smoke()).warnings
    assert warning.startswith("check could not run: wiki-schema.toml: ")


async def test_smoke_checks_the_forge(remote, tmp_path):
    built = make_source(remote, tmp_path)
    admin = WikiSource(built.name, built.config, built.mirror, forge=FakeForge(warnings=("admin rights",)))
    result = await admin.smoke()
    assert result.ok and result.warnings == ["forge: admin rights"]
    no_push = WikiSource(built.name, built.config, built.mirror, forge=FakeForge(errors=("cannot push",)))
    result = await no_push.smoke()
    assert not result.ok and result.detail == "forge: cannot push"


async def test_end_to_end_through_the_mcp_server(remote, tmp_path):
    source = make_source(remote, tmp_path)
    registry = ClientRegistry(
        {
            "hermes": ClientConfig(token_sha256=hash_token("tok-hermes"), scopes=["facts_wiki:read"]),
            "other": ClientConfig(token_sha256=hash_token("tok-other"), scopes=[]),
        }
    )
    mcp = build_server([source], registry, CallLog(tmp_path / "calls.jsonl"))
    async with asgi_client(mcp, auth="tok-other") as client:
        assert await client.list_tools() == []
    async with asgi_client(mcp, auth="tok-hermes") as client:
        tools = {t.name: t for t in await client.list_tools()}
        result = await client.call_tool("facts_wiki_search", {"query": "Sauerteig"})
    assert sorted(tools) == [
        "facts_wiki_check", "facts_wiki_history", "facts_wiki_list", "facts_wiki_read", "facts_wiki_search",
    ]
    assert tools["facts_wiki_search"].input_schema["properties"]["limit"]["maximum"] == 50
    assert tools["facts_wiki_search"].description.startswith("Curated facts.")
    assert result.structured_content["items"][0]["ref"] == "kitchen/weizensauerteig.md"
    assert '<source name="facts_wiki" trust="curated"' in result.content[0].text


@pytest.mark.usefixtures("utc_tz")
async def test_history_and_check_through_the_mcp_server(history_remote, tmp_path):
    short = {key: commit[:10] for key, commit in history_remote.ids.items()}
    registry = ClientRegistry(
        {"hermes": ClientConfig(token_sha256=hash_token("tok-hermes"), scopes=["facts_wiki:read"])}
    )
    mcp = build_server([make_source(history_remote, tmp_path)], registry, CallLog(tmp_path / "calls.jsonl"))
    async with asgi_client(mcp, auth="tok-hermes") as client:
        # H1 (11-01) lies before the window, the merge H7 (11-05) after it; swapped bounds would find nothing
        window = {"path": "howto/guide.md", "since": "2026-11-02", "until": "2026-11-04"}
        page = await client.call_tool("facts_wiki_history", window)
        text = await client.call_tool("facts_wiki_history", {"text": "nginx", "limit": 1})  # H8, H3 and H1 match
        refused = [
            await client.call_tool("facts_wiki_history", {"path": "howto/guide.md", "limit": n}, raise_on_error=False)
            for n in (0, 51)
        ]
        check = await client.call_tool("facts_wiki_check", {})
    assert [(item["ref"], item["title"]) for item in page.structured_content["items"]] == [
        (short["H3"], "drop the nginx line"),
        (short["H2"], "tweak guide"),
    ]
    assert page.structured_content["warnings"] == []
    assert [item["ref"] for item in text.structured_content["items"]] == [short["H8"]]
    more = f"more entries: call again with until={short['H8']}"
    assert text.structured_content["warnings"] == [{"code": "more", "message": more}]
    assert [result.is_error for result in refused] == [True, True]
    low, high = (result.content[0].text for result in refused)  # pydantic's error for the schema bound of `limit`
    assert "type=greater_than_equal, input_value=0" in low and "type=less_than_equal, input_value=51" in high
    content = "This wiki has no wiki-schema.toml: there is nothing to check."
    assert check.structured_content["items"] == [
        {"ref": short["H8"], "title": "Wiki check", "content": content, "meta": {"commit": short["H8"]}}
    ]
