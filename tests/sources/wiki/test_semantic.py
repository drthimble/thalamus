import asyncio
from array import array

import pytest

from knowledge_proxy.core.semantic import SemanticError
from knowledge_proxy.sources.wiki.index import SectionIndex
from knowledge_proxy.sources.wiki.semantic import EmbeddingCache, embed_text


async def test_embed_batches_and_concurrency(make_semantic, fake_tei):
    semantic = make_semantic(batch_size=8, max_concurrent=2)
    fake_tei.delay = 0.05
    vectors = await semantic.tei.embed([f"text {i}" for i in range(40)], timeout=5)
    assert len(vectors) == 40 and isinstance(vectors[0], array)
    assert [n for _, n in fake_tei.requests] == [8, 8, 8, 8, 8]
    assert fake_tei.max_active == 2


async def test_rerank_aligns_scores_across_batches(make_semantic, fake_tei):
    semantic = make_semantic()
    texts = ["something else"] * 35 + ["Apfelbaum schneiden"] + ["something else"] * 4  # relevant one: 2nd batch
    scores = await semantic.tei.rerank("apple tree pruning", texts, timeout=5)
    assert sorted(n for _, n in fake_tei.requests) == [8, 32]
    assert scores[35] == pytest.approx(1.0)
    assert max(scores[:35] + scores[36:]) < 0.5


@pytest.mark.parametrize(
    "setup",
    [
        lambda fake: fake.down.add("embed"),  # 503
        lambda fake: setattr(fake, "delay", 1.0),  # slower than the timeout
    ],
)
async def test_tei_failures_become_semantic_errors(make_semantic, fake_tei, setup):
    setup(fake_tei)
    with pytest.raises(SemanticError) as exc:
        await make_semantic().tei.embed(["x"], timeout=0.2)
    assert str(exc.value) == "tei embed failed"


async def test_batch_size_above_the_server_limit_fails(make_semantic, fake_tei):
    with pytest.raises(SemanticError):
        await make_semantic(batch_size=64).tei.embed(["x"] * 40, timeout=5)
    assert fake_tei.requests == [("embed", 40)]


@pytest.mark.parametrize(
    "endpoint,reply",
    [
        ("embed", [[0.1]]),  # one vector for two texts
        ("embed", {"error": "x"}),
        ("embed", [["a", "b"], [1.0]]),
        ("rerank", {"results": [{"index": 5, "relevance_score": 1.0}]}),
        ("rerank", {"results": [{"index": 0}]}),
        ("rerank", "nope"),
        ("rerank", [{"index": 0, "relevance_score": 1.0}]),  # TEI's bare list: not the llama.cpp shape
        ("rerank", {"results": [{"index": 0, "relevance_score": 1.0}, {"index": 0, "relevance_score": 0.5}]}),  # dup
    ],
)
async def test_unexpected_shapes_become_semantic_errors(make_semantic, fake_tei, endpoint, reply):
    fake_tei.reply = reply
    tei = make_semantic().tei
    with pytest.raises(SemanticError):
        if endpoint == "embed":
            await tei.embed(["a", "b"], 5)
        else:
            await tei.rerank("q", ["a"], 5)


async def test_model_is_fetched_once(make_semantic, fake_tei):
    semantic = make_semantic()
    assert await semantic.tei.model(5) == "fake/bge-m3"
    assert await semantic.tei.model(5) == "fake/bge-m3"
    assert fake_tei.count("info") == 1


async def test_fill_reuses_the_cache(make_semantic, fake_tei, index, tmp_path):
    first = make_semantic()
    first.use(index)
    await first.fill(index)
    assert len(first.vectors) == len(index.sections)
    embedded = sum(n for e, n in fake_tei.requests if e == "embed")
    assert embedded == len({embed_text(p, s) for p, s in index.sections})
    second = make_semantic()  # a restarted process: same cache file, new client
    second.use(index)
    await second.fill(index)
    assert len(second.vectors) == len(index.sections)
    assert fake_tei.count("embed") == 1  # no new embed request


async def test_a_slow_fill_keeps_its_progress(make_semantic, fake_tei, index):
    semantic = make_semantic(batch_size=2, max_concurrent=1, index_timeout="100ms")
    semantic.use(index)
    fake_tei.delay = 0.03  # every request fits the timeout, the whole fill does not
    await semantic.fill(index)
    assert len(semantic.vectors) == len(index.sections)


async def test_an_unwritable_cache_does_not_stop_the_fill(make_semantic, index, tmp_path):
    path = tmp_path / "readonly.sqlite"
    cache = EmbeddingCache(path)
    cache.put({})  # creates the file
    cache.close()
    path.chmod(0o444)
    try:
        semantic = make_semantic(cache=path)
        semantic.use(index)
        await semantic.fill(index)
        assert len(semantic.vectors) == len(index.sections)
    finally:
        path.chmod(0o644)


async def test_rerank_and_embed_send_their_own_request_shapes(make_semantic, fake_tei):
    tei = make_semantic().tei
    await tei.embed(["a"], 5)
    await tei.rerank("q", ["a", "b"], 5)  # the fake only serves POST /v1/rerank
    assert fake_tei.bodies == [{"inputs": ["a"], "truncate": True}, {"query": "q", "documents": ["a", "b"]}]


