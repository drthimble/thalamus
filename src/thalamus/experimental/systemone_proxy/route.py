"""The route: check the client's token, flatten and split the questions, forward the chunks, merge the answers.

Upstream answers pass through unchanged (status, body, Content-Type and Retry-After): Hindsight reads 422 as context
overflow and falls back on other errors. The proxy's own errors: 400 for a body that is no System One request, 401
for a bad token, 502 when the upstream cannot be reached or answers a split request with something that cannot be
merged, 504 on its timeout.

One log line per request, also when it fails: client, counts, status and duration; a failing upstream request adds a
warning of its own. Never `state` nor the questions: they hold memories."""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

import httpx2
from starlette.requests import Request
from starlette.responses import Response

from thalamus.core import lan
from thalamus.core.access import hash_token
from thalamus.experimental.systemone_proxy.config import ProxySettings
from thalamus.experimental.systemone_proxy.rewrite import flatten_questions, merge, split

log = logging.getLogger(__name__)

JSON = {"content-type": "application/json"}
PASSED_HEADERS = ("content-type", "retry-after")  # of an upstream answer; the rest stays behind


@dataclass(frozen=True)
class Upstream:
    """One upstream answer, or the proxy's own error in its place."""

    status: int
    body: bytes
    headers: dict[str, str] = field(default_factory=lambda: dict(JSON))

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    def response(self) -> Response:
        return Response(self.body, status_code=self.status, headers=self.headers)


class _Failed(Exception):
    """A chunk's upstream answer that is no success: it answers for the whole request and ends the other chunks."""

    def __init__(self, answer: Upstream):
        super().__init__(answer.status)
        self.answer = answer


def _error(status: int, detail: str) -> Upstream:
    return Upstream(status, json.dumps({"detail": detail}).encode())


def _no_constant(name: str) -> Any:
    raise ValueError(f"{name} is no JSON number")  # NaN and Infinity: Python reads them, no upstream would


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
        status: int | str = "error"  # an unexpected error rises on (Starlette answers 500), logged here as well
        try:
            answer = _error(401, "invalid token") if client is None else await self._answer(request, counts)
            status = answer.status
            return answer.response()
        finally:
            log.info(
                "systemone client=%s questions=%d flattened=%d chunks=%d status=%s duration=%.2fs",
                client or "-",
                counts["questions"],
                counts["flattened"],
                counts["chunks"],
                status,
                time.monotonic() - started,
            )

    async def _answer(self, request: Request, counts: dict[str, int]) -> Upstream:
        try:
            body = json.loads(await request.body(), parse_constant=_no_constant)
        except ValueError, RecursionError:
            return _error(400, "the body is no JSON")
        if not isinstance(body, dict) or not isinstance(body.get("questions"), dict):
            return _error(400, "no System One request: `questions` must be an object")
        questions, counts["flattened"] = flatten_questions(body["questions"])
        counts["questions"] = len(questions)
        chunks = split(questions, self.settings.config.max_questions)
        counts["chunks"] = len(chunks)
        base = {**body, "model": self.settings.config.upstream_model}
        answers = await self._send_all([{**base, "questions": chunk} for chunk in chunks])
        if isinstance(answers, Upstream):
            return answers  # the first chunk that failed, unchanged: no partial result
        if len(answers) == 1:
            return answers[0]
        try:
            merged = merge([json.loads(answer.body) for answer in answers])
        except ValueError:
            log.warning("systemone: an upstream answer of a split request cannot be merged")
            return _error(502, "upstream answer cannot be merged")
        return Upstream(answers[0].status, json.dumps(merged, ensure_ascii=False).encode())

    async def _send_all(self, bodies: list[dict[str, Any]]) -> list[Upstream] | Upstream:
        """The chunks' answers in order, at most max_parallel requests at once; or the first one that fails, and the
        other chunks are cancelled."""
        config = self.settings.config
        headers = {"Authorization": f"Bearer {self.settings.upstream_token}"} if self.settings.upstream_token else {}
        slots = asyncio.Semaphore(config.max_parallel)
        answers: list[Upstream | None] = [None] * len(bodies)
        async with httpx2.AsyncClient(
            trust_env=False, transport=self._transport, timeout=config.timeout, headers=headers
        ) as http:

            async def send(index: int, body: dict[str, Any]) -> None:
                async with slots:
                    answer = await self._send(http, body)
                if not answer.ok:
                    raise _Failed(answer)
                answers[index] = answer

            try:
                async with asyncio.TaskGroup() as group:
                    for index, body in enumerate(bodies):
                        group.create_task(send(index, body))
            except ExceptionGroup as errors:
                failed, other = errors.split(_Failed)
                if other is not None or failed is None:
                    raise
                return failed.exceptions[0].answer
        return [answer for answer in answers if answer is not None]

    async def _send(self, http: httpx2.AsyncClient, body: dict[str, Any]) -> Upstream:
        url = self.settings.endpoint
        try:
            response = await http.post(url, json=body)
        except httpx2.TimeoutException:
            log.warning("systemone: upstream timed out after %.0fs", self.settings.config.timeout)
            return _error(504, "upstream timed out")
        except httpx2.HTTPError as exc:  # no connection, a broken answer (DecodingError), ...
            if lan.applies(url, exc):
                log.warning(
                    "systemone: upstream unreachable (%s); on macOS check System Settings > Privacy & Security > "
                    "Local Network for %s",
                    type(exc).__name__,
                    lan.interpreter(),
                )
            else:
                log.warning("systemone: upstream failed (%s)", type(exc).__name__)
            return _error(502, "upstream unreachable or its answer unreadable")
        if response.status_code >= 400:
            log.warning("systemone: upstream answered %d", response.status_code)
        passed = {name: response.headers[name] for name in PASSED_HEADERS if name in response.headers}
        return Upstream(response.status_code, response.content, passed)
