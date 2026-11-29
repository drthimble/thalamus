"""Load and validate the TOML config. Secrets never live in the file, only references to them."""

from __future__ import annotations

import math
import os
import re
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError, field_validator, model_validator

from thalamus.core.envelope import Trust


class ConfigError(ValueError):
    """Invalid or incomplete configuration; the server refuses to start."""


_DURATION = re.compile(r"(\d+(?:\.\d+)?)(ms|s|m|h)")
_UNITS = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}
NAME = re.compile(r"[a-z][a-z0-9_]{0,39}")
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
NAME_RULE = "start with a lowercase letter, then lowercase letters, digits or '_', at most 40 characters"
_SECTIONS = {"server", "wikis", "hindsight", "lightrag", "sources", "clients", "semantic", "search_all"}
_TOP_LEVEL = _SECTIONS | {"include", "unlock"}
# The hidden options a top-level `unlock` list may name; the app offers an option of one only once it is named. The key
# is left out of config.example.toml and the docs, so only who knows of it sets it: hidden is all it is, not a lock.
# "unsupported" offers what works but is kept up by nobody, "experimental" what is not done yet. Spine has the same in
# its spine.toml ([app] unlock). No option is hidden yet.
UNLOCKS = ("unsupported", "experimental")
# What a source section without a connection key may set: it overrides an included source (spec §5.3).
OVERRIDE_KEYS = {"trust", "purpose", "enabled", "token_env", "token_file"}
ALL = "@all"  # every source, also those to come
GROUPS = frozenset({ALL})  # `read` entries naming several sources at once


