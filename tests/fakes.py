"""Shared test doubles; importable as `fakes` through `pythonpath` in pyproject.toml."""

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

        return [Capability(f"{self.name}_echo", "Echo the input.", f"{self.name}:read", echo)]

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
