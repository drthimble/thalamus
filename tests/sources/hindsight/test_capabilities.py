import pytest

from thalamus.core.envelope import Notice, Trust
from thalamus.core.source import SourceError
from thalamus.sources.hindsight.capabilities import HindsightTools
from thalamus.sources.hindsight.config import HindsightConfig
from thalamus.sources.hindsight.upstream import HindsightUpstream


def tools(url, warnings=(), **overrides):
    cfg = HindsightConfig(purpose="Long-term memory.", url=url, **overrides)
    upstream = HindsightUpstream(url, "UPSTREAM-SECRET", cfg.timeout)
    caps = HindsightTools("hindsight", cfg, upstream, lambda: list(warnings)).capabilities()
    return {cap.name.removeprefix("hindsight_"): cap for cap in caps}


def shared_memories(query):
    return [{"id": f"m-{query}", "text": f"about {query}"}, {"id": "m-shared", "text": "shared"}]


def recall_queries(state):
    return sorted(q for kind, q, _ in state["calls"] if kind == "recall")


def test_names_scopes_and_descriptions():
    caps = tools("http://unused/mcp")
    assert set(caps) == {"explore", "recall", "reflect", "pages_tree", "pages_search", "pages_read"}
    assert {cap.scope for cap in caps.values()} == {"hindsight:read"}
    assert "hindsight_recall" in caps["explore"].description
    assert "hindsight_explore" in caps["pages_tree"].description  # empty base: where to go instead
    assert "hindsight_pages_tree" in caps["pages_read"].description  # where page ids come from
    assert "sources=true" in caps["recall"].description
    assert "where Hindsight has them, until (end of the period)" in caps["recall"].description
    assert "context (the occasion it was noted in)" in caps["recall"].description
    assert "sources=true" in caps["reflect"].description
    assert "hindsight_pages_read" in caps["reflect"].description  # evidence refs are no page ids


async def test_pages_tree_lists_pages(hindsight_server):
    url, state = await hindsight_server()
    env = await tools(url)["pages_tree"].handler()
    assert env.trust is Trust.CONVERSATIONAL
    assert [i.ref for i in env.items] == ["kp-ports", "kp-stack"]
    assert state["calls"][-1] == ("get_page_tree", None, None)


async def test_pages_tree_of_an_empty_base_is_empty(hindsight_server):
    url, _ = await hindsight_server(pages_tree=[])
    assert (await tools(url)["pages_tree"].handler()).items == []


async def test_pages_search_passes_query_and_limit(hindsight_server):
    url, state = await hindsight_server()
    env = await tools(url)["pages_search"].handler(query="ports", limit=5)
    assert state["calls"][-1] == ("search_pages", "ports", 5)
    assert env.items[0].content == "Ports about ports"
    assert env.items[0].synthesized


async def test_pages_read_returns_the_page(hindsight_server):
    url, state = await hindsight_server()
    env = await tools(url)["pages_read"].handler(page_id="kp-ports")
    assert state["calls"][-1] == ("get_page", "kp-ports", None)
    assert env.items[0].content.startswith("---")
    assert env.items[0].synthesized


