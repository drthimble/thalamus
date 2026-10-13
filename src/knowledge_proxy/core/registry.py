"""Build sources from config. `_builders()` is the only place that names concrete sources."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from knowledge_proxy.core.config import AppConfig, ConfigError
from knowledge_proxy.core.source import Source

SourceBuilder = Callable[[str, dict[str, Any], AppConfig], Source]


def _builders() -> dict[str, SourceBuilder]:
    from knowledge_proxy.sources import hindsight, lightrag, wiki

    return {"hindsight": hindsight.build, "wiki": wiki.build, "lightrag": lightrag.build}


def build_sources(config: AppConfig, builders: dict[str, SourceBuilder] | None = None) -> list[Source]:
    builders = _builders() if builders is None else builders
    sources: list[Source] = []
    owner: dict[str, str] = {}  # tool name -> source name; FastMCP would silently overwrite duplicates
    for name, section in config.sources.items():
        kind = section["type"]
        if not isinstance(kind, str) or kind not in builders:
            raise ConfigError(f"source {name!r}: unknown type {kind!r}; known: {sorted(builders)}")
        source = builders[kind](name, section, config)
        if not isinstance(source, Source) or source.name != name:
            raise ConfigError(f"source {name!r}: builder for type {kind!r} returned a mismatched source")
        for cap in source.capabilities():
            if cap.name in owner:
                raise ConfigError(f"tool {cap.name!r} is offered by both {owner[cap.name]!r} and {name!r}")
            owner[cap.name] = name
        sources.append(source)
    return sources


def offered_scopes(sources: list[Source]) -> set[str]:
    return {cap.scope for source in sources for cap in source.capabilities()}
