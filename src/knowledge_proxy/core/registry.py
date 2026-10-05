"""Build sources from config. `_builders()` is the only place that names concrete sources."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from knowledge_proxy.core.config import AppConfig, ConfigError
from knowledge_proxy.core.source import Source

SourceBuilder = Callable[[str, dict[str, Any], AppConfig], Source]


def _builders() -> dict[str, SourceBuilder]:
    return {}


def build_sources(config: AppConfig, builders: dict[str, SourceBuilder] | None = None) -> list[Source]:
    builders = _builders() if builders is None else builders
    sources = []
    for name, section in config.sources.items():
        kind = section["type"]
        if kind not in builders:
            raise ConfigError(f"source {name!r}: unknown type {kind!r}; known: {sorted(builders)}")
        sources.append(builders[kind](name, section, config))
    return sources


def offered_scopes(sources: list[Source]) -> set[str]:
    return {cap.scope for source in sources for cap in source.capabilities()}
