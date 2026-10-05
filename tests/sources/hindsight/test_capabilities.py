import pytest

from knowledge_proxy.core.envelope import Notice, Trust
from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.hindsight.capabilities import HindsightTools, memory_item
from knowledge_proxy.sources.hindsight.config import HindsightConfig
from knowledge_proxy.sources.hindsight.upstream import HindsightUpstream


def tools(url, warnings=(), **overrides):
    cfg = HindsightConfig(type="hindsight", purpose="Long-term memory.", url=url, **overrides)
    upstream = HindsightUpstream(url, "UPSTREAM-SECRET", cfg.timeout)
    caps = HindsightTools("hindsight", cfg, upstream, lambda: list(warnings)).capabilities()
    return {cap.name.removeprefix("hindsight_"): cap for cap in caps}


def shared_memories(query):
    return [{"id": f"m-{query}", "text": f"about {query}"}, {"id": "m-shared", "text": "shared"}]


def recall_queries(state):
    return sorted(q for kind, q, _ in state["calls"] if kind == "recall")


def test_memory_item_maps_fields():
    item = memory_item(
        {
            "id": "abc",
            "text": "Thimo picked option A.",
            "fact_type": "world",
            "occurred_start": None,
            "mentioned_at": "2026-06-06T20:29:29+00:00",
            "document_id": "claude-code:x",
            "tags": ["a", "b"],
        }
    )
    assert item.ref == "abc"
    assert item.content == "Thimo picked option A."
    assert item.meta == {"type": "world", "date": "2026-06-06", "tags": "a, b", "document": "claude-code:x"}


def test_names_scopes_and_descriptions():
    caps = tools("http://unused/mcp")
    assert set(caps) == {"explore", "recall", "reflect"}
    assert {cap.scope for cap in caps.values()} == {"hindsight:read"}
    assert "hindsight_recall" in caps["explore"].description


async def test_recall_returns_memories(hindsight_server):
    url, state = await hindsight_server()
    env = await tools(url)["recall"].handler(query="ports", budget="low")
    assert env.source == "hindsight"
    assert env.trust is Trust.CONVERSATIONAL
    assert env.items[0].ref == "m-ports"
    assert env.items[0].meta["date"] == "2026-06-06"
    assert state["calls"][-1] == ("recall", "ports", "low")


async def test_reflect_returns_a_synthesized_item(hindsight_server):
    url, state = await hindsight_server(reflect_result={"text": "You prefer small services."})
    env = await tools(url)["reflect"].handler(question="What do I prefer?", budget="mid")
    assert env.items[0].content == "You prefer small services."
    assert env.items[0].synthesized
    assert state["calls"][-1] == ("reflect", "What do I prefer?", "mid")


async def test_warnings_from_the_source_are_attached(hindsight_server):
    url, _ = await hindsight_server()
    env = await tools(url, warnings=[Notice("upstream_drift", "update due")])["recall"].handler(query="q")
    assert [w.code for w in env.warnings] == ["upstream_drift"]


async def test_explore_orients_then_recalls_only_the_followups(hindsight_server):
    url, state = await hindsight_server(
        memories=shared_memories,
        reflect_result={
            "text": "Overview text",
            "structured_output": {"summary": "Overview", "queries": ["detail a", "detail b"]},
        },
    )
    env = await tools(url)["explore"].handler(question="What about the proxy?")
    assert [i.ref for i in env.items] == ["orientation", "m-detail a", "m-shared", "m-detail b"]
    assert env.items[0].synthesized
    assert env.items[0].content == "Overview"
    assert state["calls"][0][0] == "reflect"
    assert recall_queries(state) == ["detail a", "detail b"]
    assert all(budget == "mid" for kind, _, budget in state["calls"] if kind == "recall")
    assert env.warnings == []


async def test_explore_without_followups_recalls_the_question(hindsight_server):
    url, state = await hindsight_server(
        reflect_result={"text": "Overview", "structured_output": {"summary": "Overview", "queries": []}}
    )
    env = await tools(url)["explore"].handler(question="Q?")
    assert [i.ref for i in env.items] == ["orientation", "m-Q?"]
    assert recall_queries(state) == ["Q?"]


async def test_explore_caps_the_followups(hindsight_server):
    url, state = await hindsight_server(
        reflect_result={"text": "O", "structured_output": {"summary": "O", "queries": ["a", "b", "c", "d"]}}
    )
    await tools(url, explore={"max_followups": 2})["explore"].handler(question="Q?")
    assert recall_queries(state) == ["a", "b"]


@pytest.mark.parametrize(
    "options",
    [
        {"reflect_delay": 2.0},
        {"reflect_result": {"text": "", "structured_output": {"summary": "", "queries": []}}},
        {"reflect_result": {"error": "llm down", "text": ""}},
    ],
    ids=["timeout", "empty-orientation", "reflect-error"],
)
async def test_explore_falls_back_to_a_direct_recall(hindsight_server, options):
    url, state = await hindsight_server(**options)
    env = await tools(url, explore={"timeout": "0.5s"})["explore"].handler(question="Q?")
    assert [i.ref for i in env.items] == ["m-Q?"]
    assert not any(i.synthesized for i in env.items)
    assert [w.code for w in env.warnings] == ["explore_degraded"]
    assert recall_queries(state) == ["Q?"]


async def test_explore_fails_when_everything_fails(hindsight_server):
    url, _ = await hindsight_server(fail_recall=True, reflect_result={"error": "llm down", "text": ""})
    with pytest.raises(SourceError):
        await tools(url)["explore"].handler(question="Q?")


async def test_explore_keeps_the_orientation_when_recalls_fail(hindsight_server):
    url, _ = await hindsight_server(fail_recall=True)
    env = await tools(url)["explore"].handler(question="Q?")
    assert [i.ref for i in env.items] == ["orientation"]
    assert [w.code for w in env.warnings] == ["partial_failure"]


async def test_explore_waits_for_a_reflect_slower_than_the_base_timeout(hindsight_server):
    url, _ = await hindsight_server(reflect_delay=1.0)
    env = await tools(url, timeout="0.5s", explore={"timeout": "5s"})["explore"].handler(question="Q?")
    assert env.items[0].ref == "orientation"
    assert env.warnings == []


async def test_reflect_may_take_longer_than_the_base_timeout(hindsight_server):
    url, _ = await hindsight_server(reflect_delay=1.0, reflect_result={"text": "slow answer"})
    env = await tools(url, timeout="0.5s", reflect_timeout="5s")["reflect"].handler(question="Q?")
    assert env.items[0].content == "slow answer"
