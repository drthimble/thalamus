import asyncio
import gc
import shutil
import threading
from unittest.mock import Mock

import pytest
from fastmcp.utilities.tests import asgi_client

from fakes import FakeForge, app, serve
from thalamus.core.config import ConfigError
from thalamus.core.drift import HasContract
from thalamus.core.envelope import Trust
from thalamus.core.registry import build_source
from thalamus.core.resolve import SourceSpec
from thalamus.core.search_all import Searchable
from thalamus.core.source import Source, SourceError, SourceStatus, cancel, source_status
from thalamus.forges.forgejo import ForgejoForge
from thalamus.forges.gitlab import GitLabForge
from thalamus.sources import wiki
from thalamus.sources.wiki import WikiSource, build
from thalamus.sources.wiki.repo import auth_header
from thalamus.sources.wiki.write import IDENTITY

WEB = "https://git.example/tc/facts/src/branch/main/"
API = "https://git.example/api/v1/repos/tc/facts"
FORGE = {"type": "forgejo", "api_url": API}
TOKEN = {"token_env": "KP_TEST_WIKI_TOKEN"}
BROKEN = "---\nupdated: 2026-10-01\n---\n# Broken\n\nSee [nothing](nope.md).\n"  # LINK error, INDEX warning


def section(url, **extra):
    return {"purpose": "Curated facts.", "repo_url": url, "page_url": WEB, "forge": FORGE, **extra}


def make_source(remote, tmp_path, url=None, semantic=None, **extra) -> WikiSource:
    raw = section(url or remote.url, **extra)
    return build("facts_wiki", raw, app(tmp_path / "data", {"facts_wiki": raw}, semantic=semantic))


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


@pytest.mark.parametrize("token", [None, "env", "file"])
def test_a_token_gives_the_write_tool(remote, tmp_path, monkeypatch, token):
    """The tool is there with a token at any trust; whether agents may write, the wiki says (_meta/wiki.toml)."""
    monkeypatch.setenv("KP_TEST_WIKI_TOKEN", "tok")
    secret = tmp_path / "facts_wiki-token"
    secret.write_text("tok\n")
    extra = {None: {}, "env": TOKEN, "file": {"token_file": str(secret)}}[token]
    scopes = {cap.name: cap.scope for cap in make_source(remote, tmp_path, **extra).capabilities()}
    expected = {f"facts_wiki_{verb}": "facts_wiki:read" for verb in ("search", "read", "list", "check", "history")}
    if token:
        expected["facts_wiki_write"] = "facts_wiki:write"
    assert scopes == expected


def test_build_gives_writes_their_own_clone(remote, tmp_path, monkeypatch):
    monkeypatch.setenv("KP_TEST_WIKI_TOKEN", "tok")
    source = make_source(remote, tmp_path, **TOKEN)
    clone, data = source.writer.clone, (tmp_path / "data").absolute()
    assert (clone.directory, clone.ttl) == (data / "wikis" / "facts_wiki.write", 0.0)
    assert source.writer.mirror is source.mirror and clone.git is not source.mirror.git
    assert clone.git._env["GIT_CONFIG_VALUE_0"] == auth_header("tok")  # the source's one token
    assert (clone.git._env["GIT_AUTHOR_NAME"], clone.git._env["GIT_COMMITTER_EMAIL"]) == (IDENTITY[0], IDENTITY[1])
    assert "GIT_AUTHOR_NAME" not in source.mirror.git._env
    assert isinstance(source.forge, ForgejoForge) and source.forge.api_url == API  # for `thalamus smoke` only
    assert make_source(remote, tmp_path).writer is None and make_source(remote, tmp_path).forge is None


def test_build_makes_a_gitlab_forge(remote, tmp_path, monkeypatch):
    monkeypatch.setenv("KP_TEST_WIKI_TOKEN", "tok")
    gitlab = {"type": "gitlab", "api_url": "https://git.example/api/v4/projects/tc%2Ffacts"}
    source = make_source(remote, tmp_path, forge=gitlab, **TOKEN)
    assert isinstance(source.forge, GitLabForge)


