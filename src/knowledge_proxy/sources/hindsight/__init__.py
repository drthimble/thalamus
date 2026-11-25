"""Hindsight (vectorize-io/hindsight) as a read-only memory source."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.config import AppConfig, optional_secret, parse_section
from knowledge_proxy.core.drift import Contract, DriftWatch, smoke_warnings
from knowledge_proxy.core.envelope import Envelope
from knowledge_proxy.core.source import SmokeResult, describe, elapsed_ms
from knowledge_proxy.sources.hindsight.capabilities import USED_BY, HindsightTools
from knowledge_proxy.sources.hindsight.config import HindsightConfig
from knowledge_proxy.sources.hindsight.upstream import HindsightUpstream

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
        self.drift = DriftWatch(self, config.drift_check_interval)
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
