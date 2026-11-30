import functools
from datetime import UTC, datetime

import httpx2
import pytest
from fastmcp.utilities.tests import asgi_client

from fake_lightrag import NOVEL, RULES, document, documents_reply
from fakes import app, serve
from thalamus.cli import cmd_upstream
from thalamus.core.config import ConfigError
from thalamus.core.drift import HasContract, load_lock, write_lock
from thalamus.core.registry import build_source
from thalamus.core.resolve import SourceSpec
from thalamus.core.search_all import Searchable
from thalamus.core.source import Source, SourceStatus
from thalamus.sources import lightrag
from thalamus.sources.lightrag import LOCK_PATH, LightRagSource, build
from thalamus.sources.lightrag.capabilities import USED_BY
from thalamus.sources.lightrag.config import LightRagConfig
from thalamus.sources.lightrag.upstream import LightRagUpstream


def make_source(fake, tmp_path, name="stories", **overrides):
    cfg = LightRagConfig(**{"purpose": "The user's books.", "url": "http://rag:9621", **overrides})
    source = LightRagSource(name, cfg, LightRagUpstream(cfg.url, "RAG-KEY", cfg.workspace, fake.transport()))
    source.lock_path = tmp_path / "contract.lock.json"
    return source


def section(**overrides):
    return {"purpose": "p", "url": "http://rag:9621", **overrides}


DESK = {"desk": ["stories"]}  # the MCP client of these tests; its token is tok-desk


def test_source_satisfies_protocols(fake_lightrag, tmp_path):
    source = make_source(fake_lightrag, tmp_path)
    assert isinstance(source, Source)
    assert isinstance(source, HasContract)
    assert isinstance(source, Searchable)
    assert source.used_by == {
        "POST /query/data": ["stories_search"],
        "POST /query": ["stories_ask"],
        "POST /documents/paginated": ["stories_documents"],
    }


async def test_a_changed_request_schema_adds_the_drift_notice(fake_lightrag, tmp_path):
    source = make_source(fake_lightrag, tmp_path)
    write_lock(source.lock_path, await source.contract())
    schema = fake_lightrag.openapi["components"]["schemas"]["QueryRequest"]
    schema["properties"]["stream"] = {"type": "boolean"}  # QueryRequest is shared by /query and /query/data
    await source.drift.check()
    env = await next(c for c in source.capabilities() if c.name == "stories_search").handler(query="Mira Holt")
    assert [(n.code, n.message) for n in env.warnings] == [
        (
            "upstream_drift",
            "Upstream tools changed (POST /query, POST /query/data): facade update due – "
            "thalamus upstream diff stories",
        )
    ]


async def test_smoke_counts_documents_searches_naive_and_warns_without_lock(fake_lightrag, tmp_path):
    source = make_source(fake_lightrag, tmp_path, smoke_query="Glass Tower")
    result = await source.smoke()
    assert result.ok
    assert result.detail == "2 documents, search ok (2 results)"  # naive: the passages, no graph
    assert result.warnings == ["no contract lock – run `thalamus upstream accept stories`"]
    assert fake_lightrag.bodies[-1]["mode"] == "naive"
    assert fake_lightrag.bodies[-1]["query"] == "Glass Tower"
    write_lock(source.lock_path, await source.contract())
    assert (await source.smoke()).warnings == []


async def test_smoke_warns_about_failed_documents(fake_lightrag, tmp_path):
    fake_lightrag.documents = documents_reply([document(NOVEL), document(RULES, status="failed")])
    source = make_source(fake_lightrag, tmp_path)
    write_lock(source.lock_path, await source.contract())
    result = await source.smoke()
    assert result.ok
    assert result.warnings == [f"failed documents (1): {RULES}"]


