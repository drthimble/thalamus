"""Hybrid search: FTS and vector candidates, reranked, one hit per page."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from thalamus.core.envelope import Notice
from thalamus.core.semantic import SemanticError
from thalamus.sources.wiki.index import SectionIndex, query_words
from thalamus.sources.wiki.page import Page, Section
from thalamus.sources.wiki.semantic import Semantic, embed_text

SNIPPET_RADIUS = 100
UNAVAILABLE = "semantic search unavailable (TEI or reranker); lexical results only"


@dataclass(frozen=True)
class PageHit:
    page: Page
    section: Section  # the best-matching section of the page


async def hybrid_search(
    query: str,
    limit: int,
    index: SectionIndex,
    semantic: Semantic | None,
    keep: Callable[[Page], bool] | None = None,
) -> tuple[list[PageHit], list[Notice]]:
    """Without TEI: FTS order. With TEI: FTS top N/2 (best section per page) plus vector top N/2, reranked.

    If TEI fails, the order is FTS (plus vector-only hits if the query vector exists) and the
    notice `semantic_unavailable` is added. `keep`: only the pages it accepts are candidates (left out before the
    limit, so hidden pages take no place).
    """
    if not query.strip():
        return [], []
    lexical = _kept(index, index.search(query, len(index.sections)), keep)
    if semantic is None:
        return _by_page(index, lexical, limit), []
    cfg = semantic.config
    half = cfg.rerank_candidates // 2
    tei_query = query[: cfg.rerank_max_chars]  # a huge query would make every rerank pair as long as the limit
    try:
        vector = (await semantic.tei.embed([tei_query], cfg.query_timeout))[0]
    except SemanticError:
        return _by_page(index, lexical, limit), [Notice("semantic_unavailable", UNAVAILABLE)]
    nearest = _kept(index, semantic.nearest(index, vector, half), keep)
    candidates = list(dict.fromkeys(_first_per_page(index, lexical)[:half] + nearest))
    texts = [embed_text(*index.sections[i])[: cfg.rerank_max_chars] for i in candidates]
    try:
        scores = await semantic.tei.rerank(tei_query, texts, cfg.query_timeout)
    except SemanticError:
        fallback = list(dict.fromkeys(lexical + candidates))
        return _by_page(index, fallback, limit), [Notice("semantic_unavailable", UNAVAILABLE)]
    ranked = [i for _, i in sorted(zip(scores, candidates), key=lambda pair: -pair[0])]
    return _by_page(index, ranked, limit), []


def _kept(index: SectionIndex, ids: list[int], keep: Callable[[Page], bool] | None) -> list[int]:
    return ids if keep is None else [i for i in ids if keep(index.sections[i][0])]


def _first_per_page(index: SectionIndex, ids: list[int]) -> list[int]:
    """The first (best) section id of each page, in order: one long page must not fill every candidate slot."""
    first: dict[str, int] = {}
    for i in ids:
        first.setdefault(index.sections[i][0].path, i)
    return list(first.values())


def _by_page(index: SectionIndex, ids: list[int], limit: int) -> list[PageHit]:
    hits: dict[str, PageHit] = {}
    for i in ids:
        page, section = index.sections[i]
        if page.path not in hits:
            hits[page.path] = PageHit(page, section)
            if len(hits) == limit:
                break
    return list(hits.values())


def snippet(text: str, query: str) -> str:
    """About 2 * SNIPPET_RADIUS characters around the first query word in `text`, else its start."""
    flat = " ".join(text.split())
    lower = flat.lower()
    found = [pos for word in query_words(query) if (pos := lower.find(word.lower())) >= 0]
    start = max(0, min(found) - SNIPPET_RADIUS) if found else 0
    end = start + 2 * SNIPPET_RADIUS
    return ("…" if start else "") + flat[start:end] + ("…" if end < len(flat) else "")
