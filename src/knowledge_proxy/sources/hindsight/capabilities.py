"""Facade tools for Hindsight. Tool texts live here; the source purpose comes from the config."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Annotated, Any, Literal

from pydantic import Field

from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.envelope import Envelope, Item, Notice
from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.hindsight.config import HindsightConfig
from knowledge_proxy.sources.hindsight.pages import hit_items, page_item, tree_items
from knowledge_proxy.sources.hindsight.upstream import HindsightUpstream

# Upstream tool -> facade tool suffixes that depend on it (drift check and `kp upstream accept` pin these).
USED_BY: dict[str, tuple[str, ...]] = {
    "recall": ("recall", "explore"),
    "reflect": ("reflect", "explore"),
    "get_knowledge_base_tree": ("pages_tree",),
    "search_knowledge_base": ("pages_search",),
    "get_knowledge_page": ("pages_read",),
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
                "description": "Brief overview of what memory holds on this; name relevant projects, tags and documents.",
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


def memory_item(memory: dict[str, Any]) -> Item:
    when = memory.get("occurred_start") or memory.get("mentioned_at") or ""
    tags = memory.get("tags")
    meta = {
        "type": memory.get("fact_type"),
        "date": str(when)[:10] or None,
        "tags": ", ".join(str(t) for t in tags if t) if isinstance(tags, list) else None,
        "document": memory.get("document_id"),
        # An observation is dated by the period it covers; Hindsight stamps mentioned_at when it refines it.
        "updated": str(memory.get("mentioned_at") or "")[:10] if memory.get("fact_type") == "observation" else None,
    }
    return Item(
        ref=str(memory.get("id") or ""),
        content=str(memory.get("text") or ""),
        meta={key: value for key, value in meta.items() if value},
    )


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

    async def _recall(
        self, query: str, budget: str, max_tokens: int | None = None, prefer_observations: bool = False
    ) -> list[Item]:
        # prefer_observations always goes along: since Hindsight 1.1.0 an omitted value takes the bank's default.
        arguments: dict[str, Any] = {"query": query, "budget": budget, "prefer_observations": prefer_observations}
        if max_tokens:
            arguments["max_tokens"] = max_tokens
        data = await self.upstream.call("recall", arguments, timeout=self.config.timeout)
        results = data.get("results")
        if not isinstance(results, list):
            raise SourceError("hindsight recall returned no result list")
        return [memory_item(m) for m in results if isinstance(m, dict)]

    async def search_hits(self, query: str) -> Envelope:
        """Candidates for memory_search_all: recall with budget mid and a smaller size (spec §11a)."""
        return self._envelope(await self._recall(query, "mid", SEARCH_ALL_TOKENS))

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
        items: list[Item] = []
        seen: set[str] = set()
        for result in results:
            if isinstance(result, SourceError):
                continue
            for item in result:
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
        ) -> Envelope:
            return self._envelope(await self._recall(query, budget, max_tokens))

        async def reflect(question: str, budget: Literal["low", "mid"] = "low") -> Envelope:
            data = await self.upstream.call(
                "reflect", {"query": question, "budget": budget}, timeout=cfg.reflect_timeout
            )
            text = str(data.get("text") or "").strip()
            if not text:
                raise SourceError("hindsight reflect returned an empty answer")
            return self._envelope([Item(ref="reflect", title="Synthesis", content=text, synthesized=True)])

        async def pages_tree() -> Envelope:
            data = await self.upstream.call("get_knowledge_base_tree", {}, timeout=cfg.timeout)
            return self._envelope(tree_items(data))

        async def pages_search(query: str, limit: Annotated[int, Field(ge=1, le=50)] = 10) -> Envelope:
            data = await self.upstream.call(
                "search_knowledge_base", {"query": query, "limit": limit}, timeout=cfg.timeout
            )
            return self._envelope(hit_items(data))

        async def pages_read(page_id: Annotated[str, Field(min_length=1)]) -> Envelope:
            try:
                data = await self.upstream.call("get_knowledge_page", {"page_id": page_id}, timeout=cfg.timeout)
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
                "Targeted memory search without LLM synthesis (fast). Returns stored memories with type, "
                "date and tags; observations (consolidated summaries) also carry updated, their last revision. "
                "budget (low|mid|high) controls how thoroughly Hindsight searches; "
                "max_tokens caps the total size of the returned memories (upstream default 4096).",
                f"{n}:read",
                recall,
                timeout=cfg.timeout + 5,
            ),
            Capability(
                f"{n}_reflect",
                "Reasoned synthesis across all memories (LLM, slow). Use for analysis or 'what should I ...' questions, typically "
                f"after {n}_explore. budget low is quicker, mid considers more memories. The answer is synthesized, not a stored fact.",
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
