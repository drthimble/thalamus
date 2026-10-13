"""Hindsight (vectorize-io/hindsight) as a read-only memory source."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.config import AppConfig, ConfigError, resolve_secret
from knowledge_proxy.core.drift import Contract, DriftWatch, smoke_warnings
from knowledge_proxy.core.source import SmokeResult
from knowledge_proxy.sources.hindsight.capabilities import USED_BY, HindsightTools
from knowledge_proxy.sources.hindsight.config import HindsightConfig
from knowledge_proxy.sources.hindsight.upstream import HindsightUpstream

LOCK_PATH = Path(__file__).with_name("contract.lock.json")


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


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

    async def start(self) -> None:
        self.drift.start()

    async def stop(self) -> None:
        await self.drift.stop()

    async def smoke(self) -> SmokeResult:
        started = time.perf_counter()
        try:
            report = await self.drift.current()
            if report.missing:
                return SmokeResult(
                    self.name, False, f"upstream tools missing: {sorted(report.missing)}", _ms(started)
                )
            items = await self._tools._recall(self.config.smoke_query, "low")
        except Exception as exc:
            reason = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
            return SmokeResult(self.name, False, reason, _ms(started))
        warnings = smoke_warnings(self.name, report)
        return SmokeResult(self.name, True, f"recall ok ({len(items)} results)", _ms(started), warnings)


def build(name: str, section: dict[str, Any], app: AppConfig) -> HindsightSource:
    try:
        config = HindsightConfig(**section)
    except ValidationError as exc:
        raise ConfigError(f"source {name!r}: {exc}") from None
    try:
        token = resolve_secret(section, "token")
    except ConfigError as exc:
        raise ConfigError(f"source {name!r}: {exc}") from None
    return HindsightSource(name, config, HindsightUpstream(config.url, token, config.timeout))