async def test_pages_read_of_an_unknown_page_is_a_generic_error(hindsight_server):
    url, _ = await hindsight_server()
    with pytest.raises(SourceError) as exc:
        await tools(url)["pages_read"].handler(page_id="kp-gone")
    assert str(exc.value) == (
        "hindsight get_page failed (upstream error); an unknown page_id fails the same way: "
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


@pytest.mark.parametrize(
    ("queries", "explore", "recalled"),
    [
        ([], {}, ["Q?"]),  # no follow-ups: the question itself
        (["a", "b", "c", "d"], {"max_followups": 2}, ["a", "b"]),
        ("pro", {}, ["Q?"]),  # malformed: as if there were none
        (["a", "a", "b"], {}, ["a", "b"]),  # a duplicate is recalled once
    ],
    ids=["no-followups", "capped", "malformed", "duplicates"],
)
async def test_explore_recalls_the_usable_followups_else_the_question(hindsight_server, queries, explore, recalled):
    url, state = await hindsight_server(
        reflect_result={"text": "O", "structured_output": {"summary": "O", "queries": queries}}
    )
    env = await tools(url, explore=explore)["explore"].handler(question="Q?")
    assert [i.ref for i in env.items] == ["orientation", *(f"m-{query}" for query in recalled)]
    assert recall_queries(state) == recalled
    assert state["observations"] == [True] * len(recalled)


async def test_explore_can_leave_out_prefer_observations(hindsight_server):
    url, state = await hindsight_server()
    await tools(url, explore={"prefer_observations": False})["explore"].handler(question="Q?")
    assert state["observations"] == [False]


@pytest.mark.parametrize(
    "options,message",
    [
        ({"reflect_result": {"text": "", "structured_output": {"summary": "", "queries": []}}}, None),
        # a timeout fails the reflect call like this upstream error does (test_call_deadline_is_enforced)
        ({"reflect_result": {"error": "llm down", "text": ""}}, "orientation failed; direct recall instead"),
        ({"reflect_result": {"text": "", "structured_output": "not a dict"}}, None),
    ],
    ids=["empty-orientation", "reflect-error", "bad-structured-output"],
)
async def test_explore_falls_back_to_a_direct_recall(hindsight_server, options, message):
    url, state = await hindsight_server(**options)
    env = await tools(url)["explore"].handler(question="Q?")
    assert [i.ref for i in env.items] == ["m-Q?"]
    assert not any(i.synthesized for i in env.items)
    assert [w.code for w in env.warnings] == ["explore_degraded"]
    assert recall_queries(state) == ["Q?"]
    if message:  # the notice names the cause plainly, without upstream detail
        assert env.warnings[0].message == message


async def test_explore_fails_when_everything_fails(hindsight_server):
    url, _ = await hindsight_server(fail_recall=True, reflect_result={"error": "llm down", "text": ""})
    with pytest.raises(SourceError, match=r"^hindsight recall failed \(upstream error\)$"):
        await tools(url)["explore"].handler(question="Q?")


async def test_explore_keeps_the_orientation_when_recalls_fail(hindsight_server):
    url, _ = await hindsight_server(fail_recall=True)
    env = await tools(url)["explore"].handler(question="Q?")
    assert [i.ref for i in env.items] == ["orientation"]
    assert [w.code for w in env.warnings] == ["partial_failure"]


async def test_every_call_gets_the_timeout_of_its_capability(hindsight_server, monkeypatch):
    url, _ = await hindsight_server()
    timeouts = []
    call = HindsightUpstream.call

    async def recording(self, tool, arguments, timeout):
        timeouts.append((tool, timeout))
        return await call(self, tool, arguments, timeout)

    monkeypatch.setattr(HindsightUpstream, "call", recording)
    caps = tools(url, timeout="11s", reflect_timeout="22s", explore={"timeout": "33s"})
    await caps["recall"].handler(query="q")
    await caps["reflect"].handler(question="Q?")
    await caps["explore"].handler(question="Q?")  # orientation, then one recall of its follow-up
    await caps["pages_tree"].handler()
    await caps["pages_search"].handler(query="q")
    await caps["pages_read"].handler(page_id="kp-ports")
    assert timeouts == [
        ("recall", 11.0),
        ("reflect", 22.0),
        ("reflect", 33.0),
        ("recall", 11.0),
        ("get_page_tree", 11.0),
        ("search_pages", 11.0),
        ("get_page", 11.0),
    ]


async def test_explore_sends_the_orientation_request(hindsight_server):
    url, state = await hindsight_server()
    await tools(url, explore={"max_followups": 2})["explore"].handler(question="Q?")
    args = state["reflect_args"][0]
    assert args["budget"] == "low"
    assert args["max_tokens"] == 800
    assert args["context"]
    assert args["response_schema"]["properties"]["queries"]["maxItems"] == 2
    assert args["include_based_on"] is None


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
    with pytest.raises(SourceError, match="^hindsight reflect returned an empty answer$"):
        await tools(url)["reflect"].handler(question="Q?")


async def test_recall_with_bad_shape_is_a_source_error(hindsight_server):
    url, _ = await hindsight_server(memories=lambda q: None)
    with pytest.raises(SourceError, match="^hindsight recall returned no result list$"):
        await tools(url)["recall"].handler(query="q")


SOURCED = [{"id": "o-1", "text": "obs", "fact_type": "observation", "source_fact_ids": ["f-1"]}]
FACT = {"f-1": {"id": "f-1", "text": "fact", "fact_type": "world", "document_id": "hermes:abc"}}


async def test_recall_without_sources_asks_for_none(hindsight_server):
    url, state = await hindsight_server()
    await tools(url)["recall"].handler(query="q")
    assert state["source_args"] == [(None, None)]


async def test_recall_with_sources_returns_the_facts_behind_observations(hindsight_server):
    url, state = await hindsight_server(memories=lambda q: SOURCED, source_facts=FACT)
    env = await tools(url, sources_max_tokens=1000)["recall"].handler(query="q", sources=True)
    assert state["source_args"] == [(True, 1000)]
    assert state["observations"] == [False]  # sources change what results bring, not which results come
    assert [(i.ref, i.meta.get("sources"), i.meta.get("source_of")) for i in env.items] == [
        ("o-1", "f-1", None),
        ("f-1", None, "o-1"),
    ]
    assert env.warnings == []


@pytest.mark.parametrize("inline", [False, True])  # Hindsight from 1.3.2 on, and before
async def test_recall_names_the_context_of_results_and_sources(hindsight_server, inline):
    results = [*SOURCED, *({"id": i, "text": i, "context": "standup"} for i in ("w-1", "w-2"))]
    facts = {"f-1": {**FACT["f-1"], "context": "review"}}
    url, _ = await hindsight_server(memories=lambda q: results, source_facts=facts, inline_contexts=inline)
    env = await tools(url)["recall"].handler(query="q", sources=True)
    expected = {"o-1": None, "w-1": "standup", "w-2": "standup", "f-1": "review"}
    assert {i.ref: i.meta.get("context") for i in env.items} == expected


async def test_explore_names_the_context_of_its_memories(hindsight_server):
    memory = {"id": "w-1", "text": "t", "context": "standup"}
    url, _ = await hindsight_server(memories=lambda q: [memory])
    env = await tools(url)["explore"].handler(question="Q?")
    assert [(i.ref, i.meta.get("context")) for i in env.items] == [("orientation", None), ("w-1", "standup")]


async def test_recall_tolerates_a_context_ref_without_its_text(hindsight_server):
    memory = {"id": "w-1", "text": "t", "context_ref": "c9"}
    url, _ = await hindsight_server(memories=lambda q: [memory], inline_contexts=True)  # sent as is, no `contexts`
    env = await tools(url)["recall"].handler(query="q")
    assert [(i.ref, i.meta) for i in env.items] == [("w-1", {})]


async def test_recall_warns_when_hindsight_cut_the_sources(hindsight_server):
    url, _ = await hindsight_server(memories=lambda q: SOURCED, source_facts={}, sources_truncated=True)
    env = await tools(url)["recall"].handler(query="q", sources=True)
    assert [w.code for w in env.warnings] == ["truncated"]
    message = env.warnings[0].message
    assert "setting sources_max_tokens=4096" in message  # not a tool parameter
    assert "proxy" not in message
    assert "narrower query or a smaller max_tokens" in message  # what the agent itself can do


def scored(*scores):
    return lambda q: [{"id": f"{q}-{n}", "text": "t", "scores": {"reranker": s}} for n, s in enumerate(scores)]


@pytest.mark.parametrize(
    ("scores", "overrides", "weak"),
    [
        ((0.02, 0.09), {}, True),
        ((0.02, 0.1), {}, False),  # one memory fits
        ((0.2,), {"weak_below": 0.3}, True),
        ((0.0,), {"weak_below": 0}, False),  # switched off
        ((), {}, False),  # an empty result says it already
        ((None, None), {}, False),  # Hindsight without a reranker
        ((0.02, None), {}, False),  # not every memory was judged
    ],
)
@pytest.mark.parametrize("sources", [False, True])
async def test_recall_says_when_no_memory_fits(hindsight_server, scores, overrides, weak, sources):
    url, _ = await hindsight_server(memories=scored(*scores))
    env = await tools(url, **overrides)["recall"].handler(query="q", sources=sources)
    assert [w.code for w in env.warnings] == (["weak_matches"] if weak else [])
    assert len(env.items) == len(scores)  # nothing is cut


async def test_the_weak_matches_notice_names_score_and_setting(hindsight_server):
    url, _ = await hindsight_server(memories=scored(0.024, 0.01))
    [notice] = (await tools(url)["recall"].handler(query="q")).warnings
    assert "best reranker score 0.02" in notice.message
    assert "setting weak_below=0.1" in notice.message


@pytest.mark.parametrize(("best", "weak"), [(0.05, True), (0.8, False)])
async def test_explore_judges_its_recalls_together(hindsight_server, best, weak):
    answer = {"text": "s", "structured_output": {"summary": "s", "queries": ["a", "b"]}}
    memories = lambda q: scored(best if q == "b" else 0.01)(q)
    url, _ = await hindsight_server(memories=memories, reflect_result=answer)
    env = await tools(url)["explore"].handler(question="Q?")
    assert [w.code for w in env.warnings] == (["weak_matches"] if weak else [])
    assert len(env.items) == 3  # the orientation and both memories


async def test_explore_never_asks_for_sources(hindsight_server):
    url, state = await hindsight_server()
    await tools(url)["explore"].handler(question="Q?")
    assert set(state["source_args"]) == {(None, None)}


async def test_reflect_without_sources_asks_for_no_evidence(hindsight_server):
    based_on = {"world": [{"id": "w-1", "text": "fact", "fact_type": "world"}]}  # even if Hindsight sent it unasked
    url, state = await hindsight_server(reflect_result={"text": "answer", "based_on": based_on})
    env = await tools(url)["reflect"].handler(question="Q?")
    assert state["reflect_args"][-1]["include_based_on"] is None
    assert [i.ref for i in env.items] == ["reflect"]


async def test_reflect_with_sources_lists_its_evidence_after_the_answer(hindsight_server):
    based_on = {
        "world": [{"id": "w-1", "text": "fact", "fact_type": "world"}],
        "directives": [{"id": "d", "name": "n", "content": "c"}],
    }
    url, state = await hindsight_server(reflect_result={"text": "answer", "based_on": based_on})
    env = await tools(url)["reflect"].handler(question="Q?", sources=True)
    assert state["reflect_args"][-1]["include_based_on"] is True
    assert [(i.ref, i.synthesized) for i in env.items] == [("reflect", True), ("w-1", False)]
