"""Load and validate the TOML config. Secrets never live in the file, only references to them."""

from __future__ import annotations

import os
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError


class ConfigError(ValueError):
    """Invalid or incomplete configuration; the server refuses to start."""


_DURATION = re.compile(r"^(\d+(?:\.\d+)?)(ms|s|m|h)$")
_UNITS = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}
_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
_TOP_LEVEL = {"server", "clients", "sources"}


def parse_duration(value: Any) -> float:
    """'250ms', '30s', '5m', '1h' -> seconds; plain numbers are seconds."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    match = _DURATION.match(str(value).strip())
    if not match:
        raise ValueError(f"invalid duration {value!r} (expected e.g. '30s', '5m', '1h')")
    return float(match.group(1)) * _UNITS[match.group(2)]


Duration = Annotated[float, BeforeValidator(parse_duration)]


class StrictModel(BaseModel):
    """Base for config sections: unknown keys are errors (catches typos)."""

    model_config = ConfigDict(extra="forbid")


class ServerConfig(StrictModel):
    name: str = "knowledge-proxy"
    host: str = "0.0.0.0"
    port: int = 8000
    data_dir_env: str = "KP_DATA_DIR"


class ClientConfig(StrictModel):
    token_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    scopes: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class AppConfig:
    server: ServerConfig
    clients: dict[str, ClientConfig]
    sources: dict[str, dict[str, Any]]  # raw sections; each source validates its own
    data_dir: Path


def load_config(path: str | Path | None = None, env: Mapping[str, str] | None = None) -> AppConfig:
    env = os.environ if env is None else env
    path = Path(path or env.get("KP_CONFIG") or "knowledge-proxy.toml")
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"config file not found: {path}") from None
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: {exc}") from None
    unknown = set(raw) - _TOP_LEVEL
    if unknown:
        raise ConfigError(f"unknown top-level sections: {sorted(unknown)}")
    for name in raw.get("clients", {}):
        if not _NAME.match(name):
            raise ConfigError(f"invalid client name {name!r}: use lowercase letters, digits, '_'")
    try:
        server = ServerConfig(**raw.get("server", {}))
        clients = {name: ClientConfig(**section) for name, section in raw.get("clients", {}).items()}
    except ValidationError as exc:
        raise ConfigError(str(exc)) from None
    sources = raw.get("sources", {})
    for name, section in sources.items():
        if not _NAME.match(name):
            raise ConfigError(f"invalid source name {name!r}: use lowercase letters, digits, '_'")
        if "type" not in section:
            raise ConfigError(f"source {name!r}: missing 'type'")
    data_dir = Path(env.get(server.data_dir_env) or "data")
    return AppConfig(server=server, clients=clients, sources=sources, data_dir=data_dir)


def resolve_secret(section: Mapping[str, Any], key: str, env: Mapping[str, str] | None = None) -> str:
    """Read a secret referenced by `<key>_env` (environment variable) or `<key>_file`."""
    env = os.environ if env is None else env
    env_name, file_name = section.get(f"{key}_env"), section.get(f"{key}_file")
    if bool(env_name) == bool(file_name):
        raise ConfigError(f"set exactly one of '{key}_env' or '{key}_file'")
    if env_name:
        value = env.get(env_name, "")
        if not value.strip():
            raise ConfigError(f"environment variable {env_name} is unset or empty")
        return value.strip()
    try:
        value = Path(file_name).read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"cannot read {key}_file {file_name}: {exc.strerror}") from None
    if not value.strip():
        raise ConfigError(f"{key}_file {file_name} is empty")
    return value.strip()
