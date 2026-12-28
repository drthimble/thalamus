from array import array

import httpx2
import pytest
from pydantic import ValidationError

from thalamus.core.semantic import SemanticConfig, SemanticError, TeiClient

URLS = {"embed_url": "http://tei:30008/v1/embeddings", "rerank_url": "http://tei:30009/v1/rerank"}


@pytest.fixture
async def make_tei(fake_tei):
    """Factory: `make_tei(embed_token=None, rerank_token=None, **overrides)` -> TeiClient on `fake_tei`."""
    made = []

    def make(embed_token=None, rerank_token=None, **overrides):
        transport = httpx2.MockTransport(fake_tei.handler)
        cfg = SemanticConfig(**{**URLS, **overrides})
        made.append(TeiClient(cfg, transport=transport, embed_token=embed_token, rerank_token=rerank_token))
        return made[-1]

    yield make
    for tei in made:
        await tei.close()


def test_semantic_defaults():
    cfg = SemanticConfig(embed_url="http://tei:30008/v1/embeddings", rerank_url="http://tei:30009/v1/rerank")
    assert (cfg.batch_size, cfg.max_concurrent, cfg.rerank_candidates, cfg.rerank_max_chars) == (8, 2, 20, 1000)
    assert (cfg.query_timeout, cfg.index_timeout, cfg.embed_max_chars) == (10.0, 120.0, 8000)
    assert cfg.rerank_token_env is None and cfg.rerank_token_file is None and cfg.rerank_model is None
    assert cfg.embed_token_env is None and cfg.embed_token_file is None and cfg.embed_model is None


@pytest.mark.parametrize(
    "override",
    [
        {"batch_size": 0},
        {"max_concurrent": 0},
        {"query_timeout": "0s"},
        {"rerank_candidates": 1},
        {"rerank_max_chars": 10},
        {"rerank_token_env": ""},
        {"rerank_token_file": ""},
        {"rerank_model": ""},
        {"embed_max_chars": 10},
        {"embed_token_env": ""},
        {"embed_token_file": ""},
        {"embed_model": ""},
        {"embed_url": "tei:1"},
        {"embed_url": "http://"},
        {"embed_url": "http://key@e/v1/embeddings"},
        {"rerank_url": "http://user:pw@r/v1/rerank"},
        {"rerank_url": "http:///key@r/v1/rerank"},  # empty host: would fail only at the first request
    ],
)
def test_semantic_rejects(override):
    with pytest.raises(ValidationError):
        SemanticConfig(**{"embed_url": "http://e", "rerank_url": "http://r", **override})


async def test_embed_batches_and_concurrency(make_tei, fake_tei):
    tei = make_tei(batch_size=8, max_concurrent=2)
    fake_tei.delay = 0.05
    vectors = await tei.embed([f"text {i}" for i in range(40)], timeout=5)
    assert len(vectors) == 40 and isinstance(vectors[0], array)
    assert [n for _, n in fake_tei.requests] == [8, 8, 8, 8, 8]
    assert fake_tei.max_active == 2


async def test_rerank_aligns_scores_across_batches(make_tei, fake_tei):
    tei = make_tei(batch_size=32)
    texts = ["something else"] * 35 + ["Apfelbaum schneiden"] + ["something else"] * 4  # relevant one: 2nd batch
    scores = await tei.rerank("apple tree pruning", texts, timeout=5)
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
async def test_tei_failures_become_semantic_errors(make_tei, fake_tei, setup):
    setup(fake_tei)
    with pytest.raises(SemanticError) as exc:
        await make_tei().embed(["x"], timeout=0.2)
    assert str(exc.value) == "tei embed failed"


async def test_batch_size_above_the_server_limit_fails(make_tei, fake_tei):
    with pytest.raises(SemanticError):
        await make_tei(batch_size=64).embed(["x"] * 40, timeout=5)
    assert fake_tei.requests == [("embed", 40)]


