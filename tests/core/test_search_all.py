import asyncio
import gc
import json
import time

import httpx2
import pytest

from fake_tei import FakeTei, count_matches
from fakes import FakeSource, HitSource, app
from thalamus.core.access import GRANT, Grant
from thalamus.core.config import ConfigError
from thalamus.core.envelope import Envelope, Item, Notice, Trust
from thalamus.core.search_all import (
    DEFAULT_PURPOSE,
    TOOL,
    Searchable,
    SearchAll,
    SearchAllConfig,
    best_windows,
    build_search_all,
    fit,
    interleave,
    query_words,
    windows,
)
from thalamus.core.semantic import SemanticConfig, TeiClient
from thalamus.core.source import SourceError

READS = {"laptop": {"alpha", "beta", "gamma"}, "hermes": {"alpha"}}  # the sources each client may read


@pytest.fixture
def reranker():
    """The fake reranker: a text scores a tenth per "match" in it."""
    return FakeTei(score=count_matches)


@pytest.fixture
async def make(reranker):
    """Factory: `make(*sources, rerank_max_chars=1000, **search_all_config)` -> SearchAll on the fake reranker."""
    made = []

    def build(*sources, rerank_max_chars=1000, **config):
        urls = {"embed_url": "http://tei/v1/embeddings", "rerank_url": "http://rerank/v1/rerank"}
        semantic = SemanticConfig(**urls, rerank_max_chars=rerank_max_chars)
        tei = TeiClient(semantic, transport=httpx2.MockTransport(reranker.handler))
        made.append(tei)
        settings = SearchAllConfig(**{"purpose": "Everything.", **config})
        return SearchAll(settings, list(sources), tei)

    yield build
    for tei in made:
        await tei.close()


async def run(search_all, query="apple tree", client="laptop", limits=None, **kwargs):
    """Searches with the rights of `client` in READS (none for an unknown one); `client=None`: no rights at all.
    `limits`: the grant's highest trust rank per source (none: every level)."""
    reads = dict.fromkeys(READS.get(client, ()), len(Trust))
    grant = None if client is None else Grant(frozenset(), frozenset(), reads | (limits or {}))
    token = GRANT.set(grant)
    try:
        return await search_all.search(query, **kwargs)
    finally:
        GRANT.reset(token)


def texts(envelope):
    return [(i.meta["source"], i.content) for i in envelope.items]


def test_windows_cut_at_word_boundaries():
    assert windows("aaa bbb ccc", 7) == ["aaa bbb", "ccc"]
    assert windows("line one\nline two", 12) == ["line one", "line two"]
    assert windows("x" * 10, 4) == ["xxxx", "xxxx", "xx"]  # no whitespace: a hard cut
    assert windows("  \n ", 5) == []


def test_fit_and_interleave():
    assert fit([6, 2, 3], 7) == [2, 2, 3]  # the longest lose windows first
    assert fit([1, 1], 5) == [1, 1]
    assert interleave([[1, 2, 3], [4], [5, 6]]) == [1, 4, 5, 2, 6, 3]


def test_query_words_are_the_distinct_lowercase_words_of_four_characters_or_more():
    assert query_words("Auf welchem Port läuft LiteLLM? port, KI") == {"welchem", "port", "läuft", "litellm"}


def test_best_windows_have_the_most_query_words_ties_go_to_the_earlier_window():
    pieces = ["nothing here", "the Sauerteigansatz", "an ansatz", "sauerteig ansatz", "none"]
    words = {"sauerteig", "ansatz"}  # a word counts inside a compound; the windows hold 0, 2, 1, 2, 0 of them
    assert best_windows(pieces, 1, words) == [1]  # not 3: on a tie the earlier window wins
    assert best_windows(pieces, 3, words) == [1, 3, 2]  # best first
    assert best_windows(pieces, 9, words) == [1, 3, 2, 0, 4]
    assert best_windows(pieces, 2, {"zzzz"}) == [0, 1]  # no query word anywhere: the first windows, as before
    assert best_windows(pieces, 2, set()) == [0, 1]


def test_best_windows_weigh_a_query_word_by_how_few_windows_hold_it():
    pieces = ["port x", "port y", "litellm z", "port w"]  # "port" in three windows of four, "litellm" in one
    assert best_windows(pieces, 1, {"port", "litellm"}) == [2]  # a plain count would tie all four and take the first
    assert best_windows(pieces, 4, {"port", "litellm"}) == [2, 0, 1, 3]
    assert best_windows(["port a", "port b"], 2, {"port"}) == [0, 1]  # a word in every window counts nothing


