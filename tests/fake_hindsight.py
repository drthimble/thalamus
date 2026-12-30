"""Fake Hindsight MCP server (importable as `fake_hindsight` through `pythonpath`): same tool names and result shapes
as Hindsight 1.4 (the version the shipped contract lock pins), plus the default data it answers with."""

import asyncio
from typing import Any

from fastmcp import FastMCP
from fastmcp.server.dependencies import get_http_headers


def default_memories(query: str) -> list[dict[str, Any]]:
    return [
        {
            "id": f"m-{query}",
            "text": f"memory about {query}",
            "fact_type": "world",
            "mentioned_at": "2026-06-06T20:29:29+00:00",
            "occurred_start": None,
            "document_id": "claude-code:abc",
            "tags": ["project:test"],
            "scores": {"final": 0.5},
        }
    ]


DEFAULT_TREE: list[dict[str, Any]] = [
    {
        "id": "kf-homelab",
        "kind": "folder",
        "name": "Homelab",
        "parent_id": None,
        "managed": False,
        "timestamp": "2026-10-01T08:00:00+00:00",
        "children": [
            {
                "id": "kf-net",
                "kind": "folder",
                "name": "Network",
                "parent_id": "kf-homelab",
                "managed": False,
                "timestamp": "2026-10-01T08:00:00+00:00",
                "children": [
                    {
                        "id": "kp-ports",
                        "kind": "page",
                        "name": "Ports",
                        "parent_id": "kf-net",
                        "managed": False,
                        "mental_model_id": "mm-1",
                        "description": "Which ports do the services use?",
                        "tags": ["homelab"],
                        "timestamp": "2026-10-18T03:00:00.148943+00:00",
                        "is_stale": True,
                        "trigger": {"mode": "delta", "refresh_after_consolidation": True},
                    },
                ],
            },
            {
                "id": "kf-empty",
                "kind": "folder",
                "name": "Empty",
                "parent_id": "kf-homelab",
                "managed": False,
                "timestamp": "2026-10-01T08:00:00+00:00",
                "children": [],
            },
        ],
    },
    {
        "id": "kp-stack",
        "kind": "page",
        "name": "Stack",
        "parent_id": None,
        "managed": False,
        "mental_model_id": "mm-2",
        "description": "What runs where?",
        "tags": [],
        "timestamp": "2026-10-17T03:00:00+00:00",
        "is_stale": False,
    },
]

DEFAULT_PAGES: dict[str, dict[str, Any]] = {
    "kp-ports": {
        "id": "kp-ports",
        "name": "Ports",
        "type": "knowledge-page",
        "description": "Which ports do the services use?",
        "tags": ["homelab"],
        "timestamp": "2026-10-18T03:00:00+00:00",
        "markdown": "---\nid: kp-ports\ntitle: Ports\n---\n\n# Ports\n\nHindsight listens on 8888.",
    }
}


def default_page_hits(query: str) -> list[dict[str, Any]]:
    return [
        {
            "id": "kp-ports",
            "name": "Ports",
            "mental_model_id": "mm-1",
            "source_query": "Which ports do the services use?",
            "snippet": f"Ports about {query}",
            "score": 1.0,
            "updated_at": "2026-10-18T03:00:00+00:00",
        }
    ]


def with_context_refs(answer: dict[str, Any]) -> dict[str, Any]:
    """A recall answer as Hindsight sends it from 1.3.2 on: each distinct context once in `contexts`, named by the
    `context_ref` of its memories (up to 1.3.1 every memory carried its own `context`)."""
    refs: dict[str, str] = {}

    def compact(memory: Any) -> Any:
        if not isinstance(memory, dict):
            return memory
        context = memory.get("context")
        ref = refs.setdefault(context, f"c{len(refs) + 1}") if context else None
        return {**{k: v for k, v in memory.items() if k != "context"}, "context_ref": ref}

    results, facts = answer["results"], answer["source_facts"]
    if isinstance(results, list):
        results = [compact(m) for m in results]
    if isinstance(facts, dict):
        facts = {fact_id: compact(fact) for fact_id, fact in facts.items()}
    contexts = {ref: context for context, ref in refs.items()}
    return {**answer, "results": results, "source_facts": facts, "contexts": contexts}


