"""MCP client to Hindsight.

A plain `fastmcp.Client` (not `ProxyClient`): FastMCP proxies forward inbound request headers
upstream by default; a plain client sends only its own token. Hindsight reports errors as a normal
result with an `error` field, which is turned into SourceError here.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

from knowledge_proxy.core.drift import Contract
from knowledge_proxy.core.source import SourceError

log = logging.getLogger(__name__)

MAX_ERROR = 300


def _short(text: str) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= MAX_ERROR else text[: MAX_ERROR - 1] + "…"


class HindsightUpstream:
    def __init__(self, url: str, token: str, timeout: float):
        self._url = url
        self._token = token
        self._timeout = timeout

    def _client(self, timeout: float) -> Client:
        # mode="legacy": Hindsight runs FastMCP 3 (classic initialize handshake); saves a round trip.
        return Client(StreamableHttpTransport(self._url, auth=self._token), timeout=timeout, mode="legacy")

    async def call(self, tool: str, arguments: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        limit = timeout or self._timeout
        try:
            # The client timeout also caps every HTTP read, so it must be this call's limit; asyncio.timeout bounds
            # all requests of the call, but session teardown may overshoot. The hard bound is Capability.timeout.
            async with asyncio.timeout(limit):
                async with self._client(limit) as client:
                    result = await client.call_tool(tool, arguments, timeout=limit, raise_on_error=False)
        except Exception as exc:
            log.warning("hindsight %s call failed: %r", tool, exc)
            raise SourceError(f"hindsight {tool} call failed ({type(exc).__name__})") from exc
        if result.is_error:
            text = _short(_text(result))
            log.warning("hindsight %s returned an error: %s", tool, text)
            raise SourceError(f"hindsight {tool} failed (upstream error)")  # detail stays in the log
        payload = _payload(result)
        if payload.get("error"):
            log.warning("hindsight %s reported an error: %s", tool, _short(payload["error"]))
            raise SourceError(f"hindsight {tool} failed (upstream error)")
        return payload

    async def contract(self) -> Contract:
        async with asyncio.timeout(self._timeout):
            async with self._client(self._timeout) as client:
                tools = await client.list_tools()
                info = client.server_info
        return {
            "server_version": info.version if info else None,
            "tools": {
                t.name: {
                    "description": t.description,
                    "input_schema": t.input_schema,
                    "output_schema": t.output_schema,
                    "annotations": (
                        t.annotations.model_dump(by_alias=True, exclude_none=True, mode="json")
                        if t.annotations
                        else None
                    ),
                }
                for t in tools
            },
        }


def _text(result: Any) -> str:
    return "\n".join(getattr(block, "text", "") for block in result.content or [])


def _payload(result: Any) -> dict[str, Any]:
    data: Any = result.structured_content
    if isinstance(data, dict) and set(data) == {"result"}:
        data = data["result"]  # FastMCP wraps non-object return values as {"result": ...}
    if data is None:
        data = _text(result)
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except json.JSONDecodeError as exc:
            log.warning("hindsight returned non-JSON text: %s", _short(data))
            raise SourceError("hindsight returned a non-JSON result") from exc
    if not isinstance(data, dict):
        raise SourceError("hindsight returned an unexpected result shape")
    return data
