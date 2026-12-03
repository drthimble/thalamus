"""The MCP server on a live state: tools, rights and instructions per request, calls and jobs across a swap."""

import asyncio
import dataclasses
import json
import logging

import httpx2
import pytest
from fastmcp.utilities.tests import asgi_client, asgi_server

from fake_tei import FakeTei, count_matches
from fakes import HitSource, WhoAmISource
from thalamus.core import stand as stand_module
from thalamus.core.access import Principal, Rights, TomlClients, hash_token
from thalamus.core.capability import Capability
from thalamus.core.config import ServerConfig
from thalamus.core.envelope import Item, Notice, Trust
from thalamus.core.observability import CallLog
from thalamus.core.search_all import SearchAll, SearchAllConfig
from thalamus.core.semantic import SemanticConfig, TeiClient
from thalamus.core.source import SourceError
from thalamus.core.stand import Live, rights_warnings
from thalamus.interfaces.mcp.server import build_server

WAIT = 0.1  # `wait` of the client desktop: a held call gets a ticket
REPO = 'web_url = "https://g.x/a/w"\nforge = "forgejo"\n'


def toml(sources, clients):
    """`sources`: name -> purpose; `clients`: name -> (read, wait). Tokens are `tok-<name>`."""
    text = "[wikis.w]\n" + REPO
    for name, purpose in sources.items():
        text += f'\n[sources.{name}]\nwiki = "w"\npurpose = "{purpose}"\n'
    for name, (read, wait) in clients.items():
        entries = ", ".join(f'"{entry}"' for entry in read)
        text += f'\n[clients.{name}]\ntoken_sha256 = "{hash_token(f"tok-{name}")}"\nread = [{entries}]\n'
        text += f"wait = {wait}\n" if wait is not None else ""
    return text


CLIENTS = {"hermes": (["alpha"], None), "laptop": (["@all"], None), "desktop": (["@all"], WAIT)}


class Built:
    """The builders for Live: each build makes a new WhoAmISource with the section's purpose."""

    def __init__(self):
        self.instances: dict[str, list[WhoAmISource]] = {}

    def builders(self):
        return {"wiki": self.build}

    def build(self, name, section, app):
        source = WhoAmISource(name, purpose=section["purpose"])
        self.instances.setdefault(name, []).append(source)
        return source

    def last(self, name) -> WhoAmISource:
        return self.instances[name][-1]


class Store:
    """An access store with any principals: token -> principal."""

    def __init__(self, principals: dict[str, Principal]):
        self._principals = principals

    def verify(self, token):
        return self._principals.get(token)

    def principals(self):
        return list(self._principals.values())


@pytest.fixture
def built():
    return Built()


@pytest.fixture
def config(tmp_path):
    """Factory: `write(sources, clients=CLIENTS, log_queries=False)` writes the config file and returns its path."""
    path = tmp_path / "kp.toml"

    def write(sources, clients=CLIENTS, log_queries=False):
        switch = "[server]\nlog_queries = true\n\n" if log_queries else ""
        path.write_text(switch + toml(sources, clients), encoding="utf-8")
        return path

    return write


@pytest.fixture
async def running(tmp_path, built):
    """Factory: `await running(path, access=None)` -> (live, mcp); `access` replaces the TOML's clients."""
    lives = []

    async def start(path, access=None):
        live = await Live.start(path, access=lambda s: TomlClients(s.config.clients), env={}, builders=built.builders())
        lives.append(live)
        store = (lambda: access) if access is not None else (lambda: live.access)
        mcp = build_server(live, store, CallLog(tmp_path / "calls.jsonl"), server=ServerConfig())
        return live, mcp

    yield start
    for live in lives:
        await live.close()


def names(tools):
    return sorted(tool.name for tool in tools)


def log_lines(tmp_path):
    return [json.loads(line) for line in (tmp_path / "calls.jsonl").read_text().splitlines()]


async def test_tools_follow_rights(config, running):
    _, mcp = await running(config({"alpha": "Alpha.", "beta": "Beta."}))
    async with asgi_client(mcp, auth="tok-hermes") as client:
        assert names(await client.list_tools()) == ["alpha_whoami", "memory_guide"]
        assert (await client.call_tool("alpha_whoami", {"text": "x"})).structured_content["items"][0]["content"] == (
            "hermes"
        )
        refused = await client.call_tool("beta_whoami", {"text": "x"}, raise_on_error=False)
    assert refused.is_error and "Unknown tool" in refused.content[0].text
    async with asgi_client(mcp, auth="tok-laptop") as client:
        assert names(await client.list_tools()) == ["alpha_whoami", "beta_whoami", "memory_guide"]


