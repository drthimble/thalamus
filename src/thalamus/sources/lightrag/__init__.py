"""LightRAG (HKUDS/LightRAG) as a read-only document source."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from thalamus.core.capability import Capability
from thalamus.core.config import AppConfig, optional_secret, parse_section
from thalamus.core.drift import Contract, DriftWatch, smoke_warnings
from thalamus.core.envelope import Envelope
from thalamus.core.source import SmokeResult, SourceStatus, describe, elapsed_ms
from thalamus.sources.lightrag.capabilities import USED_BY, LightRagTools
from thalamus.sources.lightrag.config import LightRagConfig
from thalamus.sources.lightrag.upstream import LightRagUpstream

LOCK_PATH = Path(__file__).with_name("contract.lock.json")
MAX_LISTED = 5  # failed documents named in a smoke warning
# memory_search_all (spec §11a): graph and passages like <name>_search; "naive" would skip LightRAG's LLM
SEARCH_ALL_MODE = "mix"


class LightRagSource:
    lock_path: Path = LOCK_PATH

    def __init__(self, name: str, config: LightRagConfig, upstream: LightRagUpstream):
        self.name = name
        self.config = config
        self.upstream = upstream
        self.trust = config.trust
        self.purpose = config.purpose
        self.used_by = {op: [f"{name}_{suffix}" for suffix in tools] for op, tools in USED_BY.items()}
        self.drift = DriftWatch(self, config.drift_check_interval, config.url)
        self._tools = LightRagTools(name, config, upstream, self.drift.notices)

    def capabilities(self) -> list[Capability]:
        return self._tools.capabilities()

    async def contract(self) -> Contract:
        return await self.upstream.contract(self.used_by, self.config.timeout)

    async def search_hits(self, query: str) -> Envelope:
        """Candidates for memory_search_all: the search of <name>_search with the configured budget (spec §11a)."""
        return await self._tools.search(query, SEARCH_ALL_MODE)

    async def start(self) -> None:
        self.drift.start()

    async def stop(self) -> None:
        await self.drift.stop()

    async def status(self) -> SourceStatus:
        """Unreachable while the upstream check fails, else ready."""
        return self.drift.status()

    async def smoke(self) -> SmokeResult:
        started = time.perf_counter()
        try:
            report = await self.drift.current()
            if report.missing:
                detail = f"upstream operations missing: {sorted(report.missing)}"
                return SmokeResult(self.name, False, detail, elapsed_ms(started))
            documents = await self._tools.documents()
            found = await self._tools.search(self.config.smoke_query, "naive")
            ignored = self.config.workspace is not None and await self._same_as_default(documents)
        except Exception as exc:
            return SmokeResult(self.name, False, describe(exc), elapsed_ms(started))
        warnings = smoke_warnings(self.name, report)
        if ignored:
            warnings.append(
                f"workspace {self.config.workspace!r} seems ignored by LightRAG: it lists the same documents as the "
                "default workspace"
            )
        failed = [item.ref for item in documents.items if item.meta.get("status") == "failed"]
        if failed:
            more = " …" if len(failed) > MAX_LISTED else ""
            warnings.append(f"failed documents ({len(failed)}): {', '.join(failed[:MAX_LISTED])}{more}")
        detail = f"{len(documents.items)} documents, search ok ({len(found.items)} results)"
        return SmokeResult(self.name, True, detail, elapsed_ms(started), warnings)

    async def _same_as_default(self, documents: Envelope) -> bool:
        """True if the workspace lists exactly the documents of the default workspace: LightRAG then ignores the
        header, and this instance would show another collection."""
        default = await self._tools.documents(default_workspace=True)
        own = {item.ref for item in documents.items}
        return bool(own) and own == {item.ref for item in default.items}


def build(name: str, section: dict[str, Any], app: AppConfig) -> LightRagSource:
    where = f"source {name!r}"
    config = parse_section(LightRagConfig, section, where)
    token = optional_secret(section, "token", where)
    return LightRagSource(name, config, LightRagUpstream(config.url, token, config.workspace))