async def test_rerank_posts_to_rerank_url_as_given(make_semantic, fake_tei):
    await make_semantic(rerank_url="http://tei:30009/v1/rerank").tei.rerank("q", ["a"], 5)  # the full endpoint
    assert fake_tei.count("rerank") == 1


async def test_rerank_names_the_model_when_configured(make_semantic, fake_tei):
    await make_semantic(rerank_model="bge-reranker-v2-m3").tei.rerank("q", ["a"], 5)  # LiteLLM routes by model
    assert fake_tei.bodies == [{"model": "bge-reranker-v2-m3", "query": "q", "documents": ["a"]}]


async def test_the_rerank_key_goes_only_to_rerank_requests(make_semantic, fake_tei):
    fake_tei.api_key = "rr-key"  # the reranker only answers with this key; embed and info are open
    tei = make_semantic(rerank_token="rr-key").tei
    await tei.model(5)
    await tei.embed(["a"], 5)
    await tei.rerank("q", ["a"], 5)
    assert dict(fake_tei.auth) == {"info": [None], "embed": [None], "rerank": ["Bearer rr-key"]}


async def test_rerank_without_a_key_sends_no_authorization(make_semantic, fake_tei):
    await make_semantic().tei.rerank("q", ["a"], 5)
    assert fake_tei.auth["rerank"] == [None]


@pytest.mark.parametrize(
    "setup",
    [
        lambda fake: setattr(fake, "api_key", "server-key"),  # 401: the key does not match
        lambda fake: fake.down.add("rerank"),  # 503
    ],
)
async def test_a_failing_rerank_does_not_leak_the_key(make_semantic, fake_tei, caplog, setup):
    setup(fake_tei)
    tei = make_semantic(rerank_token="leaky-key-123").tei
    with pytest.raises(SemanticError) as exc:
        await tei.rerank("q", ["a"], 5)
    assert str(exc.value) == "tei rerank failed"
    assert fake_tei.auth["rerank"] == ["Bearer leaky-key-123"]  # the key was sent ...
    assert "tei rerank failed: " in caplog.text  # ... the details were logged, but not the key
    seen = " ".join([caplog.text, repr(exc.value), repr(exc.value.__cause__), repr(tei)])
    assert "leaky-key-123" not in seen


def test_cache_key_includes_the_model(tmp_path):
    cache = EmbeddingCache(tmp_path / "c.sqlite")
    key = EmbeddingCache.key("model-a", "text")
    cache.put({key: array("f", [1.0, 0.0])})
    assert cache.get([key])[key].tolist() == [1.0, 0.0]
    assert cache.get([EmbeddingCache.key("model-b", "text")]) == {}
    cache.close()


async def test_nearest_crosses_languages(make_semantic, index):
    semantic = make_semantic()
    semantic.use(index)
    await semantic.fill(index)
    query = (await semantic.tei.embed(["apple tree pruning"], 5))[0]
    page, section = index.sections[semantic.nearest(index, query, 1)[0]]
    assert (page.path, section.heading) == ("garden/apfelbaum-goldparmäne.md", "Schnitt")


async def test_a_replaced_index_gets_neither_old_vectors_nor_old_ids(make_semantic, fake_tei, index):
    semantic = make_semantic()
    semantic.use(index)
    fake_tei.delay = 0.05
    semantic.kick(60)
    newer = SectionIndex(index.pages)  # a new HEAD while the fill runs
    semantic.use(newer)
    await semantic._task
    assert semantic.vectors == {}  # the fill for `index` only filled the cache
    await semantic.fill(newer)  # all cached: vectors for `newer` at once
    query = (await semantic.tei.embed(["apple tree pruning"], 5))[0]
    assert semantic.nearest(index, query, 1) == []  # a search still holding `index` gets no ids of `newer`
    assert semantic.nearest(newer, query, 1) != []


async def test_kick_starts_one_background_fill(make_semantic, fake_tei, index):
    semantic = make_semantic()
    semantic.use(index)
    fake_tei.delay = 0.05
    semantic.kick(60)
    task = semantic._task
    semantic.kick(60)
    assert semantic._task is task
    await task
    assert len(semantic.vectors) == len(index.sections)
    semantic.kick(0)
    assert semantic._task is task  # complete: nothing to do


async def test_failed_fill_is_retried_only_after_the_interval(make_semantic, fake_tei, index):
    semantic = make_semantic()
    semantic.use(index)
    fake_tei.down.add("embed")
    semantic.kick(60)
    await semantic._task
    failed = semantic._task
    semantic.kick(60)
    assert semantic._task is failed
    fake_tei.down.clear()
    semantic.kick(0)
    await semantic._task
    assert len(semantic.vectors) == len(index.sections)


async def test_stop_cancels_the_fill(make_semantic, fake_tei, index):
    semantic = make_semantic()
    semantic.use(index)
    fake_tei.delay = 10
    semantic.kick(60)
    await asyncio.sleep(0.05)
    await semantic.stop()
    assert semantic._task is None
    assert semantic.vectors == {}