def test_sources_with_search_hits_are_searchable():
    assert isinstance(HitSource("alpha"), Searchable)


async def test_only_readable_sources_are_asked_and_named(make, caplog):
    caplog.set_level("INFO", logger="thalamus.core.search_all")
    alpha = HitSource("alpha", items=[Item(ref="a", content="match")])
    beta = HitSource("beta", Trust.CONVERSATIONAL, error=SourceError("beta is down"))
    result = await run(make(alpha, beta), client="hermes")
    assert alpha.queries == ["apple tree"] and beta.queries == []
    assert "beta" not in json.dumps(result.to_dict())
    assert "alpha" in caplog.text and "beta" not in caplog.text  # nor does the server log name it


async def test_max_trust_leaves_out_less_trustworthy_sources(make):
    alpha = HitSource("alpha", items=[Item(ref="a", content="match")])
    beta = HitSource("beta", Trust.CONVERSATIONAL, items=[Item(ref="b", content="match")])
    result = await run(make(alpha, beta), max_trust=2)
    assert beta.queries == []
    assert texts(result) == [("alpha", "match")]


async def test_hits_beyond_max_trust_or_the_source_limit_are_left_out(make):
    """A curated wiki holds pages of lower trust (a topic page, an agent page): its hits are judged one by one."""
    alpha = HitSource(
        "alpha",
        items=[
            Item(ref="human", content="match"),
            Item(ref="topic", content="match", trust=Trust.SELECTED, trust_reason="topic page by spine"),
            Item(ref="agent", content="match", trust=Trust.UNVERIFIED, trust_reason="written by an agent"),
        ],
    )
    beta = HitSource("beta", Trust.CONVERSATIONAL, items=[Item(ref="b", content="match")])

    async def refs(**kwargs):
        return sorted(i.ref for i in (await run(make(alpha, beta), **kwargs)).items)

    assert await refs() == ["agent", "b", "human", "topic"]
    assert await refs(max_trust=3) == ["b", "human", "topic"]
    assert await refs(limits={"alpha": Trust.CURATED.rank, "beta": 5}) == ["b", "human"]


async def test_a_wikis_hits_carry_their_own_trust(make):
    """A wiki's answer has no trust of its own: each page says how far it is trusted."""
    wiki = HitSource("alpha", items=[Item(ref="topic", content="match", trust=Trust.SELECTED, trust_reason="topic")])
    wiki.answer_trust = None
    data = (await run(make(wiki))).to_dict()
    assert [(i["ref"], i["trust"]["level"], i["trust_reason"]) for i in data["items"]] == [("topic", "selected", "topic")]


async def test_a_hit_without_trust_is_refused(make):
    """Only pages are hits: an item nobody rated must not reach the caller unrated."""
    with pytest.raises(ValueError, match="alpha: a hit without trust"):
        make()._hit("alpha", Envelope("alpha", None), Item(ref="report", content="match"))


@pytest.mark.parametrize(
    ("client", "max_trust", "message"),
    [
        (None, 4, "memory_search_all needs a client identity"),
        ("nobody", 4, "no sources to search (check max_trust and your rights)"),
        ("laptop", 1, "no sources to search (check max_trust and your rights)"),
    ],
)
async def test_nothing_to_search_is_an_error(make, client, max_trust, message):
    search_all = make(HitSource("beta", Trust.CONVERSATIONAL))
    with pytest.raises(SourceError) as exc:
        await run(search_all, client=client, max_trust=max_trust)
    assert str(exc.value) == message


async def test_too_short_query_is_an_error(make):
    with pytest.raises(SourceError) as exc:
        await run(make(HitSource("alpha")), query=" ab ")
    assert str(exc.value) == "query too short: at least 3 characters"


async def test_hits_are_reranked_together_with_source_trust_and_score(make):
    alpha = HitSource(
        "alpha",
        items=[
            Item(ref="a1", content="match", meta={"updated": "2026-01-01"}),
            Item(ref="a2", content="match match match", trust=Trust.UNVERIFIED, trust_reason="draft"),
        ],
    )
    beta = HitSource("beta", Trust.CONVERSATIONAL, items=[Item(ref="b1", content="match match", meta={"date": "x"})])
    result = await run(make(alpha, beta))
    data = result.to_dict()
    assert data["source"] == TOOL and data["trust"] is None
    assert [(i["ref"], i["meta"]["source"], i["meta"]["score"]) for i in data["items"]] == [
        ("a2", "alpha", 0.3),
        ("b1", "beta", 0.2),
        ("a1", "alpha", 0.1),
    ]
    assert [(i["trust"]["level"], i.get("trust_reason")) for i in data["items"]] == [
        ("unverified", "draft"),
        ("conversational", None),
        ("curated", None),
    ]
    assert data["items"][1]["meta"] == {"source": "beta", "date": "x", "score": 0.2}