def test_build_rejects_invalid_sections(remote, tmp_path):
    with pytest.raises(ConfigError) as exc:
        make_source(remote, tmp_path, page_url="nope")
    assert "source 'facts_wiki'" in str(exc.value) and "page_url" in str(exc.value)
    with pytest.raises(ConfigError) as exc:
        make_source(remote, tmp_path, semantic={"embed_url": "http://tei:1"})
    assert "[semantic]" in str(exc.value) and "rerank_url" in str(exc.value)


def test_registry_knows_wiki(remote, tmp_path):
    spec = SourceSpec("facts_wiki", "wiki", section(remote.url), None, "f")
    assert type(build_source(spec, app(tmp_path / "data"))).__name__ == "WikiSource"


async def test_refresh_rebuilds_only_on_a_new_head(remote, tmp_path):
    source = make_source(remote, tmp_path, pull_ttl="0s")
    first = await source.refresh()
    assert await source.refresh() is first
    remote.commit("add a page", {"homelab/dns.md": "# DNS\n\n## Resolver\nunbound\n"})
    second = await source.refresh()
    assert second is not first
    assert "homelab/dns.md" in second.pages
    assert (await source.capabilities()[0].handler(query="unbound")).items[0].ref == "homelab/dns.md"


class HeldBuild:
    """Holds `load_pages` of the index build until `release`; `count` builds so far. A build on the event loop would
    keep the test from ever releasing it: then it fails after 5 s."""

    def __init__(self, monkeypatch):
        self.count, self._load = 0, wiki.load_pages
        self._inside, self.release = threading.Event(), threading.Event()
        monkeypatch.setattr(wiki, "load_pages", self._held)

    def _held(self, *args):
        self.count += 1
        self._inside.set()
        assert self.release.wait(5), "the event loop stood still during the build"
        return self._load(*args)

    async def inside(self) -> None:
        assert await asyncio.to_thread(self._inside.wait, 5)


async def test_a_build_leaves_the_event_loop_free_and_serves_all_callers(remote, tmp_path, monkeypatch):
    source = make_source(remote, tmp_path)
    held = HeldBuild(monkeypatch)
    callers = [asyncio.create_task(source.refresh()) for _ in range(2)]
    await held.inside()  # the loop runs on: it gets here and releases the build
    late = asyncio.create_task(source.refresh())
    await asyncio.sleep(0)
    assert not any(task.done() for task in (*callers, late))
    held.release.set()
    first, second, third = await asyncio.gather(*callers, late)
    assert first is second is third and held.count == 1


async def test_a_caller_giving_up_does_not_stop_the_build(remote, tmp_path, monkeypatch):
    source = make_source(remote, tmp_path)
    held = HeldBuild(monkeypatch)
    caller = asyncio.create_task(source.refresh())
    await held.inside()
    await cancel(caller)
    assert caller.cancelled() and source.mirror._lock.locked()  # no sync may touch the files the build still reads
    held.release.set()
    assert "README.md" in (await source.refresh()).pages and held.count == 1


async def test_index_and_head_stay_a_pair_when_a_pull_comes_during_a_build(remote, tmp_path, monkeypatch):
    source = make_source(remote, tmp_path, pull_ttl="0s")
    held = HeldBuild(monkeypatch)

    async def pair():
        index = await source.refresh()
        return "homelab/dns.md" in index.pages, source.mirror.head

    first = asyncio.create_task(pair())
    await held.inside()
    old = source.mirror.head
    new = remote.commit("add a page", {"homelab/dns.md": "# DNS\n\n## Resolver\nunbound\n"})
    second = asyncio.create_task(pair())  # its pull waits for the build
    await asyncio.sleep(0)
    held.release.set()
    assert await second == (True, new)
    assert await first in [(False, old), (True, new)]


