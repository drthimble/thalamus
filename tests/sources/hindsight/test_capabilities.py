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
    assert set(caps) == {"explore", "recall", "reflect", "pages_tree", "pages_search", "pages_read"}
    assert {cap.scope for cap in caps.values()} == {"hindsight:read"}
    assert "hindsight_recall" in caps["explore"].description
    assert "hindsight_explore" in caps["pages_tree"].description  # empty base: where to go instead
    assert "hindsight_pages_tree" in caps["pages_read"].description  # where page ids come from


async def test_pages_tree_lists_pages(hindsight_server):
    url, state = await hindsight_server()
    env = await tools(url)["pages_tree"].handler()
    assert env.trust is Trust.CONVERSATIONAL
    assert [i.ref for i in env.items] == ["kp-ports", "kp-stack"]
    assert state["calls"][-1] == ("get_knowledge_base_tree", None, None)


async def test_pages_tree_of_an_empty_base_is_empty(hindsight_server):
    url, _ = await hindsight_server(pages_tree=[])
    assert (await tools(url)["pages_tree"].handler()).items == []


async def test_pages_search_passes_query_and_limit(hindsight_server):
    url, state = await hindsight_server()
    env = await tools(url)["pages_search"].handler(query="ports", limit=5)
    assert state["calls"][-1] == ("search_knowledge_base", "ports", 5)
    assert env.items[0].content == "Ports about ports"
    assert env.items[0].synthesized


async def test_pages_read_returns_the_page(hindsight_server):
    url, state = await hindsight_server()
    env = await tools(url)["pages_read"].handler(page_id="kp-ports")
    assert state["calls"][-1] == ("get_knowledge_page", "kp-ports", None)
    assert env.items[0].content.startswith("---")
    assert env.items[0].synthesized


async def test_pages_read_of_an_unknown_page_is_a_generic_error(hindsight_server):
    url, _ = await hindsight_server()
    with pytest.raises(SourceError) as exc:
        await tools(url)["pages_read"].handler(page_id="kp-gone")
    assert str(exc.value) == (
        "hindsight get_knowledge_page failed (upstream error); an unknown page_id fails the same way: "
        "use the ref of a hindsight_pages_tree or hindsight_pages_search item"
    )
    assert "not found" not in str(exc.value)


async def test_recall_returns_memories(hindsight_server):
    url, state = await hindsight_server()
    env = await tools(url)["recall"].handler(query="ports", budget="low")
    assert env.source == "hindsight"
    assert env.trust is Trust.CONVERSATIONAL
    assert env.items[0].ref == "m-ports"
    assert env.items[0].meta["date"] == "2026-06-06"
    assert state["calls"][-1] == ("recall", "ports", "low")
    assert state["observations"] == [False]  # the latest individual facts, whatever the bank's default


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
    assert state["observations"] == [True, True]
    assert env.warnings == []


async def test_explore_without_followups_recalls_the_question(hindsight_server):
    url, state = await hindsight_server(
        reflect_result={"text": "Overview", "structured_output": {"summary": "Overview", "queries": []}}
    )
    env = await tools(url)["explore"].handler(question="Q?")
    assert [i.ref for i in env.items] == ["orientation", "m-Q?"]
    assert recall_queries(state) == ["Q?"]
    assert state["observations"] == [True]


async def test_explore_can_leave_out_prefer_observations(hindsight_server):
    url, state = await hindsight_server()
    await tools(url, explore={"prefer_observations": False})["explore"].handler(question="Q?")
    assert state["observations"] == [False]


async def test_explore_caps_the_followups(hindsight_server):
    url, state = await hindsight_server(
        reflect_result={"text": "O", "structured_output": {"summary": "O", "queries": ["a", "b", "c", "d"]}}
    )
    await tools(url, explore={"max_followups": 2})["explore"].handler(question="Q?")
    assert recall_queries(state) == ["a", "b"]