async def test_smoke_warns_when_lightrag_ignores_the_workspace(fake_lightrag, tmp_path):
    source = make_source(fake_lightrag, tmp_path, workspace="papers")
    write_lock(source.lock_path, await source.contract())
    result = await source.smoke()
    assert result.ok
    assert result.warnings == [
        "workspace 'papers' seems ignored by LightRAG: it lists the same documents as the default workspace"
    ]
    fake_lightrag.workspaces["papers"] = documents_reply([document("Attention Is All You Need.md")])
    assert (await source.smoke()).warnings == []
    listed = [
        r.headers.get("lightrag-workspace") for r in fake_lightrag.requests if r.url.path == "/documents/paginated"
    ]
    assert listed[-2:] == ["papers", None]  # own workspace, then the default for the comparison


async def test_smoke_fails_on_a_missing_operation(fake_lightrag, tmp_path):
    del fake_lightrag.openapi["paths"]["/documents/paginated"]
    result = await make_source(fake_lightrag, tmp_path).smoke()
    assert not result.ok
    assert result.detail == "upstream operations missing: ['POST /documents/paginated']"


async def test_smoke_fails_when_unreachable(fake_lightrag, tmp_path):
    fake_lightrag.error = httpx2.ConnectError("refused")
    result = await make_source(fake_lightrag, tmp_path).smoke()
    assert not result.ok
    assert "lightrag contract failed (unreachable)" in result.detail


async def test_start_and_stop_do_not_hang(fake_lightrag, tmp_path):
    source = make_source(fake_lightrag, tmp_path)
    await source.start()
    assert source.drift.running
    await source.stop()
    assert not source.drift.running


async def test_through_mcp_three_tools_files_in_the_text_and_bad_arguments_refused(fake_lightrag, tmp_path):
    served = serve([make_source(fake_lightrag, tmp_path)], tmp_path / "calls.jsonl", DESK)
    async with served as mcp, asgi_client(mcp, auth="tok-desk") as client:
        listed = sorted(t.name for t in await client.list_tools())
        found = await client.call_tool("stories_search", {"query": "Mira Holt", "mode": "hybrid"})
        bypass = await client.call_tool(
            "stories_ask", {"question": "Mira Holt", "mode": "bypass"}, raise_on_error=False
        )
        too_big = await client.call_tool(
            "stories_search", {"query": "Mira Holt", "max_tokens": 30001}, raise_on_error=False
        )
    assert listed == ["memory_guide", "stories_ask", "stories_documents", "stories_search"]
    kinds = [item["meta"]["kind"] for item in found.structured_content["items"]]
    assert kinds == ["entity", "entity", "relation", "passage", "passage"]
    assert found.structured_content["trust"] == {"level": "selected", "rank": 2}
    assert f'files="{NOVEL}; {RULES}"' in found.content[0].text  # the text block shows scalar meta only
    assert bypass.is_error
    assert too_big.is_error
    calls = [r.url.path for r in fake_lightrag.requests if r.url.path != "/openapi.json"]  # drift check at start
    assert calls == ["/query/data"]  # the refused calls sent nothing
    assert "tok-desk" not in str([dict(r.headers) for r in fake_lightrag.requests])


async def test_through_mcp_ask_passes_question_and_mode_and_documents_lists_the_own_workspace(fake_lightrag, tmp_path):
    fake_lightrag.workspaces["papers"] = documents_reply([document("Attention Is All You Need.md")])
    served = serve([make_source(fake_lightrag, tmp_path, workspace="papers")], tmp_path / "calls.jsonl", DESK)
    question = "Wie sieht Mira Holt aus?"
    async with served as mcp, asgi_client(mcp, auth="tok-desk") as client:
        answer = await client.call_tool("stories_ask", {"question": question, "mode": "naive"})
        listed = await client.call_tool("stories_documents", {})
    [item] = answer.structured_content["items"]
    assert (item["content"], item["meta"]) == (
        "Mira Holt is tall, has grey eyes and wears a green coat.",
        {"files": f"{NOVEL}; {RULES}", "mode": "naive"},
    )
    assert fake_lightrag.bodies[-2] == {"query": question, "mode": "naive", "include_references": True}
    # the workspace's own list, not the default workspace's
    assert [item["ref"] for item in listed.structured_content["items"]] == ["Attention Is All You Need.md"]