def parse_duration(value: Any) -> float:
    """'250ms', '30s', '5m', '1h' -> seconds; plain numbers are seconds. Finite and >= 0."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        seconds = float(value)
    else:
        match = _DURATION.fullmatch(str(value).strip())
        if not match:
            raise ValueError(f"invalid duration {value!r} (expected e.g. '30s', '5m', '1h')")
        seconds = float(match.group(1)) * _UNITS[match.group(2)]
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError(f"invalid duration {value!r} (must be finite and >= 0)")
    return seconds


def valid_name(name: str) -> bool:
    """Rule for client, source and connection names (TOML keys, tool prefixes)."""
    return bool(NAME.fullmatch(name))


def check_rights(read: Sequence[str], write: Sequence[str]) -> None:
    """Rule for the entries of a bundle of rights (a client, a user, a group). An entry that breaks it may be a pasted
    token: the messages never name it."""
    if not all(entry in GROUPS or valid_name(entry) for entry in read):
        raise ValueError(f"each entry must be a source name or one of {sorted(GROUPS)}; source names {NAME_RULE}")
    if not all(valid_name(entry) for entry in write):
        raise ValueError(f"each entry must be a source name (no groups); source names {NAME_RULE}")


def no_credentials(value: str) -> str:
    """Field validator for upstream URLs: no userinfo, and a host (file:// needs none). Tokens belong in
    `*_env`/`*_file`; a URL ends up in logs and error texts (wikis: also in git argv, .git/config and, for web_url,
    client output)."""
    parts = urlsplit(value)
    if parts.username or parts.password:
        raise ValueError("put credentials in the token setting (*_env or *_file), not in the URL")
    # `https:///tok@host/x` has no netloc for urlsplit, but git and curl read `tok@host` as userinfo.
    if parts.scheme != "file" and not parts.hostname:
        raise ValueError("the URL needs a host")
    return value


Duration = Annotated[float, BeforeValidator(parse_duration)]
PositiveDuration = Annotated[Duration, Field(gt=0)]  # timeouts and intervals: 0 would disable or spin them


class StrictModel(BaseModel):
    """Base for config sections: unknown keys are errors; input values are never echoed in errors."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class ServerConfig(StrictModel):
    name: str = "thalamus"
    host: str = "127.0.0.1"  # the container config sets 0.0.0.0 explicitly
    port: int = Field(8000, ge=1, le=65535)
    # The address clients reach this computer by (myhost.local, 192.0.2.10): the app's snippets use it instead
    # of 127.0.0.1. Unset: 127.0.0.1. A host name or IP address, no scheme, no port.
    public_host: str | None = Field(None, pattern=r"^(?:[A-Za-z0-9](?:[A-Za-z0-9.-]{0,252})|\[[0-9A-Fa-f:.]+\])$")
    job_ttl: PositiveDuration = 3600.0  # a finished job result stays fetchable this long
    max_running_jobs: int = Field(3, ge=1)  # per client
    max_jobs: int = Field(20, ge=1)  # per client; above it the oldest finished job is dropped
    log_queries: bool = False
    """Who asked what: user, token name and arguments in the call log, and foreign texts (upstream errors, git
    output, tracebacks) in the app log; takes effect at once."""

    @model_validator(mode="after")
    def _jobs_fit(self) -> ServerConfig:
        if self.max_jobs < self.max_running_jobs:
            raise ValueError(f"max_jobs ({self.max_jobs}) must be >= max_running_jobs ({self.max_running_jobs})")
        return self


class ClientConfig(StrictModel):
    """A client's token hash and rights: the sources it may read and write, and the lowest trust it is shown."""

    token_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")  # the hash printed by `thalamus token new`
    read: list[str] = Field(default_factory=list)  # source names, or @all
    write: list[str] = Field(default_factory=list)  # source names only: writing is granted one source at a time
    max_trust: Trust | None = None  # sources below this trust stay hidden; None = no limit
    wait: PositiveDuration | None = None  # slower calls return a job ticket; None = wait until the end

    @field_validator("read")
    @classmethod
    def _read_entries(cls, value: list[str]) -> list[str]:
        check_rights(value, ())
        return value

    @field_validator("write")
    @classmethod
    def _write_entries(cls, value: list[str]) -> list[str]:
        check_rights((), value)
        return value


@dataclass(frozen=True)
class AppConfig:
    path: Path  # Thalamus's own config file, absolute; relative paths in it count from its directory
    server: ServerConfig
    include: tuple[Path, ...]  # included files (Spine's spine.toml), absolute
    connections: dict[str, dict[str, dict[str, Any]]]  # kind ("wikis", "hindsight", "lightrag") -> name -> raw table
    sources: dict[str, dict[str, Any]]  # raw sections; a source with a connection key, or an override
    clients: dict[str, ClientConfig]
    data_dir: Path
    skipped_clients: tuple[str, ...] = ()  # names of the file's [clients.*] that clients=False passed over
    semantic: dict[str, Any] | None = None  # raw [semantic] section; core.semantic validates it
    search_all: dict[str, Any] | None = None  # raw [search_all] section; core.search_all validates it
    unlock: frozenset[str] = frozenset()  # the hidden options the app offers too (UNLOCKS)


def _table(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConfigError(f"{where} must be a table")
    return value


def parse_section[M: StrictModel](model: type[M], section: Any, where: str) -> M:
    """A config section as its model; errors start with `where` ("[server]", "source 'stories'")."""
    try:
        return model.model_validate(_table(section, where))
    except ValidationError as exc:
        raise ConfigError(f"{where}: {exc}") from None


def source_kind(section: Mapping[str, Any]) -> str | None:
    """The connection kind ("wikis", "hindsight", "lightrag") a loaded source section names; None for an override."""
    from thalamus.core.connections import SOURCE_KEY  # connections builds on this module: import late

    return next((kind for kind, key in SOURCE_KEY.items() if key in section), None)


def _include(value: Any, base: Path) -> tuple[Path, ...]:
    if not isinstance(value, list) or not all(isinstance(entry, str) and entry for entry in value):
        raise ConfigError("include must be a list of paths (strings)")
    try:
        return tuple((base / Path(entry).expanduser()).resolve() for entry in value)
    except RuntimeError:  # `~user` unknown, or no home directory; the value is not named
        raise ConfigError("include: cannot expand ~") from None


def _unlock(value: Any) -> frozenset[str]:
    if not isinstance(value, list) or not all(isinstance(entry, str) and entry in UNLOCKS for entry in value):
        raise ConfigError(f"unlock must be a list of {', '.join(repr(u) for u in UNLOCKS)}")
    return frozenset(value)


def _connections(raw: Mapping[str, Any]) -> dict[str, dict[str, dict[str, Any]]]:
    """Name rule and table shape only; the connection models check the contents once includes are merged."""
    from thalamus.core.connections import CONNECTION_KINDS  # connections builds on this module: import late

    connections = {}
    for kind in CONNECTION_KINDS:
        tables = _table(raw.get(kind, {}), f"[{kind}]")
        for name, table in tables.items():
            if not valid_name(name):
                raise ConfigError(f"invalid connection name {name!r} in [{kind}]: {NAME_RULE}")
            _table(table, f"[{kind}.{name}]")
        connections[kind] = tables
    return connections


def _check_source(name: str, section: Any) -> None:
    """A source names exactly one connection (its purpose, if unset, is its model's default), or names none and only
    overrides labels or token of an included source. The source's own model checks the rest when it is built."""
    from thalamus.core.connections import SOURCE_KEY  # connections builds on this module: import late

    where = f"source {name!r}"
    section = _table(section, where)
    keys = [key for key in SOURCE_KEY.values() if key in section]
    if len(keys) > 1:
        raise ConfigError(f"{where}: name exactly one connection, not {keys}")
    if not keys:
        extra = set(section) - OVERRIDE_KEYS
        if extra:
            raise ConfigError(
                f"{where}: without a connection key it overrides an included source and may only set "
                f"{sorted(OVERRIDE_KEYS)}, not {sorted(extra)}"
            )
        return
    if keys == ["hindsight"] and "bank" not in section:
        raise ConfigError(f"{where}: missing 'bank'")


def load_config(
    path: str | Path | None = None, env: Mapping[str, str] | None = None, *, clients: bool = True
) -> AppConfig:
    """`clients=False` (`thalamus app`, whose users live in its database): `[clients]` is neither checked nor read,
    `AppConfig.clients` is empty; only its names go to `skipped_clients`, for the page to say so."""
    env = os.environ if env is None else env
    path = Path(path or env.get("THALAMUS_CONFIG") or "thalamus.toml").resolve()
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"config file not found: {path}") from None
    except OSError as exc:
        raise ConfigError(f"cannot read config {path}: {exc.strerror}") from None
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"{path}: {exc}") from None
    unknown = set(raw) - _TOP_LEVEL
    if unknown:
        raise ConfigError(f"unknown top-level sections: {sorted(unknown)}")
    server = parse_section(ServerConfig, raw.get("server", {}), "[server]")
    include = _include(raw.get("include", []), path.parent)
    unlock = _unlock(raw.get("unlock", []))
    connections = _connections(raw)
    sources = _table(raw.get("sources", {}), "[sources]")
    for name, section in sources.items():
        if not valid_name(name):
            raise ConfigError(f"invalid source name {name!r}: {NAME_RULE}")
        _check_source(name, section)
    client_configs = {}
    raw_clients = _table(raw.get("clients", {}), "[clients]") if clients else {}
    skipped = raw.get("clients", {}) if not clients else {}
    for name, section in raw_clients.items():
        if not valid_name(name):
            raise ConfigError(f"invalid client name {name!r}: {NAME_RULE}")
        client_configs[name] = parse_section(ClientConfig, section, f"client {name!r}")
    semantic, search_all = raw.get("semantic"), raw.get("search_all")
    for name, value in (("semantic", semantic), ("search_all", search_all)):
        if value is not None:
            _table(value, f"[{name}]")
    data_dir = Path(env.get("THALAMUS_DATA_DIR") or "data")
    return AppConfig(
        path=path,
        server=server,
        include=include,
        connections=connections,
        sources=sources,
        clients=client_configs,
        data_dir=data_dir,
        skipped_clients=tuple(skipped) if isinstance(skipped, dict) else (),
        semantic=semantic,
        search_all=search_all,
        unlock=unlock,
    )