@pytest.mark.parametrize(
    "options,limit,message",
    [
        ({"reflect_delay": 0.6}, "0.2s", None),  # only this case needs the tight limit; the others must not hit it
        ({"reflect_result": {"text": "", "structured_output": {"summary": "", "queries": []}}}, "5s", None),
        ({"reflect_result": {"error": "llm down", "text": ""}}, "5s", "orientation failed; direct recall instead"),
        ({"reflect_result": {"text": "", "structured_output": "not a dict"}}, "5s", None),
    ],
    ids=["timeout", "empty-orientation", "reflect-error", "bad-structured-output"],
)
async def test_explore_falls_back_to_a_direct_recall(hindsight_server, options, limit, message):
    url, state = await hindsight_server(**options)
    env = await tools(url, explore={"timeout": limit})["explore"].handler(question="Q?")
    assert [i.ref for i in env.items] == ["m-Q?"]
    assert not any(i.synthesized for i in env.items)
    assert [w.code for w in env.warnings] == ["explore_degraded"]
    assert recall_queries(state) == ["Q?"]
    if message:  # the notice names the cause plainly, without upstream detail
        assert env.warnings[0].message == message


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
    url, _ = await hindsight_server(reflect_delay=0.5)
    env = await tools(url, timeout="0.2s", explore={"timeout": "5s"})["explore"].handler(question="Q?")
    assert env.items[0].ref == "orientation"
    assert env.warnings == []


async def test_reflect_may_take_longer_than_the_base_timeout(hindsight_server):
    url, _ = await hindsight_server(reflect_delay=0.3, reflect_result={"text": "slow answer"})
    env = await tools(url, timeout="0.1s", reflect_timeout="5s")["reflect"].handler(question="Q?")
    assert env.items[0].content == "slow answer"


@pytest.mark.parametrize(
    ("start", "meta"),
    [
        ("2026-05-17T00:00:00+00:00", {"type": "observation", "date": "2026-05-17", "updated": "2026-07-06"}),
        (None, {"type": "observation", "date": "2026-07-06", "updated": "2026-07-06"}),
    ],
)
def test_memory_item_shows_when_an_observation_was_last_updated(start, meta):
    # Hindsight dates an observation by the period it covers and stamps mentioned_at when it refines it
    memory = {"id": "o", "text": "t", "fact_type": "observation", "occurred_start": start}
    assert memory_item({**memory, "mentioned_at": "2026-07-06T21:04:32+00:00"}).meta == meta


def test_memory_item_tolerates_odd_values():
    item = memory_item({"id": None, "text": None, "tags": ["a", None, 3], "occurred_start": 20260101, "fact_type": None})
    assert item.ref == ""
    assert item.content == ""
    assert item.meta == {"date": "20260101", "tags": "a, 3"}
    assert memory_item({"id": "x", "text": "t", "tags": "abc"}).meta == {}


def test_memory_item_prefers_occurred_start():
    item = memory_item(
        {"id": "x", "text": "t", "occurred_start": "2025-01-02T00:00:00Z", "mentioned_at": "2026-06-06T00:00:00Z"}
    )
    assert item.meta["date"] == "2025-01-02"


async def test_explore_sends_the_orientation_request(hindsight_server):
    url, state = await hindsight_server()
    await tools(url, explore={"max_followups": 2})["explore"].handler(question="Q?")
    args = state["reflect_args"][0]
    assert args["budget"] == "low"
    assert args["max_tokens"] == 800
    assert args["context"]
    assert args["response_schema"]["properties"]["queries"]["maxItems"] == 2


async def test_explore_ignores_malformed_queries(hindsight_server):
    url, state = await hindsight_server(
        reflect_result={"text": "O", "structured_output": {"summary": "O", "queries": "pro"}}
    )
    await tools(url)["explore"].handler(question="Q?")
    assert recall_queries(state) == ["Q?"]


async def test_explore_deduplicates_suggested_queries(hindsight_server):
    url, state = await hindsight_server(
        reflect_result={"text": "O", "structured_output": {"summary": "O", "queries": ["a", "a", "b"]}}
    )
    await tools(url)["explore"].handler(question="Q?")
    assert recall_queries(state) == ["a", "b"]


async def test_explore_reports_partial_failures(hindsight_server):
    url, _ = await hindsight_server(
        fail_recall=lambda q: q == "b",
        reflect_result={"text": "O", "structured_output": {"summary": "O", "queries": ["a", "b"]}},
    )
    env = await tools(url)["explore"].handler(question="Q?")
    assert [i.ref for i in env.items] == ["orientation", "m-a"]
    assert [w.code for w in env.warnings] == ["partial_failure"]
    assert "recall exploded" not in env.warnings[0].message  # upstream detail stays in the log


async def test_reflect_with_empty_answer_is_an_error(hindsight_server):
    url, _ = await hindsight_server(reflect_result={"text": None})
    with pytest.raises(SourceError):
        await tools(url)["reflect"].handler(question="Q?")


async def test_recall_with_bad_shape_is_a_source_error(hindsight_server):
    url, _ = await hindsight_server(memories=lambda q: None)
    with pytest.raises(SourceError):
        await tools(url)["recall"].handler(query="q")
