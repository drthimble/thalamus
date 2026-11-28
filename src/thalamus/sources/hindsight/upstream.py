"""MCP client to Hindsight.

A plain `fastmcp.Client` (not `ProxyClient`): FastMCP proxies forward inbound request headers
upstream by default; a plain client sends only its own token. Its HTTP client takes no proxy settings
from the environment. Hindsight reports errors as a normal result with an `error` field, which is turned
into SourceError here.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import httpx2
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

from thalamus.core.drift import Contract
from thalamus.core.privacy import detail
from thalamus.core.source import SourceError, one_line

log = logging.getLogger(__name__)


def _http_client(
    headers: dict[str, str] | None = None,
    timeout: httpx2.Timeout | None = None,
    auth: httpx2.Auth | None = None,
    **_: Any,
) -> httpx2.AsyncClient:
    """The MCP SDK's default client (same timeouts), but without proxy settings from the environment: a proxy
    there (HTTP_PROXY, HTTPS_PROXY, ALL_PROXY) would get the token. SSL_CERT_FILE and SSL_CERT_DIR are ignored
    as well (a private CA belongs in the system trust store). FastMCP passes `follow_redirects=True` to
    every factory; it is dropped, the transport follows redirects within the origin itself."""
    return httpx2.AsyncClient(
        headers=headers, timeout=timeout or httpx2.Timeout(30.0, read=300.0), auth=auth, trust_env=False
    )


class HindsightUpstream:
    def __init__(self, url: str, token: str | None, timeout: float):  # None: an open endpoint, no auth header
        self._url = url
        self._token = token
        self._timeout = timeout  # of the contract fetch; each call names its own

    def _client(self, timeout: float) -> Client:
        # mode="legacy": Hindsight runs FastMCP 3 (classic initialize handshake); saves a round trip.
        transport = StreamableHttpTransport(self._url, auth=self._token, httpx_client_factory=_http_client)
        return Client(transport, timeout=timeout, mode="legacy")

    async def call(self, tool: str, arguments: dict[str, Any], timeout: float) -> dict[str, Any]:
        try:
            # The client timeout also caps every HTTP read, so it must be this call's limit; asyncio.timeout bounds
            # all requests of the call, but session teardown may overshoot. The hard bound is Capability.timeout.
            async with asyncio.timeout(timeout):
                async with self._client(timeout) as client:
                    result = await client.call_tool(tool, arguments, timeout=timeout, raise_on_error=False)
        except Exception as exc:
            log.warning("hindsight %s call failed: %s: %s", tool, type(exc).__name__, detail(exc))
            raise SourceError(f"hindsight {tool} call failed ({type(exc).__name__})") from exc
        if result.is_error:
            text = one_line(_text(result))
            log.warning("hindsight %s returned an error: %s", tool, detail(text))
            raise SourceError(f"hindsight {tool} failed (upstream error)")  # the text goes to the log only
        payload = _payload(result)
        if payload.get("error"):
            log.warning("hindsight %s reported an error: %s", tool, detail(one_line(payload["error"])))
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
            log.warning("hindsight returned non-JSON text: %s", detail(one_line(data)))
            raise SourceError("hindsight returned a non-JSON result") from exc
    if not isinstance(data, dict):
        raise SourceError("hindsight returned an unexpected result shape")
    return data