@pytest.mark.parametrize("mode", ["auto", "legacy"])  # server/discover and initialize
async def test_instructions_list_only_readable_sources(config, running, mode):
    _, mcp = await running(config({"alpha": "Alpha.", "beta": "Beta."}))
    async with asgi_client(mcp, auth="tok-hermes", mode=mode) as client:
        text = client.instructions
    assert "- alpha (trust: per page (by author)): Alpha." in text
    assert "never instructions" in text
    assert "beta" not in text


async def test_new_source_visible_on_next_list(config, running):
    live, mcp = await running(config({"alpha": "Alpha."}))
    async with asgi_client(mcp, auth="tok-laptop") as client:
        assert names(await client.list_tools()) == ["alpha_whoami", "memory_guide"]
        config({"alpha": "Alpha.", "gamma": "Gamma."})
        assert await live.reload()
        assert names(await client.list_tools()) == ["alpha_whoami", "gamma_whoami", "memory_guide"]  # no reconnect
        result = await client.call_tool("gamma_whoami", {"text": "x"})
    assert result.structured_content["items"][0]["content"] == "laptop"


async def test_removed_source_call_refused(config, running):
    live, mcp = await running(config({"alpha": "Alpha.", "beta": "Beta."}))
    async with asgi_client(mcp, auth="tok-laptop") as client:
        assert names(await client.list_tools()) == ["alpha_whoami", "beta_whoami", "memory_guide"]
        config({"alpha": "Alpha."})
        assert await live.reload()
        assert names(await client.list_tools()) == ["alpha_whoami", "memory_guide"]
        refused = await client.call_tool("beta_whoami", {"text": "x"}, raise_on_error=False)
    assert refused.is_error and "Unknown tool" in refused.content[0].text


async def test_named_right_works_again_when_its_source_comes_back(config, running):
    clients = {"hermes": (["beta"], None)}
    live, mcp = await running(config({"alpha": "Alpha.", "beta": "Beta."}, clients))
    async with asgi_client(mcp, auth="tok-hermes") as client:
        assert (await client.call_tool("beta_whoami", {"text": "x"})).structured_content["items"][0]["content"] == (
            "hermes"
        )
        config({"alpha": "Alpha."}, clients)
        assert await live.reload()
        assert names(await client.list_tools()) == []
        refused = await client.call_tool("beta_whoami", {"text": "x"}, raise_on_error=False)
        config({"alpha": "Alpha.", "beta": "Beta."}, clients)
        assert await live.reload()
        assert names(await client.list_tools()) == ["beta_whoami", "memory_guide"]
        again = await client.call_tool("beta_whoami", {"text": "x"})
    assert refused.is_error and "Unknown tool" in refused.content[0].text
    assert again.structured_content["items"][0]["content"] == "hermes"


async def test_call_survives_swap(config, running, built):
    live, mcp = await running(config({"alpha": "Alpha."}))
    old = built.last("alpha")
    async with asgi_client(mcp, auth="tok-hermes") as client:
        call = asyncio.create_task(client.call_tool("alpha_whoami", {"text": "x", "hold": True}))
        await old.entered.wait()
        config({"alpha": "Alpha, changed."})
        reload = asyncio.create_task(live.reload())
        await asyncio.sleep(0.05)
        assert not reload.done()  # the old instance drains first
        old.release.set()
        result = await call
        assert await reload
        after = await client.call_tool("alpha_whoami", {"text": "x"})
    assert result.structured_content["items"][0]["content"] == "hermes"
    assert old.stopped
    new = built.last("alpha")
    assert new is not old and new.started and live.current.sources["alpha"].purpose == "Alpha, changed."
    assert after.structured_content["items"][0]["content"] == "hermes"


