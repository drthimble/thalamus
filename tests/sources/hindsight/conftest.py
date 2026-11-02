"""Fake Hindsight MCP server: same tool names and result shapes as Hindsight 0.10."""

import asyncio
from contextlib import AsyncExitStack
from typing import Any

import pytest
from fastmcp import FastMCP
from fastmcp.server.dependencies import get_http_headers
from fastmcp.utilities.tests import run_server_async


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
):
    mcp = FastMCP("fake-hindsight", version="0.10.2")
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
            raise RuntimeError("recall crashed: postgres://user:pw@db/hindsight")  # reaches us as is_error
        if fail_recall(query) if callable(fail_recall) else fail_recall:
            return {"error": "recall exploded", "results": []}
        if not include_source_facts:  # Hindsight 1.1.0 always sends the keys, null unless asked for
            return {"results": memories(query), "source_facts": None, "source_facts_truncated": None}
        facts = source_facts(query) if callable(source_facts) else source_facts
        return {"results": memories(query), "source_facts": facts, "source_facts_truncated": sources_truncated}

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
        async def get_knowledge_base_tree() -> dict:
            state["headers"].append(get_http_headers(include_all=True))
            state["calls"].append(("get_knowledge_base_tree", None, None))
            return {"roots": tree}

        @mcp.tool(description="Search the knowledge base.", annotations={"readOnlyHint": True})
        async def search_knowledge_base(query: str, limit: int = 10) -> dict:
            state["headers"].append(get_http_headers(include_all=True))
            state["calls"].append(("search_knowledge_base", query, limit))
            found = hits(query)
            return {"results": found[:limit], "total": len(found)}

        @mcp.tool(description="Read one knowledge page.", annotations={"readOnlyHint": True})
        async def get_knowledge_page(page_id: str) -> dict:
            state["headers"].append(get_http_headers(include_all=True))
            state["calls"].append(("get_knowledge_page", page_id, None))
            if page_id not in page_store:
                return {"error": f"Knowledge page '{page_id}' not found in bank 'knowledge'"}
            return page_store[page_id]

    return mcp, state


@pytest.fixture
async def hindsight_server():
    """Factory: `url, state = await hindsight_server(**options)` starts a fake on a free port."""
    async with AsyncExitStack() as stack:

        async def start(**options):
            mcp, state = make_fake_hindsight(**options)
            url = await stack.enter_async_context(run_server_async(mcp))
            return url, state

        yield start