async def test_the_best_window_is_shown_and_scored(make, reranker):
    text = "plain words " * 10 + "match match here " + "tail words " * 10
    alpha = HitSource("alpha", items=[Item(ref="a", title="Title", content=text)])
    result = await run(make(alpha, rerank_max_chars=60))
    shown = result.items[0].content
    assert shown.startswith("…") and shown.endswith("…") and "match match" in shown
    assert result.items[0].meta["score"] == 0.2
    assert all(doc.startswith("Title\n") and len(doc) <= 60 for doc in reranker.documents)
    assert len(reranker.documents) > 3  # the text was cut into several windows


LONG = " ".join("match" if i == 20 else f"w{i:02d}" for i in range(60))  # the query word only in the third window


@pytest.mark.parametrize("down", [False, True])
async def test_a_hit_that_keeps_one_window_keeps_the_one_with_the_query_words(make, reranker, down):
    if down:  # the fallback shows the same window
        reranker.down.add("rerank")
    alpha = HitSource("alpha", items=[Item(ref="a", title="T", content=LONG)])
    pieces = windows(LONG, 40 - len("T\n"))
    assert len(pieces) > 3 and [i for i, piece in enumerate(pieces) if "match" in piece] == [2]
    result = await run(make(alpha, rerank_max_chars=40, rerank_texts=1), query="match please")
    assert reranker.documents == ["T\n" + pieces[2]]  # not the first window
    assert result.items[0].content == "…" + pieces[2] + "…"
    assert ("score" in result.items[0].meta) is not down


async def test_a_query_word_in_most_windows_does_not_outweigh_a_specific_one_in_a_later_window(make, reranker):
    # like homelab/ports.md for "Auf welchem Port läuft LiteLLM?": "port" is in most windows, "litellm" in the fourth
    cells = ["port|20001", "port|20002", "port|20002", "litellm|20003", "port|20004", "port|20005", "plain|20006"]
    text = "\n".join(cell.ljust(30, ".") for cell in cells)  # one window per row: no whitespace inside a row
    pieces = windows(text, 40 - len("T\n"))
    assert ["port" in p for p in pieces] == [True, True, True, False, True, True, False]
    assert ["litellm" in p for p in pieces] == [False, False, False, True, False, False, False]
    alpha = HitSource("alpha", items=[Item(ref="a", title="T", content=text)])
    result = await run(make(alpha, rerank_max_chars=40, rerank_texts=1), query="port litellm")
    assert reranker.documents == ["T\n" + pieces[3]]  # a plain count ties every window and takes the first
    assert result.items[0].content == "…" + pieces[3] + "…"


async def test_limit_counts_hits_not_windows(make):
    items = [Item(ref=f"a{i}", content=f"match {'x ' * 40}") for i in range(5)]
    result = await run(make(HitSource("alpha", items=items), rerank_max_chars=40), limit=2)
    assert len(result.items) == 2


async def test_rerank_texts_makes_the_longest_hit_lose_windows_first(make, reranker):
    long = Item(ref="long", content=" ".join(f"w{i:02d}" for i in range(60)))  # 6 windows of at most 40 chars
    short = Item(ref="short", content="match")
    await run(make(HitSource("alpha", items=[long, short]), rerank_max_chars=40, rerank_texts=4))
    assert len(reranker.documents) == 4
    assert reranker.documents[-1] == "match"  # the short hit keeps its window; the long one keeps its first three
    assert reranker.documents[0].startswith("w00")


async def test_too_few_texts_keep_the_hits_in_fallback_order(make):
    alpha = HitSource("alpha", items=[Item(ref="a", content="match")])
    beta = HitSource("beta", Trust.CONVERSATIONAL, items=[Item(ref="b", content="match match")])
    gamma = HitSource("gamma", Trust.SELECTED, items=[Item(ref="g", content="match match match")])
    result = await run(make(alpha, beta, gamma, rerank_texts=2))
    assert sorted(i.ref for i in result.items) == ["a", "g"]  # trust order: alpha (1), gamma (2); beta (3) left out