@pytest.mark.parametrize(
    "endpoint,reply",
    [
        ("embed", [[0.1], [0.2]]),  # TEI's native bare list: not the OpenAI shape
        ("embed", {"data": [{"index": 0, "embedding": [0.1]}]}),  # one vector for two texts
        ("embed", {"error": "x"}),
        ("embed", {"data": [{"index": 0, "embedding": ["a", "b"]}, {"index": 1, "embedding": [1.0]}]}),
        ("embed", {"data": [{"index": 0, "embedding": [0.1]}, {"index": 0, "embedding": [0.2]}]}),  # dup
        ("embed", {"data": [{"index": 0, "embedding": [0.1]}, {"index": 2, "embedding": [0.2]}]}),
        ("rerank", {"results": [{"index": 5, "relevance_score": 1.0}]}),
        ("rerank", {"results": [{"index": 0}]}),
        ("rerank", "nope"),
        ("rerank", [{"index": 0, "relevance_score": 1.0}]),  # TEI's bare list: not the llama.cpp shape
        ("rerank", {"results": [{"index": 0, "relevance_score": 1.0}, {"index": 0, "relevance_score": 0.5}]}),  # dup
    ],
)
async def test_unexpected_shapes_become_semantic_errors(make_tei, fake_tei, endpoint, reply):
    fake_tei.reply = reply
    tei = make_tei()
    with pytest.raises(SemanticError):
        if endpoint == "embed":
            await tei.embed(["a", "b"], 5)
        else:
            await tei.rerank("q", ["a"], 5)


async def test_embed_aligns_vectors_by_index(make_tei, fake_tei):
    fake_tei.reply = {"data": [{"index": 1, "embedding": [0.0, 1.0]}, {"index": 0, "embedding": [1.0, 0.0]}]}
    vectors = await make_tei().embed(["a", "b"], 5)
    assert [vector.tolist() for vector in vectors] == [[1.0, 0.0], [0.0, 1.0]]


async def test_embed_normalizes_the_vectors(make_tei, fake_tei):
    fake_tei.reply = {"data": [{"index": 0, "embedding": [3.0, 4.0]}, {"index": 1, "embedding": [0.0, 0.0]}]}
    vectors = await make_tei().embed(["a", "b"], 5)  # not every server normalizes; the search needs it
    assert [vector.tolist() for vector in vectors] == [pytest.approx([0.6, 0.8]), [0.0, 0.0]]


async def test_embed_texts_are_cut_to_embed_max_chars(make_tei, fake_tei):
    await make_tei(embed_max_chars=20).embed(["x" * 30, "short"], 5)  # the OpenAI API cannot ask to truncate
    assert fake_tei.bodies == [{"input": ["x" * 20, "short"]}]


async def test_the_model_is_probed_once(make_tei, fake_tei):
    tei = make_tei()
    assert await tei.model(5) == "fake/bge-m3"  # the model the server reports (TEI: its model id)
    assert await tei.model(5) == "fake/bge-m3"
    assert fake_tei.requests == [("embed", 1)]


async def test_a_configured_model_is_sent_and_needs_no_probe(make_tei, fake_tei):
    tei = make_tei(embed_model="bge-m3")  # LiteLLM routes by model
    assert await tei.model(5) == "bge-m3"
    await tei.embed(["a"], 5)
    assert fake_tei.bodies == [{"model": "bge-m3", "input": ["a"]}]


@pytest.mark.parametrize("model", [None, "", 42])
async def test_a_probe_without_a_model_name_fails(make_tei, fake_tei, model):
    fake_tei.reply = {"data": [{"index": 0, "embedding": [1.0]}], **({} if model is None else {"model": model})}
    with pytest.raises(SemanticError):
        await make_tei().model(5)


async def test_rerank_and_embed_send_their_own_request_shapes(make_tei, fake_tei):
    tei = make_tei()
    await tei.embed(["a"], 5)
    await tei.rerank("q", ["a", "b"], 5)  # the fake only serves POST /v1/rerank
    assert fake_tei.bodies == [{"input": ["a"]}, {"query": "q", "documents": ["a", "b"]}]


async def test_rerank_names_the_model_when_configured(make_tei, fake_tei):
    await make_tei(rerank_model="bge-reranker-v2-m3").rerank("q", ["a"], 5)  # LiteLLM routes by model
    assert fake_tei.bodies == [{"model": "bge-reranker-v2-m3", "query": "q", "documents": ["a"]}]


