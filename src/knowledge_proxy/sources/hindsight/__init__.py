"""Hindsight (vectorize-io/hindsight) as a read-only memory source."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.config import AppConfig, ConfigError, resolve_secret
from knowledge_proxy.core.drift import Contract, DriftReport, LockError, compare, load_lock
from knowledge_proxy.core.envelope import Notice
from knowledge_proxy.core.source import DisableFn, SmokeResult
from knowledge_proxy.sources.hindsight.capabilities import USED_BY, HindsightTools
from knowledge_proxy.sources.hindsight.config import HindsightConfig
from knowledge_proxy.sources.hindsight.upstream import HindsightUpstream

log = logging.getLogger(__name__)

LOCK_PATH = Path(__file__).with_name("contract.lock.json")
RETRY_AFTER_FAILURE = 60.0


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
        self.drift = DriftReport()
        self.used_by = {up: [f"{name}_{suffix}" for suffix in tools] for up, tools in USED_BY.items()}
        self._tools = HindsightTools(name, config, upstream, self.warnings)
        self._task: asyncio.Task | None = None

    def capabilities(self) -> list[Capability]:
        return self._tools.capabilities()

    async def contract(self) -> Contract:
        return await self.upstream.contract()

    def warnings(self) -> list[Notice]:
        if not self.drift.changed:
            return []
        changed = ", ".join(sorted(self.drift.changed))
        return [
            Notice(
                "upstream_drift",
                f"Upstream tools changed ({changed}): facade update due – kp upstream diff {self.name}",
            )
        ]

    async def check_drift(self, disable: DisableFn) -> DriftReport:
        current = await self.contract()
        try:
            lock = load_lock(self.lock_path)
        except LockError as exc:
            log.error("%s: %s", self.name, exc)
            lock = None  # missing upstream tools are still disabled
        report = compare(lock, current, set(self.used_by))
        self.drift = report
        if report.missing:
            names = {tool for up in report.missing for tool in self.used_by[up]}
            disable(names)
            log.error("%s: upstream tools missing %s, disabled %s", self.name, sorted(report.missing), sorted(names))
        if report.changed:
            log.warning("%s: upstream changed %s; run `kp upstream diff %s`", self.name, sorted(report.changed), self.name)
        if report.added:
            log.info("%s: new upstream tools (not exposed): %s", self.name, sorted(report.added))
        if report.version_changed:
            log.info("%s: upstream server version changed", self.name)
        if report.no_lock:
            log.warning("%s: no contract lock; run `kp upstream accept %s`", self.name, self.name)
        return report

    async def start(self, disable: DisableFn) -> None:
        self._task = asyncio.create_task(self._drift_loop(disable))

    async def _drift_loop(self, disable: DisableFn) -> None:
        while True:
            try:
                await self.check_drift(disable)
                delay = self.config.drift_check_interval
            except Exception as exc:
                log.warning("%s: drift check failed: %r", self.name, exc)
                delay = min(RETRY_AFTER_FAILURE, self.config.drift_check_interval)
            await asyncio.sleep(delay)

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def smoke(self) -> SmokeResult:
        started = time.perf_counter()
        try:
            report = compare(load_lock(self.lock_path), await self.contract(), set(self.used_by))
            if report.missing:
                return SmokeResult(
                    self.name, False, f"upstream tools missing: {sorted(report.missing)}", _ms(started)
                )
            items = await self._tools._recall(self.config.smoke_query, "low")
        except Exception as exc:
            reason = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
            return SmokeResult(self.name, False, reason, _ms(started))
        warnings = []
        if report.no_lock:
            warnings.append(f"no contract lock – run `kp upstream accept {self.name}`")
        if report.changed:
            warnings.append(f"upstream changed {sorted(report.changed)} – run `kp upstream diff {self.name}`")
        detail = f"recall ok ({len(items)} results)"
        if report.added:
            detail += f"; new upstream tools, not exposed: {sorted(report.added)}"
        if report.version_changed:
            detail += "; upstream server version changed"
        return SmokeResult(self.name, True, detail, _ms(started), warnings)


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
