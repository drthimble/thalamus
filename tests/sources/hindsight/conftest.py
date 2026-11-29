"""Hindsight fixtures: the fake MCP server from tests/fake_hindsight.py."""

from contextlib import AsyncExitStack

import pytest
from fastmcp.utilities.tests import run_server_async

from fake_hindsight import make_fake_hindsight


@pytest.fixture
async def hindsight_server():
    """Factory: `url, state = await hindsight_server(**options)` starts a fake on a free port."""
    async with AsyncExitStack() as stack:

        async def start(**options):
            mcp, state = make_fake_hindsight(**options)
            url = await stack.enter_async_context(run_server_async(mcp))
            return url, state

        yield start
