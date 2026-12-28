import asyncio
from array import array

import pytest

from thalamus.core.semantic import SemanticError
from thalamus.sources.wiki.index import SectionIndex
from thalamus.sources.wiki.semantic import MAX_RETRY_PAUSE, EmbeddingCache, embed_text


async def test_fill_reuses_the_cache(make_semantic, fake_tei, index, tmp_path):
    first = make_semantic()
    first.use(index)
    await first.fill(index)
    assert len(first.vectors) == len(index.sections)
    embedded = sum(n for e, n in fake_tei.requests if e == "embed")
    assert embedded == 1 + len({embed_text(p, s) for p, s in index.sections})  # the model probe plus each text once
    requests = fake_tei.count("embed")
    second = make_semantic()  # a restarted process: same cache file, new client
    second.use(index)
    await second.fill(index)
    assert len(second.vectors) == len(index.sections)
    assert fake_tei.count("embed") == requests + 1  # only the new process' model probe, nothing embedded again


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
    newer = SectionIndex(index.pages, index.spine)  # a new HEAD while the fill runs
    semantic.use(newer)
    await semantic._task
    assert semantic.vectors == {}  # the fill for `index` gives `newer` nothing
    await semantic.fill(newer)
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


async def test_progress_counts_the_fill_until_every_section_has_its_vector(make_semantic, fake_tei, index):
    semantic = make_semantic(batch_size=1, max_concurrent=1)
    assert semantic.progress() is None  # no index yet
    semantic.use(index)
    assert semantic.progress() == (0, 0)  # not counted yet
    total = len({embed_text(p, s) for p, s in index.sections})
    seen = []
    embed = semantic.tei.embed

    async def counting(texts, timeout, *, background=False):
        seen.append(semantic.progress())
        return await embed(texts, timeout, background=background)

    semantic.tei.embed = counting
    await semantic.fill(index)
    assert seen == [(i, total) for i in range(total)]
    assert semantic.progress() is None


def failing_after(semantic, chunks: int) -> None:
    """Let the wiki's embed calls fail once `chunks` of them went through."""
    embed, done = semantic.tei.embed, 0

    async def limited(texts, timeout, *, background=False):
        nonlocal done
        if background and done == chunks:
            raise SemanticError("tei embed failed")
        done += background
        return await embed(texts, timeout, background=background)

    semantic.tei.embed = limited


async def filled(semantic, index) -> None:
    async with asyncio.timeout(5):
        while len(semantic.vectors) < len(index.sections):
            await asyncio.sleep(0.01)


async def test_a_fill_that_fails_halfway_leaves_its_vectors_to_the_search(make_semantic, index):
    semantic = make_semantic(batch_size=2, max_concurrent=1)
    semantic.use(index)
    failing_after(semantic, 2)
    with pytest.raises(SemanticError):
        await semantic.fill(index)
    assert 4 <= len(semantic.vectors) < len(index.sections)
    query = (await semantic.tei.embed(["anything"], 5))[0]
    assert set(semantic.nearest(index, query, 100)) == set(semantic.vectors)


async def test_cached_vectors_count_while_the_server_is_down(make_semantic, fake_tei, index):
    first = make_semantic(batch_size=2, max_concurrent=1, embed_model="m")
    first.use(index)
    failing_after(first, 2)
    with pytest.raises(SemanticError):
        await first.fill(index)
    fake_tei.down.add("embed")
    second = make_semantic(embed_model="m")  # a restarted process
    second.use(index)
    with pytest.raises(SemanticError):
        await second.fill(index)
    assert second.vectors == first.vectors != {}


async def test_sections_with_the_same_text_all_get_the_vector(make_semantic, fake_tei, index):
    twice = SectionIndex(index.pages, index.spine)
    twice.sections = index.sections + index.sections
    semantic = make_semantic()
    semantic.use(twice)
    await semantic.fill(twice)
    assert set(semantic.vectors) == set(range(len(twice.sections)))


async def test_a_failed_fill_starts_again_by_itself(make_semantic, fake_tei, index):
    semantic = make_semantic()
    semantic.use(index)
    fake_tei.down.add("embed")
    semantic.kick(0.02)
    await semantic._task
    assert semantic.vectors == {}
    fake_tei.down.clear()
    await filled(semantic, index)  # no further kick
    await semantic._task
    assert semantic._timer is None


async def test_the_pause_doubles_while_nothing_is_gained(make_semantic, fake_tei, index):
    semantic = make_semantic(batch_size=2, max_concurrent=1)
    semantic.use(index)
    fake_tei.down.add("embed")
    pauses = []
    semantic._retry_after = lambda pause, interval: pauses.append(pause)
    for _ in range(6):
        await semantic._fill_in_background(index, 300)
    assert pauses == [300, 600, 1200, 2400, MAX_RETRY_PAUSE, MAX_RETRY_PAUSE]
    fake_tei.down.clear()
    failing_after(semantic, 1)
    await semantic._fill_in_background(index, 300)
    assert pauses[-1] == 300  # it gained vectors
    await semantic._fill_in_background(index, 7200)
    assert pauses[-1] == 7200  # never sooner than the interval


async def test_a_replaced_index_is_filled_by_itself(make_semantic, fake_tei, index):
    semantic = make_semantic(batch_size=1, max_concurrent=1)
    semantic.use(index)
    fake_tei.delay = 0.02
    semantic.kick(60)
    await asyncio.sleep(0.05)
    newer = SectionIndex(index.pages, index.spine)
    semantic.use(newer)
    await semantic._task
    unique = len({embed_text(p, s) for p, s in index.sections})
    assert fake_tei.count("embed") < 1 + unique  # it did not finish the old index first
    fake_tei.delay = 0
    await filled(semantic, newer)
    assert fake_tei.count("embed") == 1 + unique  # and what it had was not embedded again


async def test_an_index_replaced_before_the_first_chunk_embeds_nothing(make_semantic, fake_tei, index):
    semantic = make_semantic()
    semantic.use(index)
    fake_tei.delay = 0.05
    fill = asyncio.create_task(semantic.fill(index))
    await asyncio.sleep(0.01)  # it waits for the model probe
    semantic.use(SectionIndex(index.pages, index.spine))
    await fill
    assert fake_tei.requests == [("embed", 1)] and semantic.vectors == {}


async def test_stop_cancels_the_next_attempt(make_semantic, fake_tei, index):
    semantic = make_semantic()
    semantic.use(index)
    fake_tei.down.add("embed")
    semantic.kick(0.02)
    await semantic._task
    requests = fake_tei.count("embed")
    await semantic.stop()
    await asyncio.sleep(0.06)
    assert semantic._timer is None and semantic._task is None and fake_tei.count("embed") == requests
