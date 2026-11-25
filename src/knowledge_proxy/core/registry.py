"""Build sources from resolved specs and hand out their tool names. `_builders()` is the only place that names
concrete sources."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

from knowledge_proxy.core.config import AppConfig, ConfigError
from knowledge_proxy.core.resolve import SourceSpec
from knowledge_proxy.core.source import Source

SourceBuilder = Callable[[str, dict[str, Any], AppConfig], Source]


def _builders() -> dict[str, SourceBuilder]:
    from knowledge_proxy.sources import hindsight, lightrag, wiki

    return {"hindsight": hindsight.build, "wiki": wiki.build, "lightrag": lightrag.build}


def build_source(spec: SourceSpec, app: AppConfig, builders: Mapping[str, SourceBuilder] | None = None) -> Source:
    """The source of `spec`, built by the builder of its kind from its flat section; not started."""
    builders = _builders() if builders is None else builders
    if spec.kind not in builders:
        raise ConfigError(f"source {spec.name!r}: no builder for kind {spec.kind!r}; known: {sorted(builders)}")
    source = builders[spec.kind](spec.name, spec.section, app)
    if not isinstance(source, Source) or source.name != spec.name:
        raise ConfigError(f"source {spec.name!r}: builder for kind {spec.kind!r} returned a mismatched source")
    return source


def accept_tools(sources: Sequence[Source], taken: dict[str, str]) -> list[str]:
    """The tool names of `sources` that are already taken (in `taken`, tool name -> source name, or twice among
    `sources`), in order. All or nothing: only if none is taken does `taken` get all tools of `sources`. FastMCP
    would silently overwrite a duplicate, so a source whose tool is taken must not be served."""
    offered: dict[str, str] = {}
    clashes: list[str] = []
    for source in sources:
        for cap in source.capabilities():
            if cap.name in taken or cap.name in offered:
                clashes.append(cap.name)
            else:
                offered[cap.name] = source.name
    if not clashes:
        taken |= offered
    return clashes


def tool_owners(sources: Iterable[Source]) -> dict[str, str]:
    """Tool name -> source name of `sources`, checked in the given order; a tool offered twice is a ConfigError."""
    owners: dict[str, str] = {}
    for source in sources:
        clashes = accept_tools([source], owners)
        if clashes:
            first = owners.get(clashes[0], source.name)
            raise ConfigError(f"tool {clashes[0]!r} is offered by both {first!r} and {source.name!r}")
    return owners


def offered_scopes(sources: list[Source]) -> set[str]:
    """V1 scopes; kept only while `kp serve` still checks them (cli.py is rebuilt on rights in plan 15, Task 9)."""
    return {cap.scope for source in sources for cap in source.capabilities()}
