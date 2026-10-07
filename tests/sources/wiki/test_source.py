import pytest
from fastmcp.utilities.tests import asgi_client

from knowledge_proxy.core.auth import ClientRegistry, hash_token
from knowledge_proxy.core.config import AppConfig, ClientConfig, ConfigError, ServerConfig
from knowledge_proxy.core.drift import HasContract
from knowledge_proxy.core.observability import CallLog
from knowledge_proxy.core.registry import build_sources
from knowledge_proxy.core.source import Source, SourceError
from knowledge_proxy.interfaces.mcp.server import build_server
from knowledge_proxy.sources.wiki import WikiSource, build
from knowledge_proxy.sources.wiki.repo import auth_header

WEB = "https://git.example/tc/facts/src/branch/main/"


def section(url, **extra):
    return {"type": "wiki", "purpose": "Curated facts.", "repo_url": url, "web_url": WEB, **extra}


def app(tmp_path, sources, tei=None):
    return AppConfig(server=ServerConfig(), clients={}, sources=sources, data_dir=tmp_path / "data", tei=tei)


def make_source(remote, tmp_path, url=None, tei=None, **extra) -> WikiSource:
    raw = section(url or remote.url, **extra)
    return build("facts_wiki", raw, app(tmp_path, {"facts_wiki": raw}, tei))


def with_fake_tei(remote, tmp_path, make_semantic, **extra) -> WikiSource:
    built = make_source(remote, tmp_path, **extra)
    return WikiSource(built.name, built.config, built.mirror, make_semantic())


def test_protocols(remote, tmp_path):
    source = make_source(remote, tmp_path)
    assert isinstance(source, Source)
    assert not isinstance(source, HasContract)
    assert (source.name, source.purpose, source.trust.value) == ("facts_wiki", "Curated facts.", "curated")


def test_build_places_data_under_kp_data_dir(remote, tmp_path):
    source = make_source(remote, tmp_path, tei={"embed_url": "http://tei:1", "rerank_url": "http://tei:2"})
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


def test_build_rejects_invalid_sections(remote, tmp_path):
    with pytest.raises(ConfigError) as exc:
        make_source(remote, tmp_path, web_url="nope")
    assert "source 'facts_wiki'" in str(exc.value) and "web_url" in str(exc.value)
    with pytest.raises(ConfigError) as exc:
        make_source(remote, tmp_path, tei={"embed_url": "http://tei:1"})
    assert "[tei]" in str(exc.value) and "rerank_url" in str(exc.value)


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
    assert "homelab/dns.md" in source._pages
    assert (await source.capabilities()[0].handler(query="unbound")).items[0].ref == "homelab/dns.md"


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
    tei = {"embed_url": "http://127.0.0.1:9", "rerank_url": "http://127.0.0.1:9", "query_timeout": "2s"}
    result = await make_source(remote, tmp_path, tei=tei).smoke()
    assert result.ok
    assert result.warnings == ["semantic unavailable: TEI unreachable or failing, search is lexical only"]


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
    assert sorted(tools) == ["facts_wiki_list", "facts_wiki_read", "facts_wiki_search"]
    assert tools["facts_wiki_search"].input_schema["properties"]["limit"]["maximum"] == 50
    assert tools["facts_wiki_search"].description.startswith("Curated facts.")
    assert result.structured_content["items"][0]["ref"] == "kitchen/weizensauerteig.md"
    assert '<source name="facts_wiki" trust="curated"' in result.content[0].text
