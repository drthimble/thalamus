"""The page "Sources" (GET /sources): the sources of the live state and their connections, with links to the forms
of sources_edit (plan 16, task 9), which return here with `?saved=1`.

As Spine's queries/: the page's data comes from functions without a request (source_rows, connection_rows,
file_settings); the route only renders. No token value ever reaches the page: a token is "set", "env:<NAME>" or
absent. A URL is shown without its userinfo: `[semantic]` is not checked when the file loads."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from thalamus.core.config import ENV_NAME, AppConfig, source_kind
from thalamus.core.connections import CONNECTION_KINDS, SOURCE_KEY
from thalamus.core.envelope import Trust
from thalamus.core.source import SourceStatus, source_status
from thalamus.core.stand import Live, Stand, rights_warnings
from thalamus.interfaces.web.fields import flatten
from thalamus.interfaces.web.render import render
from thalamus.interfaces.web.state import web_state

FILE_SECTIONS = ("server", "semantic", "search_all")  # shown, never edited here: they are changed by hand
# The userinfo of a URL: whatever stands between "scheme://" (git and curl also read "scheme:///") and the last "@"
# before the path.
_USERINFO = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*://+)[^/?#]*@")


@dataclass(frozen=True)
class SourceRow:
    name: str
    kind: str  # "wiki", "hindsight", "lightrag"; "" for a disabled override whose included source is gone
    origin: Path | None  # the included file it derives from; None = the own file
    trust: Trust | None  # None: an inactive row that sets none
    status: SourceStatus | None  # None for an inactive row
    purpose: str
    tools: tuple[str, ...]
    active: bool  # in the live state
    reason: Literal["disabled", "inactive"] | None  # why not: `enabled = false`, else a warning above says why
    overridden: bool  # an included source the own file overrides


@dataclass(frozen=True)
class ConnectionRow:
    kind: str  # "wikis", "hindsight", "lightrag"
    name: str
    origin: Path | None  # the included file; None = the own file
    settings: dict[str, str]  # without token values: a `<x>token` key is "set" or "env:<NAME>", or absent


def _trust(value: Any) -> Trust | None:
    return Trust(value) if value in {trust.value for trust in Trust} else None


def _included_source(stand: Stand, name: str) -> tuple[str, Path | None]:
    """(kind, origin) of the source `name` an included file yields; ("", None) if none does."""
    for path, inc in stand.included.items():
        if name in inc.connections.get("wikis", {}):
            return "wiki", path
        if any(bank.sink == name for bank in inc.banks):
            return "hindsight", path
    return "", None


async def source_rows(live: Live) -> list[SourceRow]:
    """The sources of the live state in its order (active); then the own sections without a source in it (disabled
    with `enabled = false`, else inactive: the connection is missing or the build failed, its warning stands above);
    then the overrides with `enabled = false`."""
    stand = live.current
    sections = stand.config.sources
    statuses = await asyncio.gather(*(source_status(source) for source in stand.sources.values()))
    rows = [
        SourceRow(
            name=name,
            kind=stand.specs[name].kind,
            origin=stand.specs[name].origin,
            trust=source.trust,
            status=status,
            purpose=source.purpose,
            tools=tuple(cap.name for cap in source.capabilities()),
            active=True,
            reason=None,
            overridden=stand.specs[name].origin is not None and name in sections,
        )
        for (name, source), status in zip(stand.sources.items(), statuses, strict=True)
    ]
    absent = {name: raw for name, raw in sections.items() if name not in stand.sources}
    for name, raw in absent.items():
        kind = source_kind(raw)
        if kind is not None:
            reason: Literal["disabled", "inactive"] = "disabled" if raw.get("enabled") is False else "inactive"
            trust = _trust(raw.get("trust"))
            rows.append(SourceRow(name, SOURCE_KEY[kind], None, trust, None, raw["purpose"], (), False, reason, False))
    for name, raw in absent.items():
        if source_kind(raw) is None and raw.get("enabled") is False:
            kind, origin = _included_source(stand, name)
            trust, purpose = _trust(raw.get("trust")), raw.get("purpose", "")
            rows.append(SourceRow(name, kind, origin, trust, None, purpose, (), False, "disabled", True))
    return rows


def _token(value: Any, key: str) -> str:
    """What the page shows of the token setting `key` (`…_env` or `…_file`): never its value, which may be the
    secret itself (a token pasted into `token_env`)."""
    if key.endswith("_env") and isinstance(value, str) and ENV_NAME.fullmatch(value):
        return f"env:{value}"
    return "set"


def _shown(value: Any) -> str:
    """A setting as TOML spells it: true/false, numbers without a needless .0, lists joined."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return f"{value:g}"
    if isinstance(value, list):
        return ", ".join(map(_shown, value))
    return str(value)


def _no_userinfo(url: str) -> str:
    """`url` without credentials: https://user:pw@host/x -> https://host/x."""
    return _USERINFO.sub(r"\1", url)


def _settings(section: Mapping[str, Any]) -> dict[str, str]:
    """A section, flat, as the page shows it: a `<x>token_env`/`<x>token_file` pair becomes one `<x>token`, a URL
    (a key `url` or `<x>_url`) loses its userinfo."""
    shown: dict[str, str] = {}
    for key, value in flatten(section).items():
        if key.rsplit(".", 1)[-1] == "url" or key.endswith("_url"):
            shown[key] = _no_userinfo(_shown(value))
        elif not key.endswith(("token_env", "token_file")):
            shown[key] = _shown(value)
        elif value:
            shown[key.rsplit("_", 1)[0]] = _token(value, key)
    return shown


def connection_rows(stand: Stand) -> list[ConnectionRow]:
    """The own connections (`config.connections`, by kind, in file order), then those of each included file."""
    rows = [
        ConnectionRow(kind, name, None, _settings(table))
        for kind in CONNECTION_KINDS
        for name, table in stand.config.connections.get(kind, {}).items()
    ]
    for path, inc in stand.included.items():
        for kind, blocks in inc.connections.items():
            rows.extend(ConnectionRow(kind, name, path, _settings(block)) for name, block in blocks.items())
    return rows


def file_settings(config: AppConfig) -> list[tuple[str, dict[str, str] | None]]:
    """`[server]` (its effective values), `[semantic]` and `[search_all]` (as written; None if absent)."""
    raw = {"server": config.server.model_dump(), "semantic": config.semantic, "search_all": config.search_all}
    return [(name, None if raw[name] is None else _settings(raw[name])) for name in FILE_SECTIONS]


async def page(request: Request) -> Response:
    live = web_state(request).live
    stand = live.current  # the state source_rows reads too: it takes live.current before its first await
    return render(
        request,
        "sources.html",
        nav="sources",
        sources=await source_rows(live),
        connections=connection_rows(stand),
        settings=file_settings(stand.config),
        warnings=[*stand.warnings, *rights_warnings(live.access, stand.info)],  # rights change without a reload
        notices=live.notices[::-1],
        last_error=live.last_error,
        saved=request.query_params.get("saved") == "1",  # back from a form's save: did the reload take it?
    )


routes = [Route("/sources", page)]