async def test_kp_upstream_accept_and_diff_work_for_rest_operations(fake_lightrag, tmp_path, capsys):
    source = make_source(fake_lightrag, tmp_path)
    assert await cmd_upstream("accept", "stories", [source]) == 0
    assert sorted(load_lock(source.lock_path)["tools"]) == [
        "POST /documents/paginated",
        "POST /query",
        "POST /query/data",
    ]
    fake_lightrag.openapi["components"]["schemas"]["DocStatus"]["enum"].append("archived")
    assert await cmd_upstream("diff", "stories", [source]) == 2
    report = capsys.readouterr().out
    assert "## POST /documents/paginated" in report
    assert any(line.startswith("+") and '"archived"' in line for line in report.splitlines())
    assert "Affected facade tools: stories_documents" in report


def test_build_without_token_and_with_a_missing_one(monkeypatch, tmp_path):
    assert isinstance(build("stories", section(), app(tmp_path, {})), LightRagSource)
    monkeypatch.delenv("KP_TEST_RAG_TOKEN", raising=False)
    with pytest.raises(ConfigError) as exc:
        build("stories", section(token_env="KP_TEST_RAG_TOKEN"), app(tmp_path, {}))
    assert "source 'stories'" in str(exc.value)


async def test_build_sends_the_token_from_the_environment(fake_lightrag, monkeypatch, tmp_path):
    monkeypatch.setenv("KP_TEST_RAG_TOKEN", "rag-secret")
    to_the_fake = functools.partial(LightRagUpstream, transport=fake_lightrag.transport())
    monkeypatch.setattr(lightrag, "LightRagUpstream", to_the_fake)  # build() makes its upstream through this name
    await build("stories", section(token_env="KP_TEST_RAG_TOKEN"), app(tmp_path)).search_hits("Mira Holt")
    assert fake_lightrag.requests[-1].headers["x-api-key"] == "rag-secret"


def test_build_rejects_an_invalid_section(tmp_path):
    with pytest.raises(ConfigError) as exc:
        build("stories", {"purpose": "", "url": "http://rag:9621"}, app(tmp_path, {}))
    assert "purpose" in str(exc.value)


def test_registry_builds_two_instances_with_separate_tools(monkeypatch, tmp_path):
    monkeypatch.setenv("KP_TEST_RAG_TOKEN", "secret")
    sections = {"stories": section(token_env="KP_TEST_RAG_TOKEN"), "library": section(workspace="papers")}
    specs = [SourceSpec(name, "lightrag", raw, None, name) for name, raw in sections.items()]
    sources = [build_source(spec, app(tmp_path)) for spec in specs]
    assert [type(s).__name__ for s in sources] == ["LightRagSource", "LightRagSource"]
    assert [c.name for s in sources for c in s.capabilities()] == [
        "stories_search",
        "stories_ask",
        "stories_documents",
        "library_search",
        "library_ask",
        "library_documents",
    ]


def test_the_shipped_lock_pins_the_three_operations():
    lock = load_lock(LOCK_PATH)
    assert lock is not None
    assert sorted(lock["tools"]) == sorted(USED_BY) == ["POST /documents/paginated", "POST /query", "POST /query/data"]
    assert "server_version" in lock  # any version, even none: accept may change it


async def test_search_hits_search_in_mix_with_the_configured_budget(fake_lightrag, tmp_path):
    env = await make_source(fake_lightrag, tmp_path, max_tokens=6000).search_hits("Mira Holt")
    assert (fake_lightrag.bodies[-1]["mode"], fake_lightrag.bodies[-1]["max_total_tokens"]) == ("mix", 6000)
    assert {item.meta["kind"] for item in env.items} == {"entity", "relation", "passage"}
    assert all(item.meta.get("indexed") for item in env.items if item.meta["kind"] != "passage")


async def test_lightrag_status_unreachable(fake_lightrag, tmp_path):
    source = make_source(fake_lightrag, tmp_path)
    assert await source.status() == SourceStatus("ready")
    since = datetime(2026, 11, 26, 9, 30, tzinfo=UTC)
    source.drift.failing_since, source.drift.failure = since, "ConnectError"
    assert await source.status() == SourceStatus("unreachable", "ConnectError", since)