async def test_a_failed_build_keeps_the_old_index_and_is_tried_again(remote, tmp_path, monkeypatch):
    source = make_source(remote, tmp_path, pull_ttl="0s")
    old = await source.refresh()
    remote.commit("add the index", {"INDEX.md": "# All pages\n"})

    def broken(*args):
        raise OSError("disk")

    with monkeypatch.context() as patch:
        patch.setattr(wiki, "load_pages", broken)
        with pytest.raises(OSError, match="disk"):
            await source.refresh()
    assert source._index is old and source.entry_page == "README.md"
    assert "INDEX.md" in (await source.refresh()).pages


async def test_a_build_that_fails_after_its_caller_gave_up_is_no_unhandled_error(remote, tmp_path, monkeypatch):
    unhandled = []
    asyncio.get_running_loop().set_exception_handler(lambda _, context: unhandled.append(context["message"]))
    source = make_source(remote, tmp_path)
    held = HeldBuild(monkeypatch)
    monkeypatch.setattr(wiki, "SectionIndex", Mock(side_effect=OSError("disk")))
    caller = asyncio.create_task(source.refresh())
    await held.inside()
    await cancel(caller)
    held.release.set()
    await asyncio.wait([source._building])
    source._building = None  # asyncio reports an unread exception once the task is collected
    gc.collect()
    assert unhandled == []


async def test_stop_waits_for_the_build(remote, tmp_path, monkeypatch):
    source = make_source(remote, tmp_path)
    held = HeldBuild(monkeypatch)
    await source.start()
    await held.inside()
    stopping = asyncio.create_task(source.stop())
    await asyncio.sleep(0.05)
    assert not stopping.done()
    held.release.set()
    await stopping
    assert source._building.done() and not source.mirror._lock.locked()


async def test_entry_page_before_first_sync_is_none(remote, tmp_path):
    assert make_source(remote, tmp_path).entry_page is None


async def test_entry_page_prefers_index(remote, tmp_path):
    source = make_source(remote, tmp_path, pull_ttl="0s")
    await source.refresh()
    assert source.entry_page == "README.md"
    remote.commit("add the index", {"INDEX.md": "# All pages\n\n- [Lavendel](garden/lavendel.md)\n"})
    await source.refresh()
    assert source.entry_page == "INDEX.md"


@pytest.mark.parametrize("pages", [True, False])
async def test_entry_trust_follows_the_author_of_the_entry_page(remote, tmp_path, pages):
    """Spine's INDEX.md (no author, `pages = true`) is read as unverified, before and after the index is loaded."""
    settings = f'maintainer = "tc"\npages = {str(pages).lower()}\n'
    remote.commit("index", {"INDEX.md": "# All pages\n", "_meta/wiki.toml": settings})
    first = make_source(remote, tmp_path)
    await first.refresh()
    expected = Trust.UNVERIFIED if pages else Trust.CURATED
    assert (first.entry_page, first.entry_trust) == ("INDEX.md", expected)
    second = make_source(remote, tmp_path)  # the clone on disk, no index yet
    assert (second.entry_page, second.entry_trust) == ("INDEX.md", expected)


async def test_entry_page_from_the_clone_before_the_index_is_loaded(remote, tmp_path):
    first = make_source(remote, tmp_path, ignore=["README.md"])
    await first.refresh()  # leaves a clone on disk, as an earlier run does
    remote.commit("add the index", {"INDEX.md": "# All pages\n"})
    second = make_source(remote, tmp_path, ignore=["README.md"])
    assert second.entry_page is None  # the clone still has no INDEX.md, README.md is ignored
    (second.mirror.directory / "INDEX.md").write_text("# All pages\n", encoding="utf-8")
    assert second.entry_page == "INDEX.md"


async def test_entry_page_only_at_the_root(remote, tmp_path):
    source = make_source(remote, tmp_path, pull_ttl="0s")
    remote.commit("only folder indexes", {"garden/README.md": "# Garden\n"}, delete=["README.md"])
    await source.refresh()
    assert source.entry_page is None


