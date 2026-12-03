"""Turn the own config and the included files into the sources to build (spec §5.2–§5.4): each source as one flat
section, the input of its builder, with the connection's settings already merged in. Own connections and sources
beat included ones of the same name; each included wiki and Hindsight bank becomes a source of its own, labelled by
a purpose template, unless the own file overrides or disables it.

Only errors of the own file stop Thalamus (ConfigError). Whatever comes from an included file, or names something
an included file has stopped providing, is a warning: Spine may change its file at any time, and Thalamus keeps
running with the rest. Warnings name blocks, keys and names, never a value: a value may be a token or a URL."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import ValidationError

from thalamus.core.config import (
    ENV_NAME,
    AppConfig,
    StrictModel,
    coded_error,
    parse_section,
    source_kind,
    valid_name,
)
from thalamus.core.connections import CONNECTION_KINDS, SOURCE_KEY, clone_url, forge_urls, hindsight_mcp_url
from thalamus.core.envelope import Trust
from thalamus.core.include import Included, IncludeError, read_included
from thalamus.core.messages import message
from thalamus.core.routing import NEWER_WINS

WIKI_PURPOSE = (
    "Wiki {name}, maintained by Spine: LLM summaries of the user's AI chats, organized by topic, "
    "plus the chat files. {description} Conversational: a summary can be wrong or dated, and `updated` is the date "
    "of the newest source chat, not of a review. On conflict, curated sources win. " + NEWER_WINS
)
HINDSIGHT_PURPOSE = (
    "Hindsight memory bank {bank}, filled by Spine from the user's AI chats: past decisions, "
    "discussions, experience. Experience, not current truth: cross-check hard facts in a curated source. "
    "Start with {name}_explore; use {name}_recall for specifics and {name}_reflect for analysis. " + NEWER_WINS
)
# A wiki from Spine's file mixes human, topic and chat pages: curated is the upper bound, its pages downgrade themselves
# by author (sources/wiki/authors.py). A bank holds only what Spine took from chats.
_DERIVED_WIKI_TRUST = "curated"
_DERIVED_BANK_TRUST = "conversational"
_TOKEN = ("token_env", "token_file")
# Keys of a section that the connection provides; a source setting one itself would be silently overridden.
_FROM_CONNECTION = {"wikis": {"repo_url", "branch", "page_url", "forge"}, "hindsight": {"url"}, "lightrag": {"url"}}

Connections = dict[str, dict[str, StrictModel]]  # kind -> name -> validated connection


@dataclass(frozen=True)
class SourceSpec:
    name: str
    kind: Literal["wiki", "hindsight", "lightrag"]
    section: dict[str, Any]  # the effective flat settings, input of the builder; `enabled` is gone
    origin: Path | None  # the included file the source derives from; None = the own file
    # Over kind and section: a source whose fingerprint is unchanged needs no rebuild. A token file's content is
    # not in it: core/stand.py compares the file's stamp.
    fingerprint: str


@dataclass(frozen=True)
class Resolved:
    specs: tuple[SourceSpec, ...]  # own sources in file order, then derived ones (per file: wikis, then banks)
    warnings: tuple[str, ...]  # the included files' own warnings first


def _absolute(value: Any, base: Path, where: str) -> str:
    """An own-file token_file, absolute against the own file's directory. Never names the value."""
    if not isinstance(value, str) or not value:
        raise coded_error(message("config.not_a_string", where=where, key="token_file"))
    try:
        path = Path(value).expanduser()
    except RuntimeError:  # `~user` unknown, or no home directory
        raise coded_error(message("config.cannot_expand", where=f"{where} token_file:")) from None
    return str((base / path).absolute())


def _own_connections(config: AppConfig) -> Connections:
    base = config.path.parent
    own: Connections = {}
    for kind, model in CONNECTION_KINDS.items():
        own[kind] = {}
        for name, table in config.connections.get(kind, {}).items():
            where = f"[{kind}.{name}]"
            connection = parse_section(model, table, where)
            if connection.token_file:
                connection = connection.model_copy(
                    update={"token_file": _absolute(connection.token_file, base, where)}
                )
            own[kind][name] = connection
    return own


