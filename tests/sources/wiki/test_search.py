from thalamus.sources.wiki.index import SectionIndex
from thalamus.sources.wiki.page import parse_page
from thalamus.sources.wiki.search import hybrid_search, snippet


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
    hits, _ = await hybrid_search("Apfelbaum sonnig", 2, index, None)  # the top 3 sections are all Apfelbaum's
    assert paths(hits) == ["garden/apfelbaum-goldparmäne.md", "garden/lavendel.md"]


async def test_keep_leaves_out_pages_before_the_limit(make_semantic, index, fake_tei):
    def keep(page):
        return page.path != "garden/apfelbaum-goldparmäne.md"

    hits, _ = await hybrid_search("Apfelbaum sonnig", 1, index, None, keep)
    assert paths(hits) == ["garden/lavendel.md"]
    semantic = await filled(make_semantic, index, rerank_candidates=40)
    hits, _ = await hybrid_search("apple tree pruning", 10, index, semantic, keep)
    assert hits and "garden/apfelbaum-goldparmäne.md" not in paths(hits)


async def test_cross_language_hit(make_semantic, index, fake_tei):
    semantic = await filled(make_semantic, index, batch_size=32)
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


async def test_lexical_candidates_are_the_best_section_per_page(make_semantic, fake_tei):
    # a.md has 12 matching sections: they must not fill every lexical slot and push out b.md
    pages = {
        "a.md": "# A\n\n" + "".join(f"## Beet {k}\nsonnig\n\n" for k in range(12)),
        "b.md": "# B\n\n## Lage\nDer Hang ist sonnig, " + "und sonst sehr lang beschrieben " * 20 + "\n",
        **{f"z{k:02d}.md": f"# Z{k}\n\n## Teil\nanderes Thema {k}\n" for k in range(20)},
    }
    index = SectionIndex({path: parse_page(path, text) for path, text in pages.items()}, spine=False)
    semantic = await filled(make_semantic, index, rerank_candidates=4)
    hits, _ = await hybrid_search("sonnig", 10, index, semantic)
    assert "b.md" in paths(hits)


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


async def test_the_query_sent_to_tei_is_cut_to_rerank_max_chars(make_semantic, index, fake_tei):
    semantic = await filled(make_semantic, index, rerank_max_chars=50, batch_size=32)
    fake_tei.bodies.clear()
    _, notices = await hybrid_search("sonnig " * 100, 10, index, semantic)
    embedded = [body["input"][0] for body in fake_tei.bodies if "input" in body]
    reranked = [body["query"] for body in fake_tei.bodies if "query" in body]
    assert [len(query) for query in embedded + reranked] == [50, 50]
    assert notices == []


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
    assert result.index("Sauerteig") == 1 + 100  # "…" plus 100 characters before the match


def test_snippet_ignores_edge_punctuation_of_query_words():
    text = "Intro. " + "x " * 150 + "Sauerteig ansetzen. " + "y " * 150
    for query in ("Sauerteig?", '"Sauerteig"', "(Sauerteig)"):
        assert "Sauerteig ansetzen." in snippet(text, query)


def test_snippet_scans_only_the_first_32_words_of_a_query():
    text = "x " * 300 + "Sauerteig ansetzen."
    query = " ".join(f"word{k:03d}" for k in range(32)) + " Sauerteig"  # the 33rd word is ignored, as in the FTS query
    assert snippet(text, query) == snippet(text, "nothing")


def test_snippet_without_match_starts_at_the_beginning():
    assert snippet("Short   text\nhere.", "nothing") == "Short text here."
