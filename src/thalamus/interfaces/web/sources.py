"""The page "Sources" (GET /sources): the sources of the live state and their connections, with links to the forms
of sources_edit (plan 16, task 9), which return here with `?saved=1`.

As Spine's queries/: the page's data comes from functions without a request (source_rows, connection_rows,
file_settings); the route only renders. No token value ever reaches the page: only where a token comes from, in one
set of words for sources and connections: "set" (a token of its own), "env:<NAME>" (an environment variable),
"connection" (a source's connection's), "none". A URL is shown without its userinfo: `[semantic]` is not
checked when the file loads."""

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

from thalamus.core import lan
from thalamus.core.config import ENV_NAME, AppConfig, source_kind
from thalamus.core.connections import CONNECTION_KINDS, SOURCE_KEY, WikiConnection
from thalamus.core.envelope import Trust
from thalamus.core.resolve import SourceSpec
from thalamus.core.source import SourceStatus, source_status
from thalamus.core.stand import Live, Stand, rights_warnings
from thalamus.interfaces.web.fields import flatten
from thalamus.interfaces.web.render import render
from thalamus.interfaces.web.state import web_state

# The file's own sections: [semantic] and [search_all] have forms (settings_edit), [server] is changed by hand.
FILE_SECTIONS = ("server", "semantic", "search_all")
FORGE_NAMES = {"forgejo": "Forgejo", "gitlab": "GitLab"}  # a forge as the pages name it
_TOKEN_KEYS = ("token_env", "token_file")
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
    # Where its token comes from: "set" (its own section sets one), "env:<NAME>" (its own section names the
    # variable), "connection" (it uses its connection's), "none"; "" for an inactive row.
    token: str = ""


@dataclass(frozen=True)
class ConnectionRow:
    kind: str  # "wikis", "hindsight", "lightrag"
    name: str
    origin: Path | None  # the included file; None = the own file
    address: str  # web_url or url, without userinfo
    clone: str  # a wiki's repo_url without userinfo; "" for another kind
    description: str  # a wiki's description; "" without one
    forge: str  # a wiki's forge by its name (FORGE_NAMES); "" for another kind
    branch: str  # a wiki's branch, the default if the file sets none; "" for another kind
    token: str  # "set", "env:<NAME>" or "none": never its value


@dataclass(frozen=True)
class FileSection:
    name: str  # "server", "semantic", "search_all"
    present: bool  # the table is in the file ([server] always: its defaults count)
    values: dict[str, str]  # as _settings shows them


def _trust(value: Any) -> Trust | None:
    return Trust(value) if value in {trust.value for trust in Trust} else None


def env_name(value: Any) -> str | None:
    """The environment variable a `token_env` names; None if it names none: then it may be the token itself, which
    counts as set and is never shown."""
    return value if isinstance(value, str) and ENV_NAME.fullmatch(value) else None


def source_token(own: Mapping[str, Any] | None, spec: SourceSpec) -> str:
    """Where an active source's token comes from: its own section (an override's too) or its connection."""
    own = own or {}
    if name := env_name(own.get("token_env")):
        return f"env:{name}"
    if own.get("token_env") or own.get("token_file"):
        return "set"
    return "connection" if any(spec.section.get(key) for key in _TOKEN_KEYS) else "none"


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
            token=source_token(sections.get(name), stand.specs[name]),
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
    if key.endswith("_env") and (name := env_name(value)):
        return f"env:{name}"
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


def _connection(kind: str, name: str, origin: Path | None, table: Mapping[str, Any]) -> ConnectionRow:
    """A connection's row: its address (a wiki's clone address goes into its title, its description beside it), a
    wiki's forge and branch, where its token comes from."""
    shown = _settings(table)
    wiki = kind == "wikis"
    forge = shown.get("forge", "")
    return ConnectionRow(
        kind,
        name,
        origin,
        address=shown.get("web_url") or shown.get("url", ""),
        clone=shown.get("repo_url", ""),
        description=shown.get("description", ""),
        forge=FORGE_NAMES.get(forge, forge),
        branch=shown.get("branch", WikiConnection.model_fields["branch"].default) if wiki else "",
        token=shown.get("token", "none"),
    )


def connection_rows(stand: Stand) -> list[ConnectionRow]:
    """The own connections (`config.connections`, by kind, in file order), then those of each included file."""
    rows = [
        _connection(kind, name, None, table)
        for kind in CONNECTION_KINDS
        for name, table in stand.config.connections.get(kind, {}).items()
    ]
    for path, inc in stand.included.items():
        for kind, blocks in inc.connections.items():
            rows.extend(_connection(kind, name, path, block) for name, block in blocks.items())
    return rows


def file_settings(config: AppConfig) -> dict[str, FileSection]:
    """`[server]` (its effective values), `[semantic]` and `[search_all]` (as written; not present if absent)."""
    raw = {"server": config.server.model_dump(), "semantic": config.semantic, "search_all": config.search_all}
    return {name: FileSection(name, raw[name] is not None, _settings(raw[name] or {})) for name in FILE_SECTIONS}


async def page(request: Request) -> Response:
    state = web_state(request)
    live = state.live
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
        check=state.check,
        interpreter=lan.interpreter(),  # the Local Network hint names it
    )


routes = [Route("/sources", page)]
