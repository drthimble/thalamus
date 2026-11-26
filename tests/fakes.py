"""Shared test doubles; importable as `fakes` through `pythonpath` in pyproject.toml."""

import asyncio
import contextlib
import tempfile
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path

from fastmcp import FastMCP

from thalamus.core.access import CLIENT, TomlClients, hash_token
from thalamus.core.capability import Capability
from thalamus.core.config import AppConfig, ClientConfig, ServerConfig
from thalamus.core.connections import CONNECTION_KINDS
from thalamus.core.envelope import Envelope, Item, Trust
from thalamus.core.observability import CallLog
from thalamus.core.search_all import SearchAll
from thalamus.core.source import Source, SmokeResult, SourceError
from thalamus.core.stand import Live
from thalamus.interfaces.mcp.server import build_server


def app(data_dir: Path, sources: dict | None = None, **settings) -> AppConfig:
    """An AppConfig without clients: `sources` (name -> raw section), data under `data_dir`; `settings` (semantic,
    search_all) as given."""
    return AppConfig(
        path=data_dir / "kp.toml",
        server=ServerConfig(),
        include=(),
        connections={kind: {} for kind in CONNECTION_KINDS},
        sources=sources or {},
        clients={},
        data_dir=data_dir,
        **settings,
    )


def clients(
    reads: dict[str, list[str]],
    waits: dict[str, float] | None = None,
    writes: dict[str, list[str]] | None = None,
    max_trust: dict[str, Trust] | None = None,
) -> TomlClients:
    """`reads`: client name -> its `read`. Each client's token is `tok-<name>`; its `wait`, `write` and `max_trust` are
    the ones in `waits`, `writes` and `max_trust` (else none)."""
    waits, writes, max_trust = waits or {}, writes or {}, max_trust or {}
    return TomlClients(
        {
            name: ClientConfig(
                token_sha256=hash_token(f"tok-{name}"),
                read=read,
                write=writes.get(name, []),
                max_trust=max_trust.get(name),
                wait=waits.get(name),
            )
            for name, read in reads.items()
        }
    )


SERVED = 'web_url = "https://g.x/a/kp_fake"\nrepo_url = "https://g.x/a/kp_fake.git"\nforge = "forgejo"\n'


@contextlib.asynccontextmanager
async def serve(
    sources: list[Source],
    log: Path | CallLog,
    reads: dict[str, list[str]],
    waits: dict[str, float] | None = None,
    writes: dict[str, list[str]] | None = None,
    *,
    server: ServerConfig | None = None,
    search_all: SearchAll | None = None,
) -> AsyncIterator[FastMCP]:
    """The MCP server on a Live state of `sources` (built, not started) for the clients in `reads`, `waits` and
    `writes` (see `clients`), calls logged to `log` (a path or a CallLog). `search_all` replaces the state's
    memory_search_all. Live starts the sources and, when the block ends, stops them and closes `search_all`.
    `server.log_queries` also goes into the config file: Live sets the switch from there."""
    call_log = log if isinstance(log, CallLog) else CallLog(log)
    access = clients(reads, waits, writes)
    built = {source.name: source for source in sources}
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "kp.toml"
        sections = "".join(f'\n[sources.{name}]\nwiki = "kp_fake"\npurpose = "-"\n' for name in built)
        switch = "[server]\nlog_queries = true\n\n" if server is not None and server.log_queries else ""
        path.write_text(switch + "[wikis.kp_fake]\n" + SERVED + sections, encoding="utf-8")
        builders = {"wiki": lambda name, section, app: built[name]}
        live = await Live.start(path, access=lambda stand: access, env={}, builders=builders)
        try:
            if search_all is not None:
                live.current = replace(live.current, search_all=search_all)
            yield build_server(live, lambda: live.access, call_log, server=server or ServerConfig())
        finally:
            await live.close()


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


class WhoAmISource(FakeSource):
    """One tool, `<name>_whoami`: names the calling client; with `hold` it first sets `entered`, then waits until
    `release` is set."""

    def __init__(self, name: str = "alpha", purpose: str = "Fake source."):
        super().__init__(name, purpose=purpose)
        self.release = asyncio.Event()
        self.entered = asyncio.Event()

    def capabilities(self) -> list[Capability]:
        async def whoami(text: str, hold: bool = False) -> Envelope:
            if hold:
                self.entered.set()
                await self.release.wait()
            return Envelope(source=self.name, trust=self.trust, items=[Item(ref="who", content=str(CLIENT.get()))])

        return [Capability(f"{self.name}_whoami", "Names the caller.", f"{self.name}:read", whoami, timeout=10.0)]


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
