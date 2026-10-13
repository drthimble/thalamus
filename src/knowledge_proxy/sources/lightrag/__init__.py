"""LightRAG (HKUDS/LightRAG) as a read-only document source."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.config import AppConfig, ConfigError, resolve_secret
from knowledge_proxy.core.drift import Contract, DriftWatch, smoke_warnings
from knowledge_proxy.core.envelope import Envelope
from knowledge_proxy.core.source import SmokeResult
from knowledge_proxy.sources.lightrag.capabilities import USED_BY, LightRagTools
from knowledge_proxy.sources.lightrag.config import LightRagConfig
from knowledge_proxy.sources.lightrag.upstream import LightRagUpstream

LOCK_PATH = Path(__file__).with_name("contract.lock.json")
MAX_LISTED = 5  # failed documents named in a smoke warning


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


class LightRagSource:
    lock_path: Path = LOCK_PATH

    def __init__(self, name: str, config: LightRagConfig, upstream: LightRagUpstream):
        self.name = name
        self.config = config
        self.upstream = upstream
        self.trust = config.trust
        self.purpose = config.purpose
        self.used_by = {op: [f"{name}_{suffix}" for suffix in tools] for op, tools in USED_BY.items()}
        self.drift = DriftWatch(self, config.drift_check_interval)
        self._tools = LightRagTools(name, config, upstream, self.drift.notices)

    def capabilities(self) -> list[Capability]:
        return self._tools.capabilities()

    async def contract(self) -> Contract:
        return await self.upstream.contract(self.used_by, self.config.timeout)

    async def start(self) -> None:
        self.drift.start()

    async def stop(self) -> None:
        await self.drift.stop()

    async def smoke(self) -> SmokeResult:
        started = time.perf_counter()
        try:
            report = await self.drift.current()
            if report.missing:
                detail = f"upstream operations missing: {sorted(report.missing)}"
                return SmokeResult(self.name, False, detail, _ms(started))
            documents = await self._tools.documents()
            found = await self._tools.search(self.config.smoke_query, "naive")
            ignored = self.config.workspace is not None and await self._same_as_default(documents)
        except Exception as exc:
            reason = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
            return SmokeResult(self.name, False, reason, _ms(started))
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
        return SmokeResult(self.name, True, detail, _ms(started), warnings)

    async def _same_as_default(self, documents: Envelope) -> bool:
        """True if the workspace lists exactly the documents of the default workspace: LightRAG then ignores the
        header, and this instance would show another collection."""
        default = await self._tools.documents(default_workspace=True)
        own = {item.ref for item in documents.items}
        return bool(own) and own == {item.ref for item in default.items}


def build(name: str, section: dict[str, Any], app: AppConfig) -> LightRagSource:
    try:
        config = LightRagConfig(**section)
    except ValidationError as exc:
        raise ConfigError(f"source {name!r}: {exc}") from None
    token = None
    if config.token_env or config.token_file:
        try:
            token = resolve_secret(section, "token")
        except ConfigError as exc:
            raise ConfigError(f"source {name!r}: {exc}") from None
    return LightRagSource(name, config, LightRagUpstream(config.url, token, config.workspace))