def _merge(own: Connections, included: Sequence[Included], warn: list[str]) -> Connections:
    """Own connections, then those of the included files the own file does not name; the first file wins."""
    merged = {kind: dict(connections) for kind, connections in own.items()}
    first: dict[tuple[str, str], Path] = {}
    for inc in included:
        for kind, blocks in inc.connections.items():
            for name, block in blocks.items():
                where = f"{inc.path}: [{kind}.{name}]"
                if name in own.get(kind, {}):
                    warn.append(f"{where} passed over: the own file defines a connection of that name")
                elif (kind, name) in first:
                    warn.append(f"{where} passed over: {first[kind, name]} defines it first")
                else:
                    try:
                        merged[kind][name] = CONNECTION_KINDS[kind].model_validate(block)
                    except ValidationError:  # read_included checked it already; only a hand-made Included fails
                        warn.append(f"{where} skipped: invalid settings")
                        continue
                    first[kind, name] = inc.path
    return merged


def _wiki_purpose(name: str, description: str | None) -> str:
    template = WIKI_PURPOSE if description else WIKI_PURPOSE.replace("{description} ", "")
    return template.format(name=name, description=description)


def _derived(included: Sequence[Included], connections: Connections, warn: list[str]) -> list[tuple[str, dict, Path]]:
    """(name, raw section, origin) of each source the included files yield, file by file: a file's wikis, then its
    banks. A name goes to the first file that yields it (§5.3), whatever the kind."""
    derived: dict[str, tuple[str, dict, Path]] = {}
    pairs: set[tuple[str, str]] = set()
    for inc in included:
        for name in inc.connections.get("wikis", {}):
            connection = connections["wikis"].get(name)
            if connection is None:  # invalid: _merge warned
                continue
            if name in derived:
                if "hindsight" in derived[name][1]:  # a wiki of the same name is a connection clash: _merge warned
                    warn.append(f"{inc.path}: [wikis.{name}] passed over: another included source is named {name!r}")
                continue
            purpose = _wiki_purpose(name, connection.description)
            derived[name] = (name, {"wiki": name, "trust": _DERIVED_WIKI_TRUST, "purpose": purpose}, inc.path)
        for bank in inc.banks:
            if (bank.hindsight, bank.bank) in pairs:
                continue  # one source per bank (Bank.name: the bank's, else the first sink's naming it)
            pairs.add((bank.hindsight, bank.bank))
            where = f"{inc.path}: [sinks.{bank.sink}]"
            if bank.name in derived:
                warn.append(f"{where} passed over: another included source is named {bank.name!r}")
            elif bank.hindsight not in connections["hindsight"]:
                warn.append(f"{where} passed over: no connection [hindsight.{bank.hindsight}]")
            else:
                purpose = HINDSIGHT_PURPOSE.format(bank=bank.bank, name=bank.name)
                raw = {"hindsight": bank.hindsight, "bank": bank.bank, "trust": _DERIVED_BANK_TRUST, "purpose": purpose}
                derived[bank.name] = (bank.name, raw, inc.path)
    return list(derived.values())


def _enabled(name: str, raw: Mapping[str, Any]) -> bool:
    enabled = raw.get("enabled", True)
    if not isinstance(enabled, bool):
        raise coded_error(message("config.not_a_boolean", where=f"source {name!r}", key="enabled"))
    return enabled


def _check_override(name: str, raw: Mapping[str, Any]) -> None:
    """The values of an override (the keys load_config checked). Its builder would refuse them too, but only as a
    warning about the included file: the error is the own file's."""
    where = f"source {name!r}"
    if "trust" in raw and raw["trust"] not in {trust.value for trust in Trust}:
        valid = ", ".join(str(trust.value) for trust in Trust)
        raise coded_error(message("config.not_one_of", where=where, key="trust", valid=valid))
    if "purpose" in raw and not (isinstance(raw["purpose"], str) and raw["purpose"].strip()):
        raise coded_error(message("config.not_a_string", where=where, key="purpose"))
    if "token_env" in raw and not (isinstance(raw["token_env"], str) and ENV_NAME.fullmatch(raw["token_env"])):
        raise coded_error(message("config.secret_env_name", where=f"{where}: ", key="token"))  # may be the secret
    if all(token in raw for token in _TOKEN):
        raise coded_error(message("config.secret_at_most_one", where=f"{where}: ", key="token"))


def _own_source(name: str, raw: Mapping[str, Any], base: Path) -> dict[str, Any]:
    """An own source or override, checked whether or not it applies today: its token_file absolute."""
    _enabled(name, raw)
    if source_kind(raw) is None:
        _check_override(name, raw)
    if "token_file" not in raw:
        return dict(raw)
    return {**raw, "token_file": _absolute(raw["token_file"], base, f"source {name!r}")}


