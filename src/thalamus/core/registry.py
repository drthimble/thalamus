"""Build sources from resolved specs and hand out their tool names. `_builders()` and `source_models()` are the only
places that name concrete sources."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

from thalamus.core.config import AppConfig, ConfigError, StrictModel
from thalamus.core.privacy import exc_info
from thalamus.core.resolve import SourceSpec
from thalamus.core.search_all import NAME as SEARCH_ALL
from thalamus.core.search_all import TOOL as SEARCH_ALL_TOOL
from thalamus.core.source import Source

log = logging.getLogger(__name__)

SourceBuilder = Callable[[str, dict[str, Any], AppConfig], Source]


def _builders() -> dict[str, SourceBuilder]:
    from thalamus.sources import hindsight, lightrag, wiki

    return {"hindsight": hindsight.build, "wiki": wiki.build, "lightrag": lightrag.build}


def source_models() -> dict[str, type[StrictModel]]:
    """The section model of each source kind: the app's forms check against them."""
    from thalamus.sources.hindsight.config import HindsightConfig
    from thalamus.sources.lightrag.config import LightRagConfig
    from thalamus.sources.wiki.config import WikiConfig

    return {"wiki": WikiConfig, "hindsight": HindsightConfig, "lightrag": LightRagConfig}


def build_source(spec: SourceSpec, app: AppConfig, builders: Mapping[str, SourceBuilder] | None = None) -> Source:
    """The source of `spec`, built by the builder of its kind from its flat section; not started."""
    builders = _builders() if builders is None else builders
    if spec.kind not in builders:
        raise ConfigError(f"source {spec.name!r}: no builder for kind {spec.kind!r}; known: {sorted(builders)}")
    source = builders[spec.kind](spec.name, spec.section, app)
    if not isinstance(source, Source) or source.name != spec.name:
        raise ConfigError(f"source {spec.name!r}: builder for kind {spec.kind!r} returned a mismatched source")
    return source


def build_sources(
    specs: Sequence[SourceSpec],
    app: AppConfig,
    builders: Mapping[str, SourceBuilder] | None = None,
    *,
    reuse: Callable[[SourceSpec], Source | None] | None = None,
) -> tuple[dict[str, Source], list[str]]:
    """The sources that serve `specs` (name -> source, own ones first, then derived ones in spec order) and the
    warnings about the others; `thalamus serve` and `thalamus smoke` pick the same ones. Each is built, not started,
    unless `reuse` hands back an earlier instance for its spec. An own source that cannot be built, or whose tool is
    taken, is a ConfigError (an own builder's other errors pass through); a derived one is skipped with a warning,
    also when `[search_all]` is set and it is named like that tool's prefix (an own one: build_search_all refuses
    it)."""
    sources: dict[str, Source] = {}
    warnings: list[str] = []
    taken: dict[str, str] = {}  # tool name -> source name
    for spec in sorted(specs, key=lambda s: s.origin is not None):  # own sources first
        name, own = spec.name, spec.origin is None
        if name == SEARCH_ALL and app.search_all is not None and not own:
            warnings.append(f"{spec.origin}: source {name!r} skipped: {SEARCH_ALL_TOOL} takes that name")
            continue
        source = reuse(spec) if reuse is not None else None
        if source is None:
            try:
                source = build_source(spec, app, builders)
            except ConfigError as exc:
                if own:
                    raise
                warnings.append(f"{spec.origin}: {exc}; the source is skipped")
                continue
            except Exception as exc:  # its message may hold a value: name only the type, log the rest
                if own:
                    raise
                log.warning("building source %s failed: %s", name, type(exc).__name__, exc_info=exc_info(exc))
                warnings.append(f"{spec.origin}: source {name!r} skipped: {type(exc).__name__}")
                continue
        clashes = accept_tools([source], taken)
        if clashes:
            owner = taken.get(clashes[0], name)
            if own:
                raise ConfigError(f"tool {clashes[0]!r} is offered by both {owner!r} and {name!r}")
            warnings.append(f"{spec.origin}: source {name!r} skipped: tool {clashes[0]!r} is offered by {owner!r}")
            continue
        sources[name] = source
    return sources, warnings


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

