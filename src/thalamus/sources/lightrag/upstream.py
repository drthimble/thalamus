"""REST client to LightRAG (1.5.x) and its contract from /openapi.json.

The source builds every request itself, so no client header reaches LightRAG; the key goes only to `url`
(no redirects, no proxy settings from the environment). Failures become SourceErrors with generic texts;
LightRAG's own text goes to the log only, because it may hold internal addresses or foreign instructions.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterable
from typing import Any

import httpx2

from thalamus.core.drift import Contract
from thalamus.core.privacy import detail
from thalamus.core.source import SourceError, one_line

log = logging.getLogger(__name__)

REF = "#/components/schemas/"


class LightRagUpstream:
    def __init__(
        self,
        url: str,
        token: str | None,
        workspace: str | None,
        transport: httpx2.AsyncBaseTransport | None = None,
    ):
        self._url = url.rstrip("/")
        self._token = token  # never logged or echoed
        self._workspace = workspace
        self._transport = transport

    def _headers(self, default_workspace: bool) -> dict[str, str]:
        headers = {"X-API-Key": self._token} if self._token else {}
        if self._workspace and not default_workspace:
            headers["LIGHTRAG-WORKSPACE"] = self._workspace
        return headers

    async def request(
        self,
        op: str,
        method: str,
        path: str,
        timeout: float,
        body: dict[str, Any] | None = None,
        *,
        default_workspace: bool = False,
    ) -> dict[str, Any]:
        """One request; `timeout` caps every read and the whole call. `op` names the tool in messages;
        `default_workspace` leaves out the workspace header (thalamus smoke compares both)."""
        headers = self._headers(default_workspace)
        try:
            async with asyncio.timeout(timeout):
                async with httpx2.AsyncClient(
                    trust_env=False, follow_redirects=False, transport=self._transport
                ) as client:
                    response = await client.request(
                        method, self._url + path, json=body, headers=headers, timeout=timeout
                    )
        except (TimeoutError, httpx2.TimeoutException) as exc:
            log.warning("lightrag %s timed out after %gs: %s: %s", op, timeout, type(exc).__name__, detail(exc))
            raise SourceError(f"lightrag {op} failed (timeout after {timeout:g}s)") from exc
        except httpx2.TransportError as exc:
            log.warning("lightrag %s unreachable: %s: %s", op, type(exc).__name__, detail(exc))
            raise SourceError(f"lightrag {op} failed (unreachable)") from exc
        except httpx2.DecodingError as exc:  # a broken compressed body; no TransportError
            log.warning("lightrag %s returned an undecodable body: %s: %s", op, type(exc).__name__, detail(exc))
            raise SourceError(f"lightrag {op} failed (upstream error)") from exc
        status = response.status_code
        if status in (401, 403):
            log.warning("lightrag %s answered HTTP %s: %s", op, status, detail(one_line(response.text)))
            raise SourceError(f"lightrag {op} failed (HTTP {status}, check the API key)")
        if not response.is_success:
            log.warning("lightrag %s answered HTTP %s: %s", op, status, detail(one_line(response.text)))
            raise SourceError(f"lightrag {op} failed (upstream error)")
        try:
            data = response.json()
        except ValueError as exc:
            log.warning("lightrag %s returned non-JSON: %s", op, detail(one_line(response.text)))
            raise SourceError(f"lightrag {op} failed (upstream error)") from exc
        if not isinstance(data, dict):
            log.warning("lightrag %s returned %s instead of an object", op, type(data).__name__)
            raise SourceError(f"lightrag {op} failed (upstream error)")
        return data

    async def contract(self, operations: Iterable[str], timeout: float) -> Contract:
        return contract_from_openapi(await self.request("contract", "GET", "/openapi.json", timeout), operations)


def contract_from_openapi(spec: dict[str, Any], operations: Iterable[str]) -> Contract:
    """The pinned part of an OpenAPI document: per used operation ("POST /query") its parameters, request
    schema and 200 response schema, local `$ref`s resolved. An operation the document lacks is left out."""
    schemas = (spec.get("components") or {}).get("schemas") or {}
    paths = spec.get("paths") or {}
    tools: dict[str, Any] = {}
    for key in operations:
        method, path = key.split(" ", 1)
        op = (paths.get(path) or {}).get(method.lower())
        if not isinstance(op, dict):
            continue
        tools[key] = {
            "parameters": _resolve(op.get("parameters") or [], schemas),
            "request": _resolve(_json_schema(op.get("requestBody")), schemas),
            "response": _resolve(_json_schema((op.get("responses") or {}).get("200")), schemas),
        }
    return {"server_version": (spec.get("info") or {}).get("version"), "tools": tools}


def _json_schema(part: Any) -> Any:
    if not isinstance(part, dict):
        return None
    return ((part.get("content") or {}).get("application/json") or {}).get("schema")


def _resolve(node: Any, schemas: dict[str, Any], seen: tuple[str, ...] = ()) -> Any:
    """Inline `#/components/schemas/<name>` references; keys next to a `$ref` win. A cyclic or unknown
    reference stays as it is."""
    if isinstance(node, list):
        return [_resolve(item, schemas, seen) for item in node]
    if not isinstance(node, dict):
        return node
    out = {key: _resolve(value, schemas, seen) for key, value in node.items() if key != "$ref"}
    ref = node.get("$ref")
    if ref is None:
        return out
    name = ref[len(REF) :] if isinstance(ref, str) and ref.startswith(REF) else None
    if name is None or name in seen or name not in schemas:
        return {"$ref": ref, **out}
    target = _resolve(schemas[name], schemas, (*seen, name))
    return {**target, **out} if isinstance(target, dict) else target