async def test_each_key_goes_only_to_its_own_server(make_tei, fake_tei):
    fake_tei.api_keys = {"embed": "em-key", "rerank": "rr-key"}  # each server only answers with its own key
    tei = make_tei(embed_token="em-key", rerank_token="rr-key")
    await tei.model(5)  # the probe is an embed request
    await tei.embed(["a"], 5)
    await tei.rerank("q", ["a"], 5)
    assert dict(fake_tei.auth) == {"embed": ["Bearer em-key"] * 2, "rerank": ["Bearer rr-key"]}


async def test_without_keys_no_authorization_is_sent(make_tei, fake_tei):
    tei = make_tei()
    await tei.embed(["a"], 5)
    await tei.rerank("q", ["a"], 5)
    assert dict(fake_tei.auth) == {"embed": [None], "rerank": [None]}


@pytest.mark.parametrize("endpoint", ["embed", "rerank"])
@pytest.mark.parametrize(
    "setup",
    [
        lambda fake, endpoint: fake.api_keys.update({endpoint: "server-key"}),  # 401: the key does not match
        lambda fake, endpoint: fake.down.add(endpoint),  # 503
    ],
)
async def test_a_failing_server_does_not_leak_its_key(make_tei, fake_tei, caplog, setup, endpoint):
    setup(fake_tei, endpoint)
    tei = make_tei(**{f"{endpoint}_token": "leaky-key-123"})
    with pytest.raises(SemanticError) as exc:
        await (tei.embed(["a"], 5) if endpoint == "embed" else tei.rerank("q", ["a"], 5))
    assert str(exc.value) == f"tei {endpoint} failed"
    assert fake_tei.auth[endpoint] == ["Bearer leaky-key-123"]  # the key was sent ...
    assert f"tei {endpoint} failed: " in caplog.text  # ... the details were logged, but not the key
    seen = " ".join([caplog.text, repr(exc.value), repr(exc.value.__cause__), repr(tei)])
    assert "leaky-key-123" not in seen


async def test_clients_of_one_endpoint_share_its_slots(make_tei, fake_tei):
    """Every wiki builds its own client: together they still send at most max_concurrent requests at once."""
    import asyncio

    clients = [make_tei(batch_size=8, max_concurrent=2) for _ in range(4)]
    fake_tei.delay = 0.05
    await asyncio.gather(*(tei.embed([f"t {i}" for i in range(16)], timeout=5, background=True) for tei in clients))
    assert len(fake_tei.requests) == 8 and fake_tei.max_active == 2


async def test_a_waiting_query_goes_before_waiting_background_work():
    import asyncio

    from thalamus.core.semantic import Slots

    slots, order = Slots(1), []

    async def use(name, background):
        async with slots.hold(background):
            order.append(name)
            await asyncio.sleep(0.01)

    first = asyncio.create_task(use("first", True))
    await asyncio.sleep(0)
    waiting = [asyncio.create_task(use(f"index {i}", True)) for i in range(3)]
    await asyncio.sleep(0)
    query = asyncio.create_task(use("query", False))
    await asyncio.gather(first, *waiting, query)
    assert order == ["first", "query", "index 0", "index 1", "index 2"]
    assert slots.busy == 0


async def test_a_cancelled_waiter_gives_its_turn_on():
    import asyncio

    from thalamus.core.semantic import Slots

    slots = Slots(1)
    release = asyncio.Event()

    async def holder():
        async with slots.hold():
            await release.wait()

    held = asyncio.create_task(holder())
    await asyncio.sleep(0)
    gone = asyncio.create_task(slots.hold().__aenter__())
    await asyncio.sleep(0)
    gone.cancel()
    later = []

    async def after():
        async with slots.hold(True):
            later.append(True)

    waiter = asyncio.create_task(after())
    release.set()
    await asyncio.gather(held, waiter)
    assert later == [True] and slots.busy == 0


async def test_background_timeout_does_not_count_the_queue(make_tei, fake_tei):
    """A background request waits for its slot as long as it takes; only the request itself has `timeout`."""
    import asyncio

    tei = make_tei(batch_size=8, max_concurrent=1)
    fake_tei.delay = 0.15
    query_load = asyncio.create_task(tei.embed([f"q {i}" for i in range(16)], timeout=5))  # 2 requests, 0.3 s
    await asyncio.sleep(0.01)
    vectors = await tei.embed(["late"], timeout=0.2, background=True)
    await query_load
    assert len(vectors) == 1
