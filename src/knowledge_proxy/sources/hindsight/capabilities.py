"""Facade tools for Hindsight. Tool texts live here; the source purpose comes from the config."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any, Literal

from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.envelope import Envelope, Item, Notice
from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.hindsight.config import HindsightConfig
from knowledge_proxy.sources.hindsight.upstream import HindsightUpstream

# Upstream tool -> facade tool suffixes that depend on it (a missing upstream tool disables them).
USED_BY: dict[str, tuple[str, ...]] = {
    "recall": ("recall", "explore"),
    "reflect": ("reflect", "explore"),
}

ORIENTATION_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "queries": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
    },
    "required": ["summary", "queries"],
}


def memory_item(memory: dict[str, Any]) -> Item:
    when = memory.get("occurred_start") or memory.get("mentioned_at") or ""
    meta = {
        "type": memory.get("fact_type"),
        "date": when[:10] or None,
        "tags": ", ".join(memory.get("tags") or []) or None,
        "document": memory.get("document_id"),
    }
    return Item(
        ref=str(memory.get("id", "")),
        content=str(memory.get("text", "")),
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

    async def _recall(self, query: str, budget: str, max_tokens: int | None = None) -> list[Item]:
        arguments: dict[str, Any] = {"query": query, "budget": budget}
        if max_tokens:
            arguments["max_tokens"] = max_tokens
        data = await self.upstream.call("recall", arguments, timeout=self.config.timeout)
        return [memory_item(m) for m in data.get("results", [])]

    async def _orient(self, question: str, warnings: list[Notice]) -> tuple[str, list[str]]:
        cfg = self.config.explore
        arguments = {
            "query": question,
            "budget": cfg.reflect_budget,
            "max_tokens": cfg.reflect_max_tokens,
            "response_schema": ORIENTATION_SCHEMA,
        }
        try:
            data = await self.upstream.call("reflect", arguments, timeout=cfg.timeout)
        except SourceError as exc:
            warnings.append(
                Notice("explore_degraded", f"orientation failed ({type(exc).__name__}); direct recall instead")
            )
            return "", []
        structured = data.get("structured_output") or {}
        summary = str(structured.get("summary") or data.get("text") or "").strip()
        if not summary:
            warnings.append(Notice("explore_degraded", "orientation returned nothing useful; direct recall instead"))
            return "", []
        queries = [q.strip() for q in structured.get("queries") or [] if isinstance(q, str) and q.strip()]
        return summary, queries[: cfg.max_followups]

    async def explore(self, question: str) -> Envelope:
        warnings: list[Notice] = []
        summary, queries = await self._orient(question, warnings)
        targets = queries or [question]
        budget = self.config.explore.followup_budget
        results = await asyncio.gather(*(self._recall(q, budget) for q in targets), return_exceptions=True)
        items: list[Item] = []
        seen: set[str] = set()
        errors = [r for r in results if isinstance(r, Exception)]
        for result in results:
            if isinstance(result, Exception):
                continue
            for item in result:
                if item.ref not in seen:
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
            query: str, budget: Literal["low", "mid", "high"] = "mid", max_tokens: int | None = None
        ) -> Envelope:
            return self._envelope(await self._recall(query, budget, max_tokens))

        async def reflect(question: str, budget: Literal["low", "mid"] = "low") -> Envelope:
            data = await self.upstream.call(
                "reflect", {"query": question, "budget": budget}, timeout=cfg.reflect_timeout
            )
            text = str(data.get("text", ""))
            return self._envelope([Item(ref="reflect", title="Synthesis", content=text, synthesized=True)])

        return [
            Capability(
                f"{n}_explore",
                "Entry point for questions about past conversations, decisions and experience. Runs a "
                "small orienting reflection first, then targeted recalls, and returns the orientation "
                f"(synthesized) plus the supporting memories. Can take up to {int(cfg.explore.timeout)} s. "
                f"For one specific detail use {n}_recall.",
                f"{n}:read",
                explore,
                timeout=cfg.explore.timeout + cfg.timeout + 10,
            ),
            Capability(
                f"{n}_recall",
                "Targeted memory search without LLM synthesis (fast). Returns stored memories with type, "
                "date and tags. budget (low|mid|high) controls how thoroughly Hindsight searches.",
                f"{n}:read",
                recall,
                timeout=cfg.timeout + 5,
            ),
            Capability(
                f"{n}_reflect",
                "Reasoned synthesis across all memories (LLM, slow). Use for analysis or 'what should "
                f"I ...' questions, typically after {n}_explore. The answer is synthesized, not a stored fact.",
                f"{n}:read",
                reflect,
                timeout=cfg.reflect_timeout + 5,
            ),
        ]
