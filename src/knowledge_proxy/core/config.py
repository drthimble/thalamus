"""Load and validate the TOML config. Secrets never live in the file, only references to them."""

from __future__ import annotations

import math
import os
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError, model_validator


class ConfigError(ValueError):
    """Invalid or incomplete configuration; the server refuses to start."""


_DURATION = re.compile(r"(\d+(?:\.\d+)?)(ms|s|m|h)")
_UNITS = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}
_NAME = re.compile(r"[a-z][a-z0-9_]*")
_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
NAME_RULE = "start with a lowercase letter, then lowercase letters, digits or '_'"
_TOP_LEVEL = {"server", "clients", "sources", "semantic", "search_all"}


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
    """Rule for client and source names (TOML keys, tool and scope prefixes)."""
    return bool(_NAME.fullmatch(name))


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
    name: str = "knowledge-proxy"
    host: str = "127.0.0.1"  # the container config sets 0.0.0.0 explicitly
    port: int = Field(8000, ge=1, le=65535)
    job_ttl: PositiveDuration = 3600.0  # a finished job result stays fetchable this long
    max_running_jobs: int = Field(3, ge=1)  # per client
    max_jobs: int = Field(20, ge=1)  # per client; above it the oldest finished job is dropped

    @model_validator(mode="after")
    def _jobs_fit(self) -> ServerConfig:
        if self.max_jobs < self.max_running_jobs:
            raise ValueError(f"max_jobs ({self.max_jobs}) must be >= max_running_jobs ({self.max_running_jobs})")
        return self


class ClientConfig(StrictModel):
    token_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")  # the hash printed by `kp token new`
    scopes: list[str] = Field(default_factory=list)
    wait: PositiveDuration | None = None  # slower calls return a job ticket; None = wait until the end


@dataclass(frozen=True)
class AppConfig:
    server: ServerConfig
    clients: dict[str, ClientConfig]
    sources: dict[str, dict[str, Any]]  # raw sections; each source validates its own
    data_dir: Path
    semantic: dict[str, Any] | None = None  # raw [semantic] section; core.semantic validates it
    search_all: dict[str, Any] | None = None  # raw [search_all] section; core.search_all validates it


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


def load_config(path: str | Path | None = None, env: Mapping[str, str] | None = None) -> AppConfig:
    env = os.environ if env is None else env
    path = Path(path or env.get("KP_CONFIG") or "knowledge-proxy.toml")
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
    clients = {}
    for name, section in _table(raw.get("clients", {}), "[clients]").items():
        if not valid_name(name):
            raise ConfigError(f"invalid client name {name!r}: {NAME_RULE}")
        clients[name] = parse_section(ClientConfig, section, f"client {name!r}")
    sources = _table(raw.get("sources", {}), "[sources]")
    for name, section in sources.items():
        if not valid_name(name):
            raise ConfigError(f"invalid source name {name!r}: {NAME_RULE}")
        if "type" not in _table(section, f"source {name!r}"):
            raise ConfigError(f"source {name!r}: missing 'type'")
    semantic, search_all = raw.get("semantic"), raw.get("search_all")
    for name, value in (("semantic", semantic), ("search_all", search_all)):
        if value is not None:
            _table(value, f"[{name}]")
    data_dir = Path(env.get("KP_DATA_DIR") or "data")
    return AppConfig(
        server=server, clients=clients, sources=sources, data_dir=data_dir, semantic=semantic, search_all=search_all
    )


def _printable(value: str, source: str) -> str:
    # A BOM, no-break or zero-width space or a line break inside would make the HTTP library fail with
    # the whole `Bearer <value>` header in its message, and that message is logged: never let such a value through.
    if not (value.isascii() and value.isprintable()):
        raise ConfigError(f"{source} must be printable ASCII (a BOM or line break in it?)")
    return value


def resolve_secret(section: Mapping[str, Any], key: str, env: Mapping[str, str] | None = None) -> str:
    """Read a secret referenced by `<key>_env` (environment variable) or `<key>_file`."""
    env = os.environ if env is None else env
    env_name, file_name = section.get(f"{key}_env"), section.get(f"{key}_file")
    if bool(env_name) == bool(file_name):
        raise ConfigError(f"set exactly one of '{key}_env' or '{key}_file'")
    if env_name:
        if not _ENV_NAME.fullmatch(str(env_name)):  # may be the pasted secret: never echo it
            raise ConfigError(f"'{key}_env' is not a valid environment variable name")
        value = env.get(str(env_name), "")
        if not value.strip():
            raise ConfigError(f"environment variable {env_name} (from '{key}_env') is unset or empty")
        return _printable(value.strip(), f"environment variable {env_name} (from '{key}_env')")
    try:
        value = Path(str(file_name)).read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"cannot read {key}_file {file_name}: {exc.strerror}") from None
    except UnicodeDecodeError:
        raise ConfigError(f"{key}_file {file_name} is not UTF-8 text") from None
    if not value.strip():
        raise ConfigError(f"{key}_file {file_name} is empty")
    return _printable(value.strip(), f"{key}_file {file_name}")


def section_secret(section: Mapping[str, Any], key: str, where: str) -> str:
    """`resolve_secret` for a config section; errors start with `where`, like those of `parse_section`."""
    try:
        return resolve_secret(section, key)
    except ConfigError as exc:
        raise ConfigError(f"{where}: {exc}") from None


def optional_secret(section: Mapping[str, Any], key: str, where: str) -> str | None:
    """`section_secret` for a secret a section may leave out: None if it names neither `<key>_env` nor `<key>_file`."""
    return section_secret(section, key, where) if section.get(f"{key}_env") or section.get(f"{key}_file") else None
