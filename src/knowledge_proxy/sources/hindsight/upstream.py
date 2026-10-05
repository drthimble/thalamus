"""MCP client to Hindsight.

A plain `fastmcp.Client` (not `ProxyClient`): FastMCP proxies forward inbound request headers
upstream by default; a plain client sends only its own token. Hindsight reports errors as a normal
result with an `error` field, which is turned into SourceError here.
"""

from __future__ import annotations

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

    def _client(self) -> Client:
        return Client(StreamableHttpTransport(self._url, auth=self._token), timeout=self._timeout)

    async def call(self, tool: str, arguments: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        try:
            async with self._client() as client:
                result = await client.call_tool(tool, arguments, timeout=timeout, raise_on_error=False)
        except Exception as exc:
            log.warning("hindsight %s call failed: %r", tool, exc)
            raise SourceError(f"hindsight {tool} call failed ({type(exc).__name__})") from exc
        if result.is_error:
            raise SourceError(f"hindsight {tool} failed: {_short(_text(result))}")
        payload = _payload(result)
        if payload.get("error"):
            raise SourceError(f"hindsight {tool} failed: {_short(payload['error'])}")
        return payload

    async def contract(self) -> Contract:
        async with self._client() as client:
            tools = await client.list_tools()
            info = client.server_info
        return {
            "server_version": info.version if info else None,
            "tools": {
                t.name: {
                    "description": t.description,
                    "input_schema": t.input_schema,
                    "annotations": t.annotations.model_dump(exclude_none=True) if t.annotations else None,
                }
                for t in tools
            },
        }


def _text(result: Any) -> str:
    return "\n".join(getattr(block, "text", "") for block in result.content or [])


def _payload(result: Any) -> dict[str, Any]:
    structured = result.structured_content
    if isinstance(structured, dict):
        if set(structured) == {"result"} and isinstance(structured["result"], dict):
            return structured["result"]
        return structured
    try:
        data = json.loads(_text(result))
    except json.JSONDecodeError as exc:
        raise SourceError("hindsight returned a non-JSON result") from exc
    if not isinstance(data, dict):
        raise SourceError("hindsight returned an unexpected result shape")
    return data