def hits(source, *scores):
    """One hit per score; the fake reranker scores a text by how often it holds "match", a tenth per time."""
    contents = ["match " * round(score * 10) or "none" for score in scores]
    return [Item(ref=f"{source[0]}{i}", content=text) for i, text in enumerate(contents)]


@pytest.mark.parametrize(
    ("floor", "refs"),
    [(None, ["a0", "a1"]), (0.1, ["a0", "b0"]), (0.2, ["a0", "a1"])],  # unset: pure score order
)
async def test_source_min_score_shows_the_best_hit_of_an_answering_source_that_scores_enough(make, floor, refs):
    alpha = HitSource("alpha", items=hits("alpha", 0.4, 0.3, 0.2, 0.1))
    beta = HitSource("beta", Trust.SELECTED, items=hits("beta", 0.1))
    gamma = HitSource("gamma", Trust.CONVERSATIONAL, items=hits("gamma", 0.0))  # never scores enough
    result = await run(make(alpha, beta, gamma, source_min_score=floor), limit=2)
    assert [i.ref for i in result.items] == refs  # beta replaces alpha's lowest result
    assert [i.meta["score"] for i in result.items] == sorted((i.meta["score"] for i in result.items), reverse=True)


async def test_source_min_score_takes_the_lowest_results_of_sources_with_several_and_sorts_by_score(make):
    alpha = HitSource("alpha", items=hits("alpha", 0.5, 0.4, 0.3))
    beta = HitSource("beta", Trust.SELECTED, items=hits("beta", 0.1))
    gamma = HitSource("gamma", Trust.CONVERSATIONAL, items=hits("gamma", 0.2))
    result = await run(make(alpha, beta, gamma, source_min_score=0.1), limit=3)
    # beta (trust order) takes a2's place, gamma then a1's; gamma scores more than beta and so comes first
    assert [i.ref for i in result.items] == ["a0", "g0", "b0"]


async def test_source_min_score_goes_by_trust_order_and_the_limit_has_the_last_word(make):
    alpha = HitSource("alpha", items=hits("alpha", 0.5, 0.4))
    beta = HitSource("beta", Trust.SELECTED, items=hits("beta", 0.1))
    gamma = HitSource("gamma", Trust.CONVERSATIONAL, items=hits("gamma", 0.2))
    result = await run(make(alpha, beta, gamma, source_min_score=0.1), limit=2)
    # beta (the more trusted) takes a1's place although gamma scores more; then no source has two results to give one up
    assert [i.ref for i in result.items] == ["a0", "b0"]


def test_source_min_score_is_optional_and_unbounded():
    assert SearchAllConfig(purpose="All.").source_min_score is None
    assert SearchAllConfig(purpose="All.", source_min_score=-2.5).source_min_score == -2.5


@pytest.mark.parametrize("setup", [lambda r: r.down.add("rerank"), lambda r: setattr(r, "delay", 1.0)])
async def test_a_failed_rerank_falls_back_to_trust_order(make, reranker, setup):
    setup(reranker)
    alpha = HitSource("alpha", items=[Item(ref="a1", content="one two three", title="T"), Item(ref="a2", content="x")])
    beta = HitSource("beta", Trust.CONVERSATIONAL, items=[Item(ref="b1", content="match")])
    gamma = HitSource("gamma", Trust.SELECTED, items=[Item(ref="g1", content="match")])
    result = await run(make(beta, alpha, gamma, rerank_max_chars=20, rerank_timeout="0.3s"))
    assert [i.ref for i in result.items] == ["a1", "g1", "b1", "a2"]
    assert result.items[0].content == "one two three"
    assert all("score" not in i.meta for i in result.items)
    assert [w.code for w in result.warnings] == ["semantic_unavailable"]


async def test_slow_and_failing_sources_become_warnings(make, caplog):
    alpha = HitSource("alpha", items=[Item(ref="a", content="match")])
    slow = HitSource("beta", Trust.CONVERSATIONAL, delay=5.0)
    broken = HitSource("gamma", Trust.SELECTED, error=RuntimeError("secret-detail at /internal"))
    started = time.perf_counter()
    result = await run(make(alpha, slow, broken, timeout="0.3s"))
    assert time.perf_counter() - started < 2
    assert texts(result) == [("alpha", "match")]
    assert [(w.code, w.message) for w in result.warnings] == [
        ("source_failed", "gamma: failed"),
        ("source_timeout", "beta: no answer within 0.3 s"),
    ]
    assert "secret-detail" not in json.dumps(result.to_dict())
    assert "gamma" in caplog.text  # the details go to the log