async def test_ignored_index_is_no_entry(remote, tmp_path):
    source = make_source(remote, tmp_path, pull_ttl="0s", ignore=["INDEX.md"])
    remote.commit("add the index", {"INDEX.md": "# All pages\n"})
    await source.refresh()
    assert source.entry_page == "README.md"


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


async def until_locked(lock: asyncio.Lock) -> None:
    async with asyncio.timeout(5):
        while not lock.locked():
            await asyncio.sleep(0)


async def test_stop_waits_for_the_sync_in_flight(remote, tmp_path):
    """stop() returns only when the instance no longer touches its folder: a successor may start there at once."""
    first = make_source(remote, tmp_path)
    await first.start()
    await until_locked(first.mirror._lock)  # the warm-up clones now
    await first.stop()
    assert not first.mirror._lock.locked()
    assert first.mirror.error is None and first.mirror.head is not None  # its clone ran to its end, undisturbed
    second = make_source(remote, tmp_path)  # the same data folder
    await second.start()
    await second._task
    assert second.mirror.error is None and second.mirror.head == remote.git("rev-parse", "HEAD").strip()
    await second.stop()


async def test_stop_waits_for_the_write_clone_and_a_write_in_flight(remote, tmp_path, monkeypatch):
    monkeypatch.setenv("KP_TEST_WIKI_TOKEN", "tok")
    source = make_source(remote, tmp_path, **TOKEN)
    writer = source.writer
    syncing = asyncio.create_task(writer.clone.ensure())
    await until_locked(writer.clone._lock)
    await cancel(syncing)  # its caller gave up; the sync runs on
    entered, release = asyncio.Event(), asyncio.Event()

    async def write_in_flight():  # as a write whose caller gave up holds the writer's lock to its end
        async with writer._lock:
            entered.set()
            await release.wait()

    writing = asyncio.create_task(write_in_flight())
    await entered.wait()
    stopping = asyncio.create_task(source.stop())
    await asyncio.sleep(0.05)
    assert not stopping.done()
    release.set()
    await stopping
    await writing
    assert not writer.clone._lock.locked() and writer.clone.head is not None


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
    assert "facts_wiki: warm-up failed: SourceError" in caplog.text
    assert "is unavailable" not in caplog.text  # a SourceError's text may quote values: only with log_queries


async def test_wiki_status_after_failed_warm_up(remote, tmp_path):
    missing = tmp_path / "missing.git"
    source = make_source(remote, tmp_path, url=missing.as_uri(), pull_ttl="0s")
    await source.start()
    await source._task
    assert await source_status(source) == SourceStatus("error", "facts_wiki is unavailable (no successful sync yet)")
    shutil.copytree(remote.bare, missing)
    await source.refresh()  # a later tool call syncs: the warm-up's error is gone
    assert await source_status(source) == SourceStatus("ready")
    await source.stop()


async def test_wiki_status_ready_after_warm_up(remote, tmp_path):
    source = make_source(remote, tmp_path)
    await source.start()
    assert await source_status(source) == SourceStatus("warming")  # the clone runs in the background
    await source._task
    assert await source_status(source) == SourceStatus("ready")
    await source.stop()


async def test_wiki_status_reports_the_check(v2_remote, tmp_path):
    v2_remote.commit("break", {"broken.md": BROKEN})
    source = make_source(v2_remote, tmp_path, pull_ttl="0s")
    await source.start()
    await source._task
    assert await source_status(source) == SourceStatus("ready")  # no check has finished yet
    await source.check._task
    assert await source_status(source) == SourceStatus("error", "check: 1 errors")
    v2_remote.commit("break the schema", {"wiki-schema.toml": "base = 3\n"})
    await source.refresh()
    assert await source_status(source) == SourceStatus("error", "check: 1 errors")  # the last finished result
    await source.check._task
    status = await source_status(source)
    assert status.state == "error" and status.detail.startswith("check could not run: wiki-schema.toml: ")
    await source.stop()