def _spec(
    name: str, raw: Mapping[str, Any], origin: Path | None, connections: Connections, warn: list[str]
) -> SourceSpec | None:
    """The spec of a source whose raw section names a connection; None, with a warning, if that connection is
    missing. Token keys in `raw` always come from the own file (an own source or an override), already absolute."""
    where = f"source {name!r}"
    kind = source_kind(raw)
    assert kind is not None
    key = SOURCE_KEY[kind]
    connection_name = raw[key]
    if not isinstance(connection_name, str) or not valid_name(connection_name):
        raise coded_error(message("config.bad_connection_ref", where=where, key=key, kind=kind))
    clash = set(raw) & _FROM_CONNECTION[kind]
    if clash:
        keys = ", ".join(sorted(clash))
        raise coded_error(
            message("config.from_connection", where=where, keys=keys, kind=kind, connection=connection_name)
        )
    connection = connections[kind].get(connection_name)
    if connection is None:
        warn.append(f"{where} skipped: no connection [{kind}.{connection_name}]")
        return None
    dropped = {key, "enabled", *_TOKEN} | ({"bank"} if kind == "hindsight" else set())
    section = {k: v for k, v in raw.items() if k not in dropped}
    if kind == "wikis":
        api_url, page_url = forge_urls(connection.forge, connection.web_url, connection.branch)
        section |= {
            "repo_url": clone_url(connection.web_url),
            "branch": connection.branch,
            "page_url": page_url,
            "forge": {"type": connection.forge, "api_url": api_url},
        }
    elif kind == "hindsight":
        bank = raw["bank"]
        if not isinstance(bank, str) or not bank:
            raise coded_error(message("config.not_a_string", where=where, key="bank"))
        section["url"] = hindsight_mcp_url(connection.url, bank)
    else:
        section["url"] = connection.url
    if any(token in raw for token in _TOKEN):  # the source's pair replaces the connection's as a whole
        section |= {token: raw[token] for token in _TOKEN if token in raw}
    else:
        section |= {token: getattr(connection, token) for token in _TOKEN if getattr(connection, token)}
    canonical = json.dumps({"kind": SOURCE_KEY[kind], "section": section}, sort_keys=True, default=str)
    fingerprint = hashlib.sha256(canonical.encode()).hexdigest()
    return SourceSpec(name, SOURCE_KEY[kind], section, origin, fingerprint)  # type: ignore[arg-type]


def resolve(config: AppConfig, included: Sequence[Included]) -> Resolved:
    """The sources of `config` and the `included` files (in include order). Reads no file and no environment:
    tokens are read by the builders. A ConfigError is always an error of the own file."""
    warn = [warning for inc in included for warning in inc.warnings]
    connections = _merge(_own_connections(config), included, warn)
    sources = {name: _own_source(name, raw, config.path.parent) for name, raw in config.sources.items()}
    overrides = {name: raw for name, raw in sources.items() if source_kind(raw) is None}
    specs = []
    for name, raw in sources.items():
        if name not in overrides and _enabled(name, raw):
            specs.append(_spec(name, raw, None, connections, warn))
    for name, raw, origin in _derived(included, connections, warn):
        if name in sources and name not in overrides:
            warn.append(f"{origin}: source {name!r} passed over: the own file defines a source of that name")
            continue
        raw = {**raw, **overrides.pop(name, {})}
        if _enabled(name, raw):
            specs.append(_spec(name, raw, origin, connections, warn))
    for name in overrides:
        warn.append(f"source {name!r}: override without a source: no included source has that name")
    found = tuple(spec for spec in specs if spec is not None)
    return Resolved(found, tuple(warn))


def read_includes(config: AppConfig, previous: Mapping[Path, Included]) -> tuple[list[Included], list[str]]:
    """Read each file of `config.include`. A file that cannot be read keeps its `previous` read, if there is one
    (Spine may be halfway through writing it); either way the reason is a warning, never an error. The files' own
    warnings stay in each Included: `resolve` passes them on."""
    found: list[Included] = []
    warnings: list[str] = []
    for path in config.include:
        try:
            found.append(read_included(path))
        except IncludeError as exc:
            if path in previous:
                found.append(previous[path])
                warnings.append(f"{exc}; keeping its last good read")
            else:
                warnings.append(str(exc))
    return found, warnings
