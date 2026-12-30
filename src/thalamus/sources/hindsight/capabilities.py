"""Facade tools for Hindsight. Tool texts live here; the source purpose comes from the config."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Annotated, Any, Literal

from pydantic import Field

from thalamus.core.capability import Capability
from thalamus.core.envelope import Envelope, Item, Notice
from thalamus.core.source import SourceError
from thalamus.sources.hindsight.config import HindsightConfig
from thalamus.sources.hindsight.memories import best_score, evidence_items, linked_items, memory_item, restore_contexts
from thalamus.sources.hindsight.pages import hit_items, page_item, tree_items
from thalamus.sources.hindsight.upstream import HindsightUpstream

# Upstream tool -> facade tool suffixes that depend on it (drift check and `thal upstream accept` pin these).
USED_BY: dict[str, tuple[str, ...]] = {
    "recall": ("recall", "explore"),
    "reflect": ("reflect", "explore"),
    "get_page_tree": ("pages_tree",),
    "search_pages": ("pages_search",),
    "get_page": ("pages_read",),
}

ORIENTATION_CONTEXT = (
    "Orientation step: summarize briefly what memory holds on this question and suggest "
    "targeted search queries for the supporting details."
)


def orientation_schema(max_queries: int) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "summary": {
                "type": "string",
                "description": "Brief overview of what memory holds on this; name relevant projects, tags and "
                "documents.",
            },
            "queries": {
                "type": "array",
                "items": {"type": "string"},
                "maxItems": max_queries,
                "description": "Short, specific search queries that retrieve the supporting memories.",
            },
        },
        "required": ["summary", "queries"],
    }


SEARCH_ALL_TOKENS = 2000  # memory_search_all (spec §11a): about 15 memories instead of the tool's 4096 tokens


class HindsightTools:
    def __init__(
        self,
        name: str,
        config: HindsightConfig,
        upstream: HindsightUpstream,
        warnings: Callable[[], list[Notice]],
    ):
        self.name = name
        self.config = config
        self.upstream = upstream
        self._warnings = warnings

    def _envelope(self, items: list[Item], extra: list[Notice] | None = None) -> Envelope:
        return Envelope(
            source=self.name, trust=self.config.trust, items=items, warnings=self._warnings() + (extra or [])
        )

    async def _recall_data(
        self,
        query: str,
        budget: str,
        max_tokens: int | None = None,
        prefer_observations: bool = False,
        sources: bool = False,
    ) -> dict[str, Any]:
        # prefer_observations always goes along: since Hindsight 1.1.0 an omitted value takes the bank's default.
        arguments: dict[str, Any] = {"query": query, "budget": budget, "prefer_observations": prefer_observations}
        if max_tokens:
            arguments["max_tokens"] = max_tokens
        if sources:
            arguments["include_source_facts"] = True
            arguments["max_source_facts_tokens"] = self.config.sources_max_tokens
        data = await self.upstream.call("recall", arguments, timeout=self.config.timeout)
        if not isinstance(data.get("results"), list):
            raise SourceError("hindsight recall returned no result list")
        restore_contexts(data)
        return data

    async def _recall(
        self, query: str, budget: str, max_tokens: int | None = None, prefer_observations: bool = False
    ) -> list[dict[str, Any]]:
        data = await self._recall_data(query, budget, max_tokens, prefer_observations)
        return [m for m in data["results"] if isinstance(m, dict)]

    def _weak(self, memories: list[Any]) -> list[Notice]:
        """A notice when no memory fits the question: a recall always returns its nearest memories. Nothing is cut."""
        best, limit = best_score(memories), self.config.weak_below
        if best is None or best >= limit:
            return []
        message = (
            f"No memory fits well (best reranker score {best:.2f}, setting weak_below={limit:g}): probably nothing is "
            "stored on this. Do not answer from these memories unless one clearly fits"
        )
        return [Notice("weak_matches", message)]

    async def search_hits(self, query: str) -> Envelope:
        """Candidates for memory_search_all: recall with budget mid and a smaller size (spec §11a)."""
        return self._envelope([memory_item(m) for m in await self._recall(query, "mid", SEARCH_ALL_TOKENS)])

    async def _orient(self, question: str, warnings: list[Notice]) -> tuple[str, list[str]]:
        cfg = self.config.explore
        arguments = {
            "query": question,
            "context": ORIENTATION_CONTEXT,
            "budget": cfg.reflect_budget,
            "max_tokens": cfg.reflect_max_tokens,
            "response_schema": orientation_schema(cfg.max_followups),
        }
        try:
            data = await self.upstream.call("reflect", arguments, timeout=cfg.timeout)
        except SourceError:
            warnings.append(Notice("explore_degraded", "orientation failed; direct recall instead"))
            return "", []
        structured = data.get("structured_output")
        if not isinstance(structured, dict):
            structured = {}
        summary = str(structured.get("summary") or data.get("text") or "").strip()
        if not summary:
            warnings.append(Notice("explore_degraded", "orientation returned nothing useful; direct recall instead"))
            return "", []
        raw = structured.get("queries")
        queries = [q.strip() for q in raw if isinstance(q, str) and q.strip()] if isinstance(raw, list) else []
        return summary, list(dict.fromkeys(queries))[: cfg.max_followups]

    async def explore(self, question: str) -> Envelope:
        warnings: list[Notice] = []
        summary, queries = await self._orient(question, warnings)
        targets = queries or [question]
        cfg = self.config.explore
        recalls = (self._recall(q, cfg.followup_budget, prefer_observations=cfg.prefer_observations) for q in targets)
        results = await asyncio.gather(*recalls, return_exceptions=True)
        for result in results:
            if isinstance(result, BaseException) and not isinstance(result, SourceError):
                raise result  # programming errors stay masked by the interface, never shown as warnings
        errors = [r for r in results if isinstance(r, SourceError)]
        memories = [m for result in results if not isinstance(result, BaseException) for m in result]
        warnings += self._weak(memories)
        items: list[Item] = []
        seen: set[str] = set()
        for item in map(memory_item, memories):
            if item.ref and item.ref in seen:
                continue
            seen.add(item.ref)
            items.append(item)
        if errors and len(errors) == len(results) and not summary:
            raise errors[0]
        if errors:
            warnings.append(Notice("partial_failure", f"{len(errors)} of {len(results)} recalls failed: {errors[0]}"))
        if summary:
            meta = {"followups": "; ".join(queries)} if queries else {}
            items.insert(0, Item(ref="orientation", title="Orientation", content=summary, synthesized=True, meta=meta))
        return self._envelope(items, warnings)

    def capabilities(self) -> list[Capability]:
        n, cfg = self.name, self.config

        async def explore(question: str) -> Envelope:
            return await self.explore(question)

        async def recall(
            query: str,
            budget: Literal["low", "mid", "high"] = "mid",
            max_tokens: Annotated[int, Field(ge=1)] | None = None,
            sources: bool = False,
        ) -> Envelope:
            if not sources:
                memories = await self._recall(query, budget, max_tokens)
                return self._envelope([memory_item(m) for m in memories], self._weak(memories))
            data = await self._recall_data(query, budget, max_tokens, sources=True)
            extra = self._weak(data["results"])
            if data.get("source_facts_truncated") is True:
                extra.append(
                    Notice(
                        "truncated",
                        f"Hindsight cut the source facts (setting sources_max_tokens={cfg.sources_max_tokens}): "
                        "not every id in sources has an item; a narrower query or a smaller max_tokens leaves room "
                        "for more",
                    )
                )
            return self._envelope(linked_items(data["results"], data.get("source_facts")), extra)

        async def reflect(question: str, budget: Literal["low", "mid"] = "low", sources: bool = False) -> Envelope:
            arguments: dict[str, Any] = {"query": question, "budget": budget}
            if sources:
                arguments["include_based_on"] = True
            data = await self.upstream.call("reflect", arguments, timeout=cfg.reflect_timeout)
            text = str(data.get("text") or "").strip()
            if not text:
                raise SourceError("hindsight reflect returned an empty answer")
            answer = Item(ref="reflect", title="Synthesis", content=text, synthesized=True)
            return self._envelope([answer, *(evidence_items(data.get("based_on")) if sources else [])])

        async def pages_tree() -> Envelope:
            data = await self.upstream.call("get_page_tree", {}, timeout=cfg.timeout)
            return self._envelope(tree_items(data))

        async def pages_search(query: str, limit: Annotated[int, Field(ge=1, le=50)] = 10) -> Envelope:
            data = await self.upstream.call(
                "search_pages", {"query": query, "limit": limit}, timeout=cfg.timeout
            )
            return self._envelope(hit_items(data))

        async def pages_read(page_id: Annotated[str, Field(min_length=1)]) -> Envelope:
            try:
                data = await self.upstream.call("get_page", {"page_id": page_id}, timeout=cfg.timeout)
            except SourceError as exc:
                raise SourceError(
                    f"{exc}; an unknown page_id fails the same way: "
                    f"use the ref of a {n}_pages_tree or {n}_pages_search item"
                ) from exc
            return self._envelope([page_item(data)])

        return [
            Capability(
                f"{n}_explore",
                "Entry point for questions about past conversations, decisions and experience. Runs a "
                "small orienting reflection first, then targeted recalls, and returns the orientation "
                "(synthesized) plus the supporting memories; individual facts that an observation (a consolidated "
                "summary) already restates are left out. "
                f"Can take up to {int(cfg.explore.timeout + cfg.timeout)} s. For one specific detail or the latest "
                f"individual facts use {n}_recall.",
                f"{n}:read",
                explore,
                timeout=cfg.explore.timeout + cfg.timeout + 10,
            ),
            Capability(
                f"{n}_recall",
                "Targeted memory search without LLM synthesis (fast). Returns stored memories with type, date "
                "and tags and, where Hindsight has them, until (end of the period), mentioned (when it was said, "
                "if date is the event date), context (the occasion it was noted in) and document (the conversation "
                "it came from); observations "
                "(consolidated summaries) also carry updated, their last revision. budget (low|mid|high) controls "
                "how thoroughly Hindsight searches; max_tokens caps the total size of the returned memories "
                "(upstream default 4096). sources=true adds the facts each observation was built from, as items "
                "after the results (an observation's sources lists their refs, each fact's source_of the "
                "observations); the result gets much larger.",
                f"{n}:read",
                recall,
                timeout=cfg.timeout + 5,
            ),
            Capability(
                f"{n}_reflect",
                "Reasoned synthesis across all memories (LLM, slow). Use for analysis or 'what should I ...' "
                f"questions, typically after {n}_explore. budget low is quicker, mid considers more memories. "
                "The answer is synthesized, not a stored fact. sources=true adds the memories the answer is based "
                "on, as items after it; mental-model items are synthesized overviews, and their ref is not a "
                f"page_id for {n}_pages_read.",
                f"{n}:read",
                reflect,
                timeout=cfg.reflect_timeout + 5,
            ),
            Capability(
                f"{n}_pages_tree",
                "Prepared overviews (knowledge pages) that Hindsight keeps on chosen topics, synthesized from memory. "
                "Lists every page with its folder path, the question it answers, tags and updated (its last "
                "refresh); stale means memories arrived since then. An empty list means no overviews exist: use "
                f"{n}_explore instead. Read a page with {n}_pages_read, find one with {n}_pages_search.",
                f"{n}:read",
                pages_tree,
                timeout=cfg.timeout + 5,
            ),
            Capability(
                f"{n}_pages_search",
                "Find knowledge pages (prepared overviews) by keyword and meaning; fast, no LLM. Returns ranked "
                "pages with a short snippet, the question each answers and updated (last refresh). limit 1-50. "
                f"Read a hit in full with {n}_pages_read.",
                f"{n}:read",
                pages_search,
                timeout=cfg.timeout + 5,
            ),
            Capability(
                f"{n}_pages_read",
                "Read one knowledge page in full: a markdown overview Hindsight synthesized from memory on a chosen "
                "topic and refreshes as memories arrive (synthesized, not a stored fact). updated is the last "
                f"refresh; for the latest individual facts use {n}_recall. page_id is the ref of a {n}_pages_tree "
                f"or {n}_pages_search item.",
                f"{n}:read",
                pages_read,
                timeout=cfg.timeout + 5,
            ),
        ]