class StubbornSource(HitSource):
    """Hangs until it is cancelled; then holds its cleanup until `release` is set and fails while doing so (like a
    session teardown). `started`, `cancelled` and `done` (the cleanup ended) mark the steps."""

    def __init__(self, name, trust=Trust.CURATED):
        super().__init__(name, trust)
        self.started, self.cancelled = asyncio.Event(), asyncio.Event()
        self.release, self.done = asyncio.Event(), asyncio.Event()

    async def search_hits(self, query):
        self.started.set()
        try:
            await asyncio.Event().wait()  # never set
        except asyncio.CancelledError:
            self.cancelled.set()
            try:
                await self.release.wait()
            finally:
                self.done.set()
            raise RuntimeError("teardown failed") from None


async def test_a_hanging_source_is_not_awaited_and_its_late_error_is_not_logged(make, caplog):
    alpha = HitSource("alpha", items=[Item(ref="a", content="match")])
    beta = StubbornSource("beta", Trust.CONVERSATIONAL)
    async with asyncio.timeout(10):  # a wait for something that never comes fails instead of hanging
        result = await run(make(alpha, beta, timeout="0.1s"))  # returns while beta's cleanup is held
        assert [w.code for w in result.warnings] == ["source_timeout"]
        await beta.cancelled.wait()  # the source was cancelled, not left running
        assert not beta.done.is_set()
        beta.release.set()
        await beta.done.wait()  # the cleanup ends and fails
    await asyncio.sleep(0)  # one loop pass: the done callback fetches the error
    gc.collect()
    assert "never retrieved" not in caplog.text


async def test_the_errors_of_failed_sources_are_not_logged_when_the_caller_is_cancelled(make, caplog):
    failing = HitSource("alpha", error=RuntimeError("boom"))
    refusing = HitSource("beta", Trust.SELECTED, error=SourceError("beta is down"))
    hanging = StubbornSource("gamma", Trust.CONVERSATIONAL)
    async with asyncio.timeout(10):
        call = asyncio.create_task(run(make(failing, refusing, hanging)))
        await hanging.started.wait()  # gamma hangs; alpha and beta failed in the same loop pass
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call
        await hanging.cancelled.wait()  # the caller's cancel reached the source
        hanging.release.set()
        await hanging.done.wait()  # gamma's cleanup ends and fails
    await asyncio.sleep(0)  # one loop pass: the done callback fetches the error
    gc.collect()
    assert "never retrieved" not in caplog.text


async def test_no_hits_at_all_need_no_rerank(make, reranker):
    result = await run(make(HitSource("alpha"), HitSource("beta", Trust.CONVERSATIONAL)))
    assert (result.items, result.warnings, reranker.documents) == ([], [], [])


async def test_a_hit_without_text_still_takes_part(make, reranker):
    alpha = HitSource("alpha", items=[Item(ref="empty", title="References", content="")])
    result = await run(make(alpha))
    assert [(i.ref, i.content) for i in result.items] == [("empty", "")]
    assert reranker.documents == ["References\n"]


async def test_a_hit_with_neither_title_nor_text_is_left_out(make, reranker):
    blank = [Item(ref="blank", content=""), Item(ref="spaces", title=" ", content=" \n ")]
    padded = Item(ref="b", title="  ", content="match match")  # a whitespace-only title is no title
    alpha = HitSource("alpha", items=[*blank, Item(ref="a", content="match"), padded])
    result = await run(make(alpha))
    assert [i.ref for i in result.items] == ["b", "a"] and result.warnings == []
    # no empty or whitespace-only document reaches the reranker, and no whitespace is put before a text
    assert reranker.documents == ["match", "match match"]


async def test_a_source_whose_hits_cannot_be_converted_fails_alone(make, caplog):
    alpha = HitSource("alpha", items=[Item(ref="a", content="match")])
    # `content=None` breaks the blank check, `meta=None` only the conversion of the hit itself (`_hit`)
    no_text = HitSource("beta", Trust.CONVERSATIONAL, items=[Item(ref="x", content=None)])
    no_meta = HitSource(
        "gamma",
        Trust.SELECTED,
        items=[Item(ref="y", content="text", meta=None)],
        warnings=[Notice("upstream_drift", "update due")],
        stale=True,
    )
    result = await run(make(alpha, no_text, no_meta))
    assert texts(result) == [("alpha", "match")]
    assert [(w.code, w.message) for w in result.warnings] == [
        ("source_failed", "gamma: failed"),
        ("source_failed", "beta: failed"),
    ]
    assert not result.stale  # a failed source contributes neither warnings nor stale
    assert "source beta failed" in caplog.text and "AttributeError" in caplog.text  # the details go to the log
    assert "source gamma failed" in caplog.text and "TypeError" in caplog.text