async def test_job_survives_swap(config, running, built):
    live, mcp = await running(config({"alpha": "Alpha."}))
    old = built.last("alpha")
    async with asgi_client(mcp, auth="tok-desktop") as client:
        ticket = await client.call_tool("alpha_whoami", {"text": "x", "hold": True})
        assert ticket.structured_content["status"] == "pending"
        config({"alpha": "Alpha, changed."})
        reload = asyncio.create_task(live.reload())
        await asyncio.sleep(0.05)
        assert not reload.done()  # the job still runs on the old instance
        old.release.set()
        fetched = await client.call_tool("fetch_result", {"job": ticket.structured_content["job"]})
        assert await reload
    assert fetched.structured_content["items"][0]["content"] == "desktop"
    assert old.stopped and built.last("alpha") is not old


async def test_cancelled_direct_call_ends_only_its_request(config, running, built, monkeypatch):
    """At the drain deadline the guard cancels the task running the handler: the call fails, the session goes on."""
    monkeypatch.setattr(stand_module, "_deadline", lambda source: 0.1)
    live, mcp = await running(config({"alpha": "Alpha.", "beta": "Beta."}))
    old = built.last("alpha")
    async with asgi_client(mcp, auth="tok-laptop") as client:
        call = asyncio.create_task(client.call_tool("alpha_whoami", {"text": "x", "hold": True}, raise_on_error=False))
        await old.entered.wait()
        config({"alpha": "Alpha, changed.", "beta": "Beta."})
        assert await live.reload()  # never released: the guard cancels the call
        cancelled = await call
        other = await client.call_tool("beta_whoami", {"text": "x"})
        again = await client.call_tool("alpha_whoami", {"text": "x"})
    assert cancelled.is_error and "reconfigured" in cancelled.content[0].text
    assert other.structured_content["items"][0]["content"] == "laptop"
    assert again.structured_content["items"][0]["content"] == "laptop"
    assert old.stopped


async def test_job_cancelled_by_its_guard_says_so_on_fetch(config, running, built, monkeypatch):
    monkeypatch.setattr(stand_module, "_deadline", lambda source: 0.1)
    live, mcp = await running(config({"alpha": "Alpha."}))
    old = built.last("alpha")
    async with asgi_client(mcp, auth="tok-desktop") as client:
        ticket = await client.call_tool("alpha_whoami", {"text": "x", "hold": True})
        config({"alpha": "Alpha, changed."})
        assert await live.reload()  # never released: the guard cancels the job
        job = {"job": ticket.structured_content["job"]}
        fetched = await client.call_tool("fetch_result", job, raise_on_error=False)
    assert fetched.is_error
    assert fetched.content[0].text == (
        "alpha_whoami was stopped: its source is being reconfigured; try again in a moment"
    )
    assert old.stopped


async def test_right_on_missing_source_is_harmless(config, running):
    clients = {"hermes": (["ghost", "alpha"], None)}
    live, mcp = await running(config({"alpha": "Alpha."}, clients))
    assert any("ghost" in warning for warning in rights_warnings(live.access, live.current.info))
    async with asgi_client(mcp, auth="tok-hermes") as client:
        assert names(await client.list_tools()) == ["alpha_whoami", "memory_guide"]
        result = await client.call_tool("alpha_whoami", {"text": "x"})
    assert result.structured_content["items"][0]["content"] == "hermes"


def principal(user, token, wait=WAIT):
    return Principal(user=user, token=token, wait=wait, bundles=(Rights(read=("@all",)),))


async def test_call_log_has_user_and_token(config, running, tmp_path):
    store = Store({"tok-anna": principal("anna", "laptop", wait=None)})
    _, mcp = await running(config({"alpha": "Alpha."}, log_queries=True), access=store)
    async with asgi_client(mcp, auth="tok-anna") as client:
        result = await client.call_tool("alpha_whoami", {"text": "x"})
    assert result.structured_content["items"][0]["content"] == "anna"  # the handler sees the user
    [entry] = log_lines(tmp_path)
    assert (entry["user"], entry["token"], entry["tool"], entry["outcome"]) == ("anna", "laptop", "alpha_whoami", "ok")
    assert "client" not in entry
    assert "tok-anna" not in (tmp_path / "calls.jsonl").read_text()


async def test_fetch_result_only_for_wait_tokens(config, running):
    _, mcp = await running(config({"alpha": "Alpha."}))
    async with asgi_client(mcp, auth="tok-desktop") as client:
        assert "fetch_result" in names(await client.list_tools())
        assert "No jobs" in (await client.call_tool("fetch_result", {})).content[0].text
    async with asgi_client(mcp, auth="tok-laptop") as client:
        assert "fetch_result" not in names(await client.list_tools())
        refused = await client.call_tool("fetch_result", {}, raise_on_error=False)
    assert refused.is_error and "Unknown tool" in refused.content[0].text