def make_fake_hindsight(
    *,
    memories=default_memories,
    reflect_result=None,
    reflect_delay=0.0,
    fail_recall=False,
    raise_recall=False,
    include_reflect=True,
    include_pages=True,
    pages_tree=None,
    pages_hits=None,
    pages=None,
    recall_description="Search memories.",
    source_facts=None,
    sources_truncated=False,
    inline_contexts=False,
):
    mcp = FastMCP("fake-hindsight", version="1.4.1")
    tree = DEFAULT_TREE if pages_tree is None else pages_tree
    hits = default_page_hits if pages_hits is None else pages_hits
    page_store = DEFAULT_PAGES if pages is None else pages
    state: dict[str, list] = {
        "headers": [], "calls": [], "reflect_args": [], "recall_tokens": [], "observations": [], "source_args": []
    }

    @mcp.tool(description=recall_description, annotations={"readOnlyHint": True})
    async def recall(  # Hindsight >= 1.1.0: an omitted prefer_observations (None) takes the bank's default
        query: str,
        max_tokens: int = 4096,
        budget: str = "high",
        prefer_observations: bool | None = None,
        include_source_facts: bool | None = None,  # None: not sent (Hindsight's default is false)
        max_source_facts_tokens: int | None = None,
    ) -> dict:
        state["headers"].append(get_http_headers(include_all=True))
        state["calls"].append(("recall", query, budget))
        state["recall_tokens"].append(max_tokens)
        state["observations"].append(prefer_observations)
        state["source_args"].append((include_source_facts, max_source_facts_tokens))
        if raise_recall:
            raise RuntimeError("bad query: q_secret")  # reaches us as is_error
        if fail_recall(query) if callable(fail_recall) else fail_recall:
            return {"error": "recall exploded", "results": []}
        if not include_source_facts:  # Hindsight 1.1.0 always sends the keys, null unless asked for
            answer = {"results": memories(query), "source_facts": None, "source_facts_truncated": None}
        else:
            facts = source_facts(query) if callable(source_facts) else source_facts
            answer = {"results": memories(query), "source_facts": facts, "source_facts_truncated": sources_truncated}
        return answer if inline_contexts else with_context_refs(answer)

    if include_reflect:

        @mcp.tool(description="Synthesize an answer.", annotations={"readOnlyHint": True})
        async def reflect(
            query: str,
            context: str | None = None,
            budget: str = "low",
            max_tokens: int = 4096,
            response_schema: dict | None = None,
            include_based_on: bool | None = None,  # None: not sent
        ) -> dict:
            state["headers"].append(get_http_headers(include_all=True))
            state["calls"].append(("reflect", query, budget))
            state["reflect_args"].append(
                {
                    "context": context,
                    "budget": budget,
                    "max_tokens": max_tokens,
                    "response_schema": response_schema,
                    "include_based_on": include_based_on,
                }
            )
            if reflect_delay:
                await asyncio.sleep(reflect_delay)
            if reflect_result is not None:
                return reflect_result
            return {"text": "Overview", "structured_output": {"summary": "Overview", "queries": ["detail a"]}}

    if include_pages:

        @mcp.tool(description="Folder tree of the knowledge base.", annotations={"readOnlyHint": True})
        async def get_page_tree() -> dict:
            state["headers"].append(get_http_headers(include_all=True))
            state["calls"].append(("get_page_tree", None, None))
            return {"roots": tree}

        @mcp.tool(description="Search the knowledge base.", annotations={"readOnlyHint": True})
        async def search_pages(query: str, limit: int = 10, min_scores: dict | None = None) -> dict:
            state["headers"].append(get_http_headers(include_all=True))
            state["calls"].append(("search_pages", query, limit))
            found = hits(query)
            return {"results": found[:limit], "total": len(found)}

        @mcp.tool(description="Read one knowledge page.", annotations={"readOnlyHint": True})
        async def get_page(page_id: str) -> dict:
            state["headers"].append(get_http_headers(include_all=True))
            state["calls"].append(("get_page", page_id, None))
            if page_id not in page_store:
                return {"error": f"Page '{page_id}' not found in bank 'knowledge'"}
            return page_store[page_id]

    return mcp, state
