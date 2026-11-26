from typing import get_args, get_type_hints

import pytest
from fake_lightrag import NOVEL, RULES, document, documents_reply

from thalamus.core.envelope import Notice
from thalamus.core.source import SourceError
from thalamus.sources.lightrag.capabilities import LightRagTools, budget, day
from thalamus.sources.lightrag.config import LightRagConfig
from thalamus.sources.lightrag.upstream import LightRagUpstream


def tools(fake, warnings=list, **overrides):
    cfg = LightRagConfig(**{"purpose": "p", "url": "http://rag:9621", **overrides})
    return LightRagTools("stories", cfg, LightRagUpstream(cfg.url, "RAG-KEY", None, fake.transport()), warnings)


def as_rows(env):
    return [(i.ref, i.title, i.content, i.synthesized, i.meta) for i in env.items]


async def test_search_maps_entities_relations_and_passages(fake_lightrag):
    env = await tools(fake_lightrag).search("Wie sieht Mira Holt aus?")
    assert env.source == "stories"
    assert env.trust.value == "selected"
    assert as_rows(env) == [
        (
            "entity:Mira Holt",
            "Mira Holt",
            "Mira Holt is a tall archivist with grey eyes.\nShe wears a green coat.",
            True,
            {"kind": "entity", "type": "person", "files": f"{NOVEL}; {RULES}", "indexed": "2026-10-08"},
        ),
        (
            "entity:Glass Tower",
            "Glass Tower",
            "A tower of green glass at the edge of the moor.",
            True,
            {"kind": "entity", "type": "location", "files": NOVEL, "indexed": "2026-10-07"},
        ),
        (
            "relation:Mira Holt→Glass Tower",
            "Mira Holt → Glass Tower",
            "Mira Holt guards the Glass Tower.",
            True,
            {"kind": "relation", "keywords": "Wache,Ort", "files": NOVEL, "indexed": "2026-10-08"},
        ),
        (
            "chunk-1",
            NOVEL,
            "### 3. The archive\n\nMira Holt pushed the heavy door open.",
            False,
            {"kind": "passage", "file": NOVEL},
        ),
        ("chunk-2", RULES, "Rule 12: an archivist may carry one lantern.", False, {"kind": "passage", "file": RULES}),
    ]
    assert env.warnings == []


async def test_search_sends_mode_and_the_budget(fake_lightrag):
    await tools(fake_lightrag).search("Wie sieht Mira aus?", mode="local")
    assert fake_lightrag.bodies[-1] == {
        "query": "Wie sieht Mira aus?",
        "mode": "local",
        "max_total_tokens": 8000,
        "max_entity_tokens": 1600,
        "max_relation_tokens": 2133,
    }
    await tools(fake_lightrag, max_tokens=3000).search("Mira Holt")
    assert fake_lightrag.bodies[-1]["max_total_tokens"] == 3000
    await tools(fake_lightrag).search("Mira Holt", max_tokens=300)
    assert {k: v for k, v in fake_lightrag.bodies[-1].items() if k.startswith("max_")} == budget(300)


async def test_search_cuts_a_first_result_longer_than_the_whole_budget(fake_lightrag):
    env = await tools(fake_lightrag).search("Mira Holt", max_tokens=5)  # cap 20 characters
    assert [(i.ref, i.content) for i in env.items] == [("entity:Mira Holt", "Mira Holt is a tall…")]
    assert env.warnings[0].message == "4 of 5 results left out, the first one shortened (size limit max_tokens=5)"


def test_budget_follows_lightrags_default_shares():
    assert budget(30000) == {"max_total_tokens": 30000, "max_entity_tokens": 6000, "max_relation_tokens": 8000}
    assert budget(1) == {"max_total_tokens": 1, "max_entity_tokens": 1, "max_relation_tokens": 1}


async def test_search_size_cap_drops_results_from_the_end_with_a_notice(fake_lightrag):
    env = await tools(fake_lightrag).search("Mira Holt", max_tokens=20)  # cap 80 characters of content
    assert [i.ref for i in env.items] == ["entity:Mira Holt"]
    assert [(n.code, n.message) for n in env.warnings] == [
        ("truncated", "4 of 5 results left out (size limit max_tokens=20)")
    ]


async def test_search_skips_entries_without_the_needed_fields(fake_lightrag):
    found = fake_lightrag.data["data"]
    found["entities"] = [None, {"entity_name": "", "description": "d"}, {"entity_name": "X"}, found["entities"][1]]
    found["relationships"] = [{"src_id": "a", "description": "no target"}, "text"]
    found["chunks"] = [{"content": "no id"}, {"chunk_id": "c", "content": "  "}, found["chunks"][1]]
    env = await tools(fake_lightrag).search("Mira Holt")
    assert [i.ref for i in env.items] == ["entity:Glass Tower", "chunk-2"]


async def test_search_without_data_is_empty(fake_lightrag):
    fake_lightrag.data = {"status": "success", "message": "no context", "data": {}}
    assert (await tools(fake_lightrag).search("Mira Holt")).items == []