async def test_source_errors_warnings_and_stale_are_passed_on(make):
    alpha = HitSource("alpha", warnings=[Notice("upstream_drift", "update due")], stale=True)
    beta = HitSource("beta", Trust.CONVERSATIONAL, error=SourceError("hindsight recall failed (upstream error)"))
    result = await run(make(alpha, beta))
    assert result.stale and result.items == []
    assert [(w.code, w.message, w.source) for w in result.warnings] == [
        ("upstream_drift", "alpha: update due", "alpha"),
        ("source_failed", "beta: hindsight recall failed (upstream error)", "beta"),
    ]


async def test_a_hit_cannot_name_another_source(make):
    """`meta.source` is what fetch_result filters a job's hits by: the source's own name wins over the item's."""
    beta = HitSource("beta", items=[Item(ref="b", content="match", meta={"source": "alpha"})])
    result = await run(make(beta))
    assert texts(result) == [("beta", "match")]


async def test_the_log_line_names_times_and_hits_without_the_query(make, caplog):
    caplog.set_level("INFO", logger="thalamus.core.search_all")
    alpha = HitSource("alpha", items=[Item(ref="a", content="match")])
    await run(make(alpha), query="secret question")
    assert "alpha" in caplog.text and "1 hits" in caplog.text and "rerank 1 texts" in caplog.text
    assert "secret question" not in caplog.text


async def test_capability_name_scope_timeout_and_description(make):
    cap = make(HitSource("alpha"), timeout="20s", rerank_timeout="15s").capability()
    assert (cap.name, cap.scope, cap.timeout) == ("memory_search_all", "", 40)  # no scope: any reader gets it
    assert "updated" in cap.description and "indexed" in cap.description and "max_trust" in cap.description


SEMANTIC = {"embed_url": "http://tei:1", "rerank_url": "http://llama:2"}


async def test_build_search_all_takes_the_searchable_sources(tmp_path):
    no_section = app(tmp_path, semantic=SEMANTIC)
    assert build_search_all(no_section, [HitSource("alpha")]) is None  # no [search_all]
    with_section = app(tmp_path, semantic=SEMANTIC, search_all={"purpose": "All."})
    built = build_search_all(with_section, [HitSource("alpha"), FakeSource("beta")])
    assert [s.name for s in built.sources] == ["alpha"]  # FakeSource has no search_hits
    await built.close()
    built = build_search_all(app(tmp_path, semantic=SEMANTIC, search_all={}), [HitSource("alpha")])
    assert built.purpose == DEFAULT_PURPOSE  # an empty section takes the default purpose
    await built.close()
    built = build_search_all(with_section, [HitSource("alpha")])
    config = built.config
    assert (built.purpose, config.timeout, config.rerank_timeout, config.rerank_texts, config.source_min_score) == (
        "All.",
        20.0,
        15.0,
        64,
        None,
    )
    assert built.tei.config.rerank_url == "http://llama:2"
    await built.close()


@pytest.mark.parametrize(
    ("section", "semantic", "names", "needle"),
    [
        ({"purpose": "All."}, None, [], "[search_all] needs [semantic] (the common reranker)"),
        (
            {"purpose": ""},
            SEMANTIC,
            [],
            "[search_all] purpose must be a non-empty string",
        ),  # an empty purpose is no purpose
        (
            {"purpose": "All.", "rerank_texts": 0},
            SEMANTIC,
            [],
            "[search_all] rerank_texts must be an integer from 1 to",
        ),
        ({"purpose": "All.", "timeout": "0s"}, SEMANTIC, [], "[search_all] timeout must be a duration above 0"),
        ({"purpose": "All.", "extra": 1}, SEMANTIC, [], "[search_all]: unknown key(s): extra; valid: "),
        ({"purpose": "All."}, SEMANTIC, ["memory"], "no source may be named 'memory'"),
    ],
)
def test_build_search_all_rejects(tmp_path, section, semantic, names, needle):
    config = app(tmp_path, semantic=semantic, search_all=section)
    with pytest.raises(ConfigError) as exc:
        build_search_all(config, [HitSource(n) for n in names])
    assert needle in str(exc.value)
