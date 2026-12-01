"""The route: check the client's token, flatten and split the questions, forward the chunks, merge the answers.

Upstream answers pass through unchanged (status and body): Hindsight reads 422 as context overflow and falls back on
other errors. The proxy's own errors: 400 for a body that is no System One request, 401 for a bad token, 502 when the
upstream cannot be reached or answers a split request with something that cannot be merged, 504 on its timeout.

One log line per request: client, counts, status and duration. Never `state` nor the questions: they hold memories."""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx2
from starlette.requests import Request
from starlette.responses import Response

from thalamus.core import lan
from thalamus.core.access import hash_token
from thalamus.experimental.systemone_proxy.config import ProxySettings
from thalamus.experimental.systemone_proxy.rewrite import flatten_questions, merge, split

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Upstream:
    """One upstream answer, or the proxy's own error in its place."""

    status: int
    body: bytes
    media_type: str | None = "application/json"

    def response(self) -> Response:
        return Response(self.body, status_code=self.status, media_type=self.media_type)


def _error(status: int, detail: str) -> Upstream:
    return Upstream(status, json.dumps({"detail": detail}).encode())


class SystemOneProxy:
    """POST /experimental/v1/systemone (`handle`). `transport` replaces the network in tests."""

    def __init__(self, settings: ProxySettings, transport: httpx2.AsyncBaseTransport | None = None):
        self.settings = settings
        self._transport = transport

    def client_of(self, request: Request) -> str | None:
        """The client name whose token the request carries, compared in constant time over all clients."""
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return None
        digest = hash_token(token.strip())
        found = None
        for name, expected in self.settings.config.clients.items():  # no early exit: same work for every token
            if hmac.compare_digest(digest, expected):
                found = name
        return found

    async def handle(self, request: Request) -> Response:
        started = time.monotonic()
        counts = {"questions": 0, "flattened": 0, "chunks": 0}
        client = self.client_of(request)
        if client is None:
            answer = _error(401, "invalid token")
        else:
            answer = await self._answer(request, counts)
        log.info(
            "systemone client=%s questions=%d flattened=%d chunks=%d status=%d duration=%.2fs",
            client or "-",
            counts["questions"],
            counts["flattened"],
            counts["chunks"],
            answer.status,
            time.monotonic() - started,
        )
        return answer.response()

    async def _answer(self, request: Request, counts: dict[str, int]) -> Upstream:
        try:
            body = json.loads(await request.body())
        except ValueError:
            return _error(400, "the body is no JSON")
        if not isinstance(body, dict) or not isinstance(body.get("questions"), dict):
            return _error(400, "no System One request: `questions` must be an object")
        questions, counts["flattened"] = flatten_questions(body["questions"])
        counts["questions"] = len(questions)
        chunks = split(questions, self.settings.config.max_questions)
        counts["chunks"] = len(chunks)
        base = {**body, "model": self.settings.config.upstream_model}
        answers = await self._send_all([{**base, "questions": chunk} for chunk in chunks])
        failed = next((answer for answer in answers if not 200 <= answer.status < 300), None)
        if failed is not None:
            return failed  # the first failing chunk, unchanged: no partial result
        if len(answers) == 1:
            return answers[0]
        try:
            merged = merge([json.loads(answer.body) for answer in answers])
        except ValueError:
            log.warning("systemone: an upstream answer of a split request cannot be merged")
            return _error(502, "upstream answer cannot be merged")
        return Upstream(answers[0].status, json.dumps(merged, ensure_ascii=False).encode())

    async def _send_all(self, bodies: list[dict[str, Any]]) -> list[Upstream]:
        config = self.settings.config
        headers = {"Authorization": f"Bearer {self.settings.upstream_token}"} if self.settings.upstream_token else {}
        slots = asyncio.Semaphore(config.max_parallel)
        async with httpx2.AsyncClient(
            trust_env=False, transport=self._transport, timeout=config.timeout, headers=headers
        ) as http:

            async def send(body: dict[str, Any]) -> Upstream:
                async with slots:
                    return await self._send(http, body)

            return list(await asyncio.gather(*(send(body) for body in bodies)))

    async def _send(self, http: httpx2.AsyncClient, body: dict[str, Any]) -> Upstream:
        url = self.settings.endpoint
        try:
            response = await http.post(url, json=body)
        except httpx2.TimeoutException:
            log.warning("systemone: upstream timed out after %.0fs", self.settings.config.timeout)
            return _error(504, "upstream timed out")
        except httpx2.TransportError as exc:
            if lan.applies(url, exc):
                log.warning(
                    "systemone: upstream unreachable (%s); on macOS check System Settings > Privacy & Security > "
                    "Local Network for %s",
                    type(exc).__name__,
                    lan.interpreter(),
                )
            else:
                log.warning("systemone: upstream unreachable (%s)", type(exc).__name__)
            return _error(502, "upstream unreachable")
        if response.status_code >= 400:
            log.warning("systemone: upstream answered %d", response.status_code)
        media_type = response.headers.get("content-type")
        return Upstream(response.status_code, response.content, media_type)
