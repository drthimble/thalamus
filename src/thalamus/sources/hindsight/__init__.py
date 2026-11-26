"""Hindsight (vectorize-io/hindsight) as a read-only memory source."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from thalamus.core.capability import Capability
from thalamus.core.config import AppConfig, optional_secret, parse_section
from thalamus.core.drift import Contract, DriftWatch, smoke_warnings
from thalamus.core.envelope import Envelope
from thalamus.core.source import SmokeResult, SourceStatus, describe, elapsed_ms
from thalamus.sources.hindsight.capabilities import USED_BY, HindsightTools
from thalamus.sources.hindsight.config import HindsightConfig
from thalamus.sources.hindsight.upstream import HindsightUpstream

LOCK_PATH = Path(__file__).with_name("contract.lock.json")


class HindsightSource:
    lock_path: Path = LOCK_PATH

    def __init__(self, name: str, config: HindsightConfig, upstream: HindsightUpstream):
        self.name = name
        self.config = config
        self.upstream = upstream
        self.trust = config.trust
        self.purpose = config.purpose
        self.used_by = {up: [f"{name}_{suffix}" for suffix in tools] for up, tools in USED_BY.items()}
        self.drift = DriftWatch(self, config.drift_check_interval, config.url)
        self._tools = HindsightTools(name, config, upstream, self.drift.notices)

    def capabilities(self) -> list[Capability]:
        return self._tools.capabilities()

    async def contract(self) -> Contract:
        return await self.upstream.contract()

    async def search_hits(self, query: str) -> Envelope:
        return await self._tools.search_hits(query)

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
                detail = f"upstream tools missing: {sorted(report.missing)}"
                return SmokeResult(self.name, False, detail, elapsed_ms(started))
            items = await self._tools._recall(self.config.smoke_query, "low")
        except Exception as exc:
            return SmokeResult(self.name, False, describe(exc), elapsed_ms(started))
        warnings = smoke_warnings(self.name, report)
        return SmokeResult(self.name, True, f"recall ok ({len(items)} results)", elapsed_ms(started), warnings)


def build(name: str, section: dict[str, Any], app: AppConfig) -> HindsightSource:
    where = f"source {name!r}"
    config = parse_section(HindsightConfig, section, where)
    token = optional_secret(section, "token", where)
    return HindsightSource(name, config, HindsightUpstream(config.url, token, config.timeout))