async def test_search_without_hits_is_empty_not_an_error(fake_lightrag, caplog):
    # LightRAG 1.5.7 answers a query that finds no context with HTTP 200 and status "failure".
    fake_lightrag.data = {
        "status": "failure",
        "message": "Query returned no results",
        "data": {},
        "metadata": {"failure_reason": "no_results", "mode": "mix"},
    }
    env = await tools(fake_lightrag).search("Mira Holt")
    assert env.items == []
    assert env.warnings == []
    assert "reported a failure" not in caplog.text


async def test_search_failure_status_is_an_upstream_error(fake_lightrag, caplog):
    fake_lightrag.data = {"status": "failure", "message": "storage at http://10.0.0.5 is down", "data": {}}
    with pytest.raises(SourceError) as exc:
        await tools(fake_lightrag).search("Mira Holt")
    assert str(exc.value) == "lightrag search failed (upstream error)"
    assert "lightrag search reported a failure" in caplog.text
    assert "10.0.0.5" not in caplog.text  # LightRAG's text only with `[server] log_queries`


@pytest.mark.parametrize("call", ["search", "ask"])
async def test_short_queries_are_refused_before_any_request(fake_lightrag, call):
    with pytest.raises(SourceError) as exc:
        await getattr(tools(fake_lightrag), call)("  ab ")
    assert str(exc.value) == "query too short: LightRAG needs at least 3 characters"
    assert fake_lightrag.requests == []


async def test_ask_returns_one_synthesized_answer_with_its_files(fake_lightrag):
    env = await tools(fake_lightrag).ask("Wie sieht Mira Holt aus?", mode="naive")
    assert as_rows(env) == [
        (
            "answer",
            "Answer",
            "Mira Holt is tall, has grey eyes and wears a green coat.",
            True,
            {"files": f"{NOVEL}; {RULES}", "mode": "naive"},
        )
    ]
    body = {"query": "Wie sieht Mira Holt aus?", "mode": "naive", "include_references": True}
    assert fake_lightrag.bodies[-1] == body


async def test_ask_without_an_answer_fails(fake_lightrag):
    fake_lightrag.ask = {"response": "  ", "references": []}
    with pytest.raises(SourceError) as exc:
        await tools(fake_lightrag).ask("Mira Holt")
    assert str(exc.value) == "lightrag ask returned an empty answer"


async def test_documents_lists_file_status_size_and_title_page(fake_lightrag):
    failed = document(RULES, status="failed", chunks_count=None, error_msg="internal at 10.0.0.5")
    fake_lightrag.documents = documents_reply([document(NOVEL), failed])
    env = await tools(fake_lightrag).documents()
    assert fake_lightrag.bodies[-1] == {"page": 1, "page_size": 200, "sort_field": "file_path", "sort_direction": "asc"}
    assert as_rows(env) == [
        (
            NOVEL,
            NOVEL,
            "# Glass Tower (novel)\n\nA. N. Author\n\nHamburg 2014...",
            False,
            {"status": "processed", "chars": 433543, "chunks": 82, "indexed": "2026-10-08"},
        ),
        (
            RULES,
            RULES,
            "# Glass Tower - Rules\n\nA. N. Author\n\nHamburg 2014...",
            False,
            {"status": "failed", "chars": 433543, "indexed": "2026-10-08"},
        ),
    ]
    assert "10.0.0.5" not in str(env.items)  # an upstream error_msg may carry internals and never reaches the items


async def test_documents_beyond_one_page_add_a_notice(fake_lightrag):
    fake_lightrag.documents = documents_reply(has_next=True)
    env = await tools(fake_lightrag).documents()
    assert [n.code for n in env.warnings] == ["truncated"]
    assert "first 200" in env.warnings[0].message


async def test_documents_without_a_list_is_an_upstream_error(fake_lightrag):
    fake_lightrag.documents = {"detail": "nope"}
    with pytest.raises(SourceError) as exc:
        await tools(fake_lightrag).documents()
    assert str(exc.value) == "lightrag documents failed (upstream error)"


async def test_the_drift_notice_rides_on_every_answer(fake_lightrag):
    drift = [Notice("upstream_drift", "Upstream tools changed (POST /query): facade update due")]
    t = tools(fake_lightrag, warnings=lambda: list(drift))
    for env in [await t.search("Mira Holt"), await t.ask("Mira Holt"), await t.documents()]:
        assert [n.code for n in env.warnings] == ["upstream_drift"]


def test_capabilities_names_scopes_timeouts_and_modes(fake_lightrag):
    caps = tools(fake_lightrag, timeout="20s", ask_timeout="90s").capabilities()
    assert [(c.name, c.scope, c.timeout) for c in caps] == [
        ("stories_search", "stories:read", 25.0),
        ("stories_ask", "stories:read", 95.0),
        ("stories_documents", "stories:read", 25.0),
    ]
    for cap in caps[:2]:
        assert get_args(get_type_hints(cap.handler, include_extras=True)["mode"]) == (
            "local",
            "global",
            "hybrid",
            "naive",
            "mix",
        )
    assert "stories_search" in caps[1].description  # ask points to the faster tool


@pytest.mark.parametrize(
    "value,expected",
    [
        (1791455289, "2026-10-08"),
        (1791368889.5, "2026-10-07"),
        ("2026-10-08T10:37:24.854978+00:00", "2026-10-08"),
        ("yesterday", None),
        (True, None),
        (10**20, None),
        (None, None),
    ],
)
def test_day_of_lightrag_timestamps(value, expected):
    assert day(value) == expected
