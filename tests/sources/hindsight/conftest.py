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


def make_fake_hindsight(
    *,
    memories=default_memories,
    reflect_result=None,
    reflect_delay=0.0,
    fail_recall=False,
    raise_recall=False,
    include_reflect=True,
    recall_description="Search memories.",
):
    mcp = FastMCP("fake-hindsight", version="0.10.2")
    state: dict[str, list] = {
        "headers": [],
        "calls": [],
        "reflect_args": [],
        "recall_tokens": [],
        "recall_prefer_observations": [],
    }

    @mcp.tool(description=recall_description, annotations={"readOnlyHint": True})
    async def recall(
        query: str, max_tokens: int = 4096, budget: str = "high", prefer_observations: bool = False
    ) -> dict:
        state["headers"].append(get_http_headers(include_all=True))
        state["calls"].append(("recall", query, budget))
        state["recall_tokens"].append(max_tokens)
        state["recall_prefer_observations"].append(prefer_observations)
        if raise_recall:
            raise RuntimeError("recall crashed: postgres://user:pw@db/hindsight")  # reaches us as is_error
        if fail_recall(query) if callable(fail_recall) else fail_recall:
            return {"error": "recall exploded", "results": []}
        return {"results": memories(query)}

    if include_reflect:

        @mcp.tool(description="Synthesize an answer.", annotations={"readOnlyHint": True})
        async def reflect(
            query: str,
            context: str | None = None,
            budget: str = "low",
            max_tokens: int = 4096,
            response_schema: dict | None = None,
        ) -> dict:
            state["headers"].append(get_http_headers(include_all=True))
            state["calls"].append(("reflect", query, budget))
            state["reflect_args"].append(
                {"context": context, "budget": budget, "max_tokens": max_tokens, "response_schema": response_schema}
            )
            if reflect_delay:
                await asyncio.sleep(reflect_delay)
            if reflect_result is not None:
                return reflect_result
            return {"text": "Overview", "structured_output": {"summary": "Overview", "queries": ["detail a"]}}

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