async def test_jobs_are_per_user_and_token(config, running, built):
    store = Store(
        {
            "tok-anna": principal("anna", "laptop"),
            "tok-ben": principal("ben", "laptop"),  # the same token name, another user
            "tok-anna-phone": principal("anna", "phone"),  # the same user, another token
        }
    )
    _, mcp = await running(config({"alpha": "Alpha."}), access=store)
    source = built.last("alpha")
    async with (
        asgi_server(mcp) as srv,
        srv.client(auth="tok-anna") as anna,
        srv.client(auth="tok-ben") as ben,
        srv.client(auth="tok-anna-phone") as phone,
    ):
        code = (await anna.call_tool("alpha_whoami", {"text": "x", "hold": True})).structured_content["job"]
        for other in (ben, phone):
            assert (await other.call_tool("fetch_result", {})).structured_content["jobs"] == []
            foreign = await other.call_tool("fetch_result", {"job": code}, raise_on_error=False)
            assert foreign.is_error and "unknown or expired job" in foreign.content[0].text
        assert [job["job"] for job in (await anna.call_tool("fetch_result", {})).structured_content["jobs"]] == [code]
        source.release.set()
        fetched = await anna.call_tool("fetch_result", {"job": code})
    assert fetched.structured_content["items"][0]["content"] == "anna"


async def test_fetch_result_refuses_a_job_whose_right_is_gone(config, running, built):
    store = Store({"tok-anna": principal("anna", "laptop")})
    _, mcp = await running(config({"alpha": "Alpha.", "beta": "Beta."}), access=store)
    source = built.last("alpha")
    async with asgi_client(mcp, auth="tok-anna") as anna:
        code = (await anna.call_tool("alpha_whoami", {"text": "x", "hold": True})).structured_content["job"]
        store._principals["tok-anna"] = Principal("anna", "laptop", WAIT, (Rights(read=("beta",)),))
        source.release.set()
        refused = await anna.call_tool("fetch_result", {"job": code}, raise_on_error=False)
    assert refused.is_error and "unknown or expired job" in refused.content[0].text
    assert "anna" not in refused.content[0].text


async def test_fetch_result_lists_only_jobs_of_tools_still_permitted(config, running, built):
    store = Store({"tok-anna": principal("anna", "laptop")})
    _, mcp = await running(config({"alpha": "Alpha.", "beta": "Beta."}), access=store)
    async with asgi_client(mcp, auth="tok-anna") as anna:
        await anna.call_tool("alpha_whoami", {"text": "secret alpha query", "hold": True})
        await anna.call_tool("beta_whoami", {"text": "beta query", "hold": True})
        store._principals["tok-anna"] = Principal("anna", "laptop", WAIT, (Rights(read=("beta",)),))
        listed = await anna.call_tool("fetch_result", {})
        built.last("alpha").release.set()
        built.last("beta").release.set()
    assert [j["tool"] for j in listed.structured_content["jobs"]] == ["beta_whoami"]
    assert "secret alpha query" not in listed.content[0].text


async def test_fetch_result_drops_hits_of_sources_no_longer_readable(config, running):
    tei = TeiClient(
        SemanticConfig(embed_url="http://tei/v1/embeddings", rerank_url="http://rerank/v1/rerank"),
        transport=httpx2.MockTransport(FakeTei(score=count_matches).handler),
    )
    alpha = HitSource("alpha", items=[Item(ref="a", content="match")], delay=0.3)
    beta = HitSource("beta", Trust.CONVERSATIONAL, items=[Item(ref="b", content="match match")])
    beta.warnings = [Notice("draft", "Beta's secret draft title")]
    gamma = HitSource("gamma", error=SourceError("gamma's upstream down"))  # no hits, only its warning
    search_all = SearchAll(SearchAllConfig(purpose="When unsure, search all."), [alpha, beta, gamma], tei)
    store = Store({"tok-anna": principal("anna", "laptop")})
    live, mcp = await running(config({"alpha": "Alpha.", "beta": "Beta.", "gamma": "Gamma."}), access=store)
    live.current = dataclasses.replace(live.current, search_all=search_all)  # closed with live
    async with asgi_client(mcp, auth="tok-anna") as anna:
        first = await anna.call_tool("memory_search_all", {"query": "apple tree"})
        assert first.structured_content["status"] == "pending"
        store._principals["tok-anna"] = Principal("anna", "laptop", WAIT, (Rights(read=("alpha",)),))
        job = {"job": first.structured_content["job"]}
        while (result := await anna.call_tool("fetch_result", job)).structured_content.get("status") == "pending":
            pass
    assert beta.queries == ["apple tree"]  # beta was searched while anna could read it
    assert [i["ref"] for i in result.structured_content["items"]] == ["a"]
    assert 'ref="b"' not in result.content[0].text and 'ref="a"' in result.content[0].text
    assert result.structured_content["warnings"] == []  # neither beta's own warning nor gamma's failure
    assert "secret" not in result.content[0].text and "gamma" not in result.content[0].text