def _printable(value: str, source: str) -> str:
    # A BOM, no-break or zero-width space or a line break inside would make the HTTP library fail with
    # the whole `Bearer <value>` header in its message, and that message is logged: never let such a value through.
    if not (value.isascii() and value.isprintable()):
        raise ConfigError(f"{source} must be printable ASCII (a BOM or line break in it?)")
    return value


def resolve_secret(
    section: Mapping[str, Any], key: str, env: Mapping[str, str] | None = None, base: Path | None = None
) -> str:
    """Read a secret referenced by `<key>_env` (environment variable) or `<key>_file`. A relative `<key>_file`
    counts from `base`, the directory of the file that names it."""
    env = os.environ if env is None else env
    env_name, file_name = section.get(f"{key}_env"), section.get(f"{key}_file")
    if bool(env_name) == bool(file_name):
        raise ConfigError(f"set exactly one of '{key}_env' or '{key}_file'")
    if env_name:
        if not ENV_NAME.fullmatch(str(env_name)):  # may be the pasted secret: never echo it
            raise ConfigError(f"'{key}_env' is not a valid environment variable name")
        value = env.get(str(env_name), "")
        if not value.strip():
            raise ConfigError(f"environment variable {env_name} (from '{key}_env') is unset or empty")
        return _printable(value.strip(), f"environment variable {env_name} (from '{key}_env')")
    try:
        value = (Path(str(file_name)) if base is None else base / str(file_name)).read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"cannot read {key}_file {file_name}: {exc.strerror}") from None
    except UnicodeDecodeError:
        raise ConfigError(f"{key}_file {file_name} is not UTF-8 text") from None
    if not value.strip():
        raise ConfigError(f"{key}_file {file_name} is empty")
    return _printable(value.strip(), f"{key}_file {file_name}")


def section_secret(section: Mapping[str, Any], key: str, where: str, base: Path | None = None) -> str:
    """`resolve_secret` for a config section; errors start with `where`, like those of `parse_section`."""
    try:
        return resolve_secret(section, key, base=base)
    except ConfigError as exc:
        raise ConfigError(f"{where}: {exc}") from None


def optional_secret(section: Mapping[str, Any], key: str, where: str, base: Path | None = None) -> str | None:
    """`section_secret` for a secret a section may leave out: None if it names neither `<key>_env` nor `<key>_file`."""
    if not (section.get(f"{key}_env") or section.get(f"{key}_file")):
        return None
    return section_secret(section, key, where, base)
