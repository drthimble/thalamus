"""Shared test doubles; importable as `fakes` through `pythonpath` in pyproject.toml."""

import asyncio
import json

import httpx2

from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.envelope import Envelope, Item, Trust
from knowledge_proxy.core.source import SmokeResult, SourceError


class FakeSource:
    """In-memory source for tests: one `<name>_echo` tool."""

    def __init__(self, name: str = "fake", trust: Trust = Trust.CURATED, purpose: str = "Fake source."):
        self.name = name
        self.trust = trust
        self.purpose = purpose
        self.started = False
        self.stopped = False

    def capabilities(self) -> list[Capability]:
        async def echo(text: str) -> Envelope:
            return Envelope(source=self.name, trust=self.trust, items=[Item(ref="echo", content=text)])

        return [Capability(f"{self.name}_echo", "Echo the input.", f"{self.name}:read", echo, timeout=10.0)]

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True

    async def smoke(self) -> SmokeResult:
        return SmokeResult(self.name, True, "ok")


class FakeForge:
    """In-memory forge (sources.wiki.forge.Forge): records pull requests, may fail; `check` answers as configured."""

    def __init__(self, fail: bool = False, errors: tuple[str, ...] = (), warnings: tuple[str, ...] = ()):
        self.fail = fail
        self.errors, self.warnings = list(errors), list(warnings)
        self.prs: list[dict[str, str]] = []

    async def open_pr(self, branch: str, base: str, title: str, body: str) -> str:
        if self.fail:
            raise SourceError("opening the pull request failed")
        self.prs.append({"branch": branch, "base": base, "title": title, "body": body})
        return f"https://git.example/tc/wiki/pulls/{len(self.prs)}"

    async def check(self) -> tuple[list[str], list[str]]:
        return self.errors, self.warnings


class HitSource:
    """A Searchable fake: answers with `items`, raises `error` or sleeps `delay` first; records the queries."""

    def __init__(self, name, trust=Trust.CURATED, items=(), error=None, delay=0.0, warnings=(), stale=False):
        self.name, self.trust = name, trust
        self.items, self.error, self.delay = list(items), error, delay
        self.warnings, self.stale = list(warnings), stale
        self.queries: list[str] = []

    async def search_hits(self, query: str) -> Envelope:
        self.queries.append(query)
        await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        return Envelope(self.name, self.trust, items=self.items, warnings=self.warnings, stale=self.stale)


class FakeReranker:
    """The Cohere/Jina rerank API: the score of a text is how often it contains "match"; may be down or slow."""

    def __init__(self):
        self.documents: list[str] = []
        self.down = False
        self.delay = 0.0

    async def handler(self, request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        self.documents += body["documents"]
        await asyncio.sleep(self.delay)
        if self.down:
            return httpx2.Response(503)
        scores = [text.count("match") / 10 for text in body["documents"]]
        results = [{"index": i, "relevance_score": score} for i, score in enumerate(scores)]
        return httpx2.Response(200, json={"results": results})