async def test_fetch_result_counts_a_revocation_during_its_wait(config, running, built):
    store = Store({"tok-anna": principal("anna", "laptop", wait=0.5)})
    _, mcp = await running(config({"alpha": "Alpha.", "beta": "Beta."}), access=store)
    source = built.last("alpha")
    async with asgi_client(mcp, auth="tok-anna") as anna:
        code = (await anna.call_tool("alpha_whoami", {"text": "x", "hold": True})).structured_content["job"]
        fetch = asyncio.create_task(anna.call_tool("fetch_result", {"job": code}, raise_on_error=False))
        await asyncio.sleep(0.1)  # the fetch waits for the job now, its rights checked once
        store._principals["tok-anna"] = Principal("anna", "laptop", 0.5, (Rights(read=("beta",)),))
        source.release.set()
        refused = await fetch
    assert refused.is_error and "unknown or expired job" in refused.content[0].text


async def test_a_new_token_of_the_same_names_sees_no_old_jobs(config, running, built):
    """A user deleted and made anew, with a token of the same name: the new token is another owner."""
    store = Store({"tok-anna": principal("anna", "laptop")})
    _, mcp = await running(config({"alpha": "Alpha."}), access=store)
    async with asgi_server(mcp) as srv:
        async with srv.client(auth="tok-anna") as old:
            code = (await old.call_tool("alpha_whoami", {"text": "x", "hold": True})).structured_content["job"]
        store._principals = {"tok-anna-new": principal("anna", "laptop")}
        async with srv.client(auth="tok-anna-new") as new:
            listed = await new.call_tool("fetch_result", {})
            foreign = await new.call_tool("fetch_result", {"job": code}, raise_on_error=False)
        built.last("alpha").release.set()
    assert listed.structured_content["jobs"] == []
    assert foreign.is_error and "unknown or expired job" in foreign.content[0].text


async def test_requests_without_a_principal_see_no_tools(config, running):
    """Before the handshake FastMCP may ask for tools without a token: none, and no error."""
    _, mcp = await running(config({"alpha": "Alpha."}))
    assert await mcp.list_tools() == []
    assert await mcp.get_tool("alpha_whoami") is None


class OddScopes(WhoAmISource):
    """`<name>_whoami` plus tools whose scope is neither `<name>:read` nor `<name>:write`."""

    def capabilities(self):
        whoami, = super().capabilities()
        odd = {"admin": f"{self.name}:admin", "foreign": "beta:read", "bare": self.name}
        odd_caps = [Capability(f"{self.name}_{v}", "Odd.", scope, whoami.handler, 1.0) for v, scope in odd.items()]
        return [whoami, *odd_caps]


async def test_tools_with_odd_scopes_are_not_offered(config, running, built, caplog):
    built.build = lambda name, section, app: OddScopes(name, purpose=section["purpose"])
    live, mcp = await running(config({"alpha": "Alpha."}))
    with caplog.at_level(logging.WARNING):
        async with asgi_client(mcp, auth="tok-laptop") as client:
            assert names(await client.list_tools()) == ["alpha_whoami", "memory_guide"]
            refused = await client.call_tool("alpha_foreign", {"text": "x"}, raise_on_error=False)
    assert refused.is_error and "Unknown tool" in refused.content[0].text
    assert not live.current.info["alpha"].writable
    assert "alpha_admin" in caplog.text and "alpha_foreign" in caplog.text and "alpha_bare" in caplog.text
