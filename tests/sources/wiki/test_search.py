from knowledge_proxy.sources.wiki.search import hybrid_search, snippet


def paths(hits):
    return [hit.page.path for hit in hits]


async def filled(make_semantic, index, **overrides):
    semantic = make_semantic(**overrides)
    semantic.use(index)
    await semantic.fill(index)
    return semantic


async def test_without_tei_fts_only_and_no_notice(index):
    hits, notices = await hybrid_search("sonnig", 10, index, None)
    assert set(paths(hits)) == {"garden/lavendel.md", "garden/apfelbaum-goldparmäne.md"}
    assert notices == []


async def test_one_hit_per_page_with_its_best_section(index):
    hits, _ = await hybrid_search("Sauerteig", 10, index, None)
    assert paths(hits) == ["kitchen/weizensauerteig.md"]
    assert hits[0].section.heading == "Zubereitung:"


async def test_limit_counts_pages(index):
    hits, _ = await hybrid_search("sonnig", 1, index, None)
    assert len(hits) == 1


async def test_cross_language_hit(make_semantic, index, fake_tei):
    semantic = await filled(make_semantic, index)
    hits, notices = await hybrid_search("apple tree pruning", 10, index, semantic)
    assert paths(hits)[0] == "garden/apfelbaum-goldparmäne.md"
    assert hits[0].section.heading == "Schnitt"
    assert notices == []
    assert fake_tei.count("rerank") == 1


async def test_the_reranker_decides_the_order(make_semantic, index, fake_tei):
    # 40 candidates: with the default 20 (vector top 10), network.md is not among the vector candidates
    semantic = await filled(make_semantic, index, rerank_candidates=40)
    fake_tei.score = lambda query, text: 1.0 if text.startswith("Network") else 0.0
    hits, _ = await hybrid_search("sonnig", 10, index, semantic)
    assert paths(hits)[0] == "homelab/network.md"  # no lexical match: a vector candidate, put first by rerank


async def test_candidates_are_split_between_fts_and_vectors(make_semantic, index, fake_tei):
    semantic = await filled(make_semantic, index, rerank_candidates=4)
    await hybrid_search("sonnig", 10, index, semantic)
    assert fake_tei.requests[-1] == ("rerank", 4)  # 2 FTS + 2 vector candidates, none shared


async def test_rerank_texts_are_cut_to_rerank_max_chars(make_semantic, index, fake_tei):
    semantic = await filled(make_semantic, index, rerank_max_chars=20)
    lengths = []
    fake_tei.score = lambda query, text: lengths.append(len(text)) or 0.0
    await hybrid_search("sonnig", 10, index, semantic)
    assert lengths and max(lengths) == 20  # longer section texts were cut


async def test_tei_timeout_falls_back_to_fts(make_semantic, index, fake_tei):
    semantic = await filled(make_semantic, index, query_timeout="200ms")
    fake_tei.delay = 1.0
    hits, notices = await hybrid_search("sonnig", 10, index, semantic)
    assert [n.code for n in notices] == ["semantic_unavailable"]
    assert set(paths(hits)) == {"garden/lavendel.md", "garden/apfelbaum-goldparmäne.md"}
    assert fake_tei.count("rerank") == 0  # no query vector: rerank is not attempted


async def test_rerank_failure_keeps_vector_hits(make_semantic, index, fake_tei):
    semantic = await filled(make_semantic, index)
    fake_tei.down.add("rerank")
    hits, notices = await hybrid_search("apple tree pruning", 10, index, semantic)
    assert [n.code for n in notices] == ["semantic_unavailable"]
    assert paths(hits)[0] == "garden/apfelbaum-goldparmäne.md"  # vector-only hit after the (empty) FTS hits


async def test_blank_query_finds_nothing(make_semantic, index, fake_tei):
    semantic = await filled(make_semantic, index)
    before = len(fake_tei.requests)
    assert await hybrid_search("  ", 10, index, semantic) == ([], [])
    assert len(fake_tei.requests) == before


def test_snippet_centers_on_the_first_query_word():
    text = "Intro.\n\n" + "x " * 100 + "Sauerteig   ansetzen und\nruhen lassen. " + "y " * 100
    result = snippet(text, "ab sauerteig")
    assert result.startswith("…") and result.endswith("…")
    assert "Sauerteig ansetzen und ruhen lassen." in result
    assert len(result) <= 2 * 100 + 2


def test_snippet_without_match_starts_at_the_beginning():
    assert snippet("Short   text\nhere.", "nothing") == "Short text here."