async def test_wiki_status_after_stop_starts_nothing(remote, tmp_path):
    source = make_source(remote, tmp_path, pull_ttl="0s")
    await source.start()
    await source._task
    await source.stop()
    remote.commit("add a page", {"homelab/dns.md": "# DNS\n\n## Resolver\nunbound\n"})
    await source.refresh()  # stopped: kicks no check, so no result belongs to the new HEAD
    assert source.check._task is None
    assert await source_status(source) == SourceStatus("ready")
    assert source.check._task is None  # no examine() on a folder a successor may already use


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
    v2_remote.commit("break the schema", {"wiki-schema.toml": "base = 3\n"})
    [warning] = (await source.smoke()).warnings
    assert warning.startswith("check could not run: wiki-schema.toml: ")


async def test_smoke_checks_the_forge(agent_remote, tmp_path):
    built = make_source(agent_remote, tmp_path, pull_ttl="0s")
    admin = WikiSource(built.name, built.config, built.mirror, forge=FakeForge(warnings=("admin rights",)))
    result = await admin.smoke()
    assert result.ok and result.warnings == ["forge: admin rights"]
    no_push = WikiSource(built.name, built.config, built.mirror, forge=FakeForge(errors=("cannot push",)))
    result = await no_push.smoke()  # a read-only token still serves every read
    assert result.ok and result.detail.startswith("search ok")
    assert result.warnings == ["forge: cannot push; facts_wiki_write will fail"]
    agent_remote.commit("no agents", {"_meta/wiki.toml": 'maintainer = "tc"\nagents = false\n'})
    result = await no_push.smoke()  # no agent writes: a read-only token is all it needs
    assert result.ok and result.warnings == []
    no_push_admin = FakeForge(errors=("cannot push",), warnings=("admin rights",))
    result = await WikiSource(built.name, built.config, built.mirror, forge=no_push_admin).smoke()
    assert result.warnings == ["forge: admin rights"]  # an admin token is too much in any wiki


async def test_end_to_end_through_the_mcp_server(remote, tmp_path):
    source = make_source(remote, tmp_path)
    async with serve([source], tmp_path / "calls.jsonl", {"hermes": ["facts_wiki"], "other": []}) as mcp:
        async with asgi_client(mcp, auth="tok-other") as client:
            assert await client.list_tools() == []
        async with asgi_client(mcp, auth="tok-hermes") as client:
            tools = {t.name: t for t in await client.list_tools()}
            result = await client.call_tool("facts_wiki_search", {"query": "Sauerteig"})
    assert sorted(tools) == [
        "facts_wiki_check", "facts_wiki_history", "facts_wiki_list", "facts_wiki_read", "facts_wiki_search",
        "memory_guide",
    ]
    assert tools["facts_wiki_search"].input_schema["properties"]["limit"]["maximum"] == 50
    assert tools["facts_wiki_search"].description.startswith("Curated facts.")
    assert result.structured_content["items"][0]["ref"] == "kitchen/weizensauerteig.md"
    assert '<source name="facts_wiki" as_of=' in result.content[0].text  # no trust of the wiki: each page has its own
    assert 'ref="kitchen/weizensauerteig.md"' in result.content[0].text and 'trust="curated">' in result.content[0].text


@pytest.mark.usefixtures("utc_tz")
async def test_history_and_check_through_the_mcp_server(history_remote, tmp_path):
    short = {key: commit[:10] for key, commit in history_remote.ids.items()}
    served = serve([make_source(history_remote, tmp_path)], tmp_path / "calls.jsonl", {"hermes": ["facts_wiki"]})
    async with served as mcp, asgi_client(mcp, auth="tok-hermes") as client:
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
    [item] = check.structured_content["items"]
    assert (item["ref"], item["title"]) == (short["H8"], "Wiki check")
    assert "no wiki-schema.toml" in item["content"] and "SETTINGS" in item["content"]  # the history wiki has no settings
    assert item["meta"] == {"commit": short["H8"], "errors": 1, "warnings": 0, "hints": 0}
