"""Load and validate the TOML config. Secrets never live in the file, only references to them."""

from __future__ import annotations

import math
import os
import re
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal, get_args, get_origin
from urllib.parse import urlsplit

import annotated_types
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError, field_validator, model_validator
from pydantic.fields import FieldInfo

from thalamus.core.envelope import Trust
from thalamus.core.messages import NAME_RULE, CodedText, Message, message, messages_of


class ConfigError(ValueError):
    """Invalid or incomplete configuration; the server refuses to start. `text` is its message as raised: a CodedText
    (coded_error) keeps its codes there, for the web app to show it in its language; str() is the English text."""

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.text = text

    @property
    def messages(self) -> tuple[Message, ...]:
        return messages_of(self.text)


def coded_error(*messages: Message) -> ConfigError:
    """A ConfigError of coded messages, one line each."""
    return ConfigError(CodedText(messages))


_DURATION = re.compile(r"(\d+(?:\.\d+)?)(ms|s|m|h)")
_UNITS = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}
NAME = re.compile(r"[a-z][a-z0-9_]{0,39}")
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_SECTIONS = {"server", "wikis", "hindsight", "lightrag", "sources", "clients", "semantic", "search_all", "experimental"}
_TOP_LEVEL = _SECTIONS | {"include", "unlock"}
# Keys a message never lists as valid: only who knows of them sets them.
HIDDEN_KEYS = frozenset({"unlock"})
# The hidden options a top-level `unlock` list may name; the app offers an option of one only once it is named. The key
# is left out of thalamus.toml.example and the docs, so only who knows of it sets it: hidden is all it is, not a lock.
# "unsupported" offers what works but is kept up by nobody, "experimental" what is not done yet. Spine has the same in
# its spine.toml ([app] unlock). Except "experimental": docs/experimental/ and the example name it.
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
    experimental: dict[str, Any] | None = None  # raw [experimental] section; thalamus.experimental reads it


def _table(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise coded_error(message("config.not_a_table", where=where))
    return value


def parse_section[M: StrictModel](model: type[M], section: Any, where: str) -> M:
    """A config section as its model; errors start with `where` ("[server]", "source 'stories'"), one line each
    (section_messages)."""
    try:
        return model.model_validate(_table(section, where))
    except ValidationError as exc:
        raise coded_error(*section_messages(model, exc, where)) from None


def valid_keys(model: type[BaseModel], hidden: frozenset[str] = HIDDEN_KEYS) -> str:
    """The keys a section of `model` takes, as a message lists them: sorted, hidden ones left out."""
    return ", ".join(sorted(_key(name, field) for name, field in model.model_fields.items() if name not in hidden))


def _key(name: str, field: FieldInfo) -> str:
    return field.alias or name


def _field_at(model: type[BaseModel], path: tuple[str | int, ...]) -> tuple[type[BaseModel] | None, FieldInfo | None]:
    """The model that holds the key at `path` (a pydantic `loc`) and that key's field; None where the path leaves the
    models (a list entry, a dict)."""
    holder: type[BaseModel] | None = model
    field: FieldInfo | None = None
    for i, step in enumerate(path):
        if holder is None or not isinstance(step, str):
            return None, None
        field = next((f for n, f in holder.model_fields.items() if _key(n, f) == step), None)
        if field is None:
            return holder, None
        if i < len(path) - 1:
            annotation = field.annotation
            holder = annotation if isinstance(annotation, type) and issubclass(annotation, BaseModel) else None
    return holder, field


def _model_at(model: type[BaseModel], path: tuple[str | int, ...]) -> type[BaseModel] | None:
    """The model of the table at `path` (a pydantic `loc`) within `model`; None where it is no model."""
    if not path:
        return model
    _, field = _field_at(model, path)
    annotation = getattr(field, "annotation", None)
    return annotation if isinstance(annotation, type) and issubclass(annotation, BaseModel) else None


def _metadata(field: FieldInfo | None) -> list[Any]:
    """The constraints and validators on `field`, also those of an Annotated type inside `X | None`."""
    if field is None:
        return []
    found = list(field.metadata)
    for arg in get_args(field.annotation):
        if get_origin(arg) is Annotated:
            found += _flat(arg)
    return found


def _flat(annotated: Any) -> list[Any]:
    base, *extra = get_args(annotated)
    found: list[Any] = []
    for item in extra:
        found += item.metadata if isinstance(item, FieldInfo) else [item]
    return (_flat(base) if get_origin(base) is Annotated else []) + found


def _bound(field: FieldInfo | None, kind: type, attr: str) -> Any:
    """The bound `attr` of the constraint `kind` (annotated_types.Ge: "ge") on `field`; None without one."""
    return next((getattr(item, attr) for item in _metadata(field) if isinstance(item, kind)), None)


def _choices(field: FieldInfo | None) -> list[Any]:
    """The values a Literal field (or `Literal[…] | None`) takes; [] for any other field."""
    annotation = getattr(field, "annotation", None)
    for candidate in (annotation, *get_args(annotation)):
        if get_origin(candidate) is Literal:
            return list(get_args(candidate))
    return []


def _is_duration(field: FieldInfo | None) -> bool:
    return any(isinstance(item, BeforeValidator) and item.func is parse_duration for item in _metadata(field))


def section_messages(model: type[BaseModel], exc: ValidationError, where: str) -> list[Message]:
    """pydantic's errors of a section of `model` as coded messages, in Spine's words: the unknown keys of a table in one
    message that lists the valid ones (hidden keys left out), then one message per other error. Built from loc, type and
    the model's fields only: no input value, no pydantic header or doc link."""
    unknown: dict[tuple[str | int, ...], list[str]] = {}
    found: list[Message] = []
    for error in exc.errors(include_url=False, include_input=False):
        loc = tuple(error["loc"])
        if error["type"] == "extra_forbidden" and loc:
            unknown.setdefault(loc[:-1], []).append(str(loc[-1]))
            continue
        found.append(_error_message(model, error, loc, where))
    first = []
    for path, keys in unknown.items():
        holder = _model_at(model, path)
        place = " ".join([where, ".".join(map(str, path))]) if path else where
        first.append(
            message(
                "config.unknown_keys",
                where=f"{place}:",
                keys=", ".join(sorted(keys)),
                valid=valid_keys(holder) if holder is not None else "",
            )
        )
    return first + found


def _error_message(model: type[BaseModel], error: Any, loc: tuple[str | int, ...], where: str) -> Message:
    kind = error["type"]
    if not loc:
        return message("config.invalid_section", where=where, why=_why(error))
    key = ".".join(map(str, loc))
    _, field = _field_at(model, loc)
    low, high = _bound(field, annotated_types.Ge, "ge"), _bound(field, annotated_types.Le, "le")
    if _is_duration(field) and kind == "greater_than":
        return message("config.not_positive_duration", where=where, key=key)
    if kind in {"int_type", "int_parsing", "int_from_float", "less_than_equal", "greater_than_equal"} and (
        field is not None and field.annotation in (int, int | None)
    ):
        if low is not None and high is not None:
            return message("config.integer_from_to", where=where, key=key, low=low, high=high)
        if low is not None:
            return message("config.integer_at_least", where=where, key=key, low=low)
        return message("config.not_an_integer", where=where, key=key)
    codes = {
        "missing": "config.missing_key",
        "string_type": "config.not_text",
        "string_too_short": "config.not_a_string",
        "int_type": "config.not_an_integer",
        "int_parsing": "config.not_an_integer",
        "float_type": "config.not_a_number",
        "float_parsing": "config.not_a_number",
        "bool_type": "config.not_a_boolean",
        "bool_parsing": "config.not_a_boolean",
        "list_type": "config.not_a_list",
        "string_pattern_mismatch": "config.bad_form",
    }
    if kind in codes:
        return message(codes[kind], where=where, key=key)
    if kind in {"dict_type", "model_type", "model_attributes_type"}:
        return message("config.not_a_table", where=f"{where} {key}")
    if kind in {"literal_error", "enum"}:
        choices = _choices(field)
        if choices:
            return message("config.not_one_of", where=where, key=key, valid=", ".join(map(repr, choices)))
    return message("config.invalid_value", where=where, key=key, why=_why(error))


def _why(error: Any) -> str:
    """A validator's own text ("Value error, …" without that start), or pydantic's message."""
    text = str(error["msg"])
    return text.removeprefix("Value error, ").removeprefix("Assertion failed, ")


def source_kind(section: Mapping[str, Any]) -> str | None:
    """The connection kind ("wikis", "hindsight", "lightrag") a loaded source section names; None for an override."""
    from thalamus.core.connections import SOURCE_KEY  # connections builds on this module: import late

    return next((kind for kind, key in SOURCE_KEY.items() if key in section), None)


def _include(value: Any, base: Path) -> tuple[Path, ...]:
    if not isinstance(value, list) or not all(isinstance(entry, str) and entry for entry in value):
        raise coded_error(message("config.include_not_list"))
    try:
        return tuple((base / Path(entry).expanduser()).resolve() for entry in value)
    except RuntimeError:  # `~user` unknown, or no home directory; the value is not named
        raise coded_error(message("config.cannot_expand", where="include:")) from None


def _unlock(value: Any) -> frozenset[str]:
    if not isinstance(value, list) or not all(isinstance(entry, str) and entry in UNLOCKS for entry in value):
        raise coded_error(message("config.unlock_not_list", valid=", ".join(repr(u) for u in UNLOCKS)))
    return frozenset(value)


def _connections(raw: Mapping[str, Any]) -> dict[str, dict[str, dict[str, Any]]]:
    """Name rule and table shape only; the connection models check the contents once includes are merged."""
    from thalamus.core.connections import CONNECTION_KINDS  # connections builds on this module: import late

    connections = {}
    for kind in CONNECTION_KINDS:
        tables = _table(raw.get(kind, {}), f"[{kind}]")
        for name, table in tables.items():
            if not valid_name(name):
                raise coded_error(message("config.bad_connection_name", name=name, kind=kind))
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
        raise coded_error(message("config.one_connection", where=where, keys=", ".join(keys)))
    if not keys:
        extra = set(section) - OVERRIDE_KEYS
        if extra:
            raise coded_error(
                message(
                    "config.override_keys",
                    where=where,
                    valid=", ".join(sorted(OVERRIDE_KEYS)),
                    keys=", ".join(sorted(extra)),
                )
            )
        return
    if keys == ["hindsight"] and "bank" not in section:
        raise coded_error(message("config.missing_key", where=where, key="bank"))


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
        raise coded_error(message("config.not_found", path=path)) from None
    except UnicodeDecodeError:
        raise coded_error(message("config.not_utf8", path=path)) from None
    except OSError as exc:
        raise coded_error(message("config.unreadable", path=path, why=exc.strerror or type(exc).__name__)) from None
    except tomllib.TOMLDecodeError as exc:
        raise coded_error(message("config.invalid_toml", path=path, why=exc)) from None
    unknown = set(raw) - _TOP_LEVEL
    if unknown:
        raise coded_error(
            message(
                "config.unknown_top_keys",
                keys=", ".join(sorted(unknown)),
                valid=", ".join(sorted(_TOP_LEVEL - HIDDEN_KEYS)),
            )
        )
    server = parse_section(ServerConfig, raw.get("server", {}), "[server]")
    include = _include(raw.get("include", []), path.parent)
    unlock = _unlock(raw.get("unlock", []))
    connections = _connections(raw)
    sources = _table(raw.get("sources", {}), "[sources]")
    for name, section in sources.items():
        if not valid_name(name):
            raise coded_error(message("config.bad_source_name", name=name))
        _check_source(name, section)
    client_configs = {}
    raw_clients = _table(raw.get("clients", {}), "[clients]") if clients else {}
    skipped = raw.get("clients", {}) if not clients else {}
    for name, section in raw_clients.items():
        if not valid_name(name):
            raise coded_error(message("config.bad_client_name", name=name))
        client_configs[name] = parse_section(ClientConfig, section, f"client {name!r}")
    semantic, search_all, experimental = raw.get("semantic"), raw.get("search_all"), raw.get("experimental")
    for name, value in (("semantic", semantic), ("search_all", search_all), ("experimental", experimental)):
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
        experimental=experimental,
    )


def _printable(value: str, refused: Message) -> str:
    # A BOM, no-break or zero-width space or a line break inside would make the HTTP library fail with
    # the whole `Bearer <value>` header in its message, and that message is logged: never let such a value through.
    if not (value.isascii() and value.isprintable()):
        raise coded_error(refused)
    return value


# Counterparts: Spine's read_secret in spine/secret.py, Colliculus' _key in colliculus/spine.py.
# The same pattern, adapted to each side: a change to what they share goes to all.
def resolve_secret(
    section: Mapping[str, Any],
    key: str,
    env: Mapping[str, str] | None = None,
    base: Path | None = None,
    where: str = "",
) -> str:
    """Read a secret referenced by `<key>_env` (environment variable) or `<key>_file`. A relative `<key>_file`
    counts from `base`, the directory of the file that names it. Errors start with `where` ("" or "[semantic]: ")."""
    env = os.environ if env is None else env
    env_name, file_name = section.get(f"{key}_env"), section.get(f"{key}_file")
    if bool(env_name) == bool(file_name):
        raise coded_error(message("config.secret_one_of", where=where, key=key))
    if env_name:
        if not ENV_NAME.fullmatch(str(env_name)):  # may be the pasted secret: never echo it
            raise coded_error(message("config.secret_env_name", where=where, key=key))
        value = env.get(str(env_name), "")
        if not value.strip():
            raise coded_error(message("config.secret_env_unset", where=where, key=key, name=env_name))
        return _printable(
            value.strip(), message("config.secret_env_not_printable", where=where, key=key, name=env_name)
        )
    try:
        value = (Path(str(file_name)) if base is None else base / str(file_name)).read_text(encoding="utf-8")
    except OSError as exc:
        why = exc.strerror or type(exc).__name__
        raise coded_error(
            message("config.secret_file_unreadable", where=where, key=key, file=file_name, why=why)
        ) from None
    except UnicodeDecodeError:
        raise coded_error(message("config.secret_file_not_utf8", where=where, key=key, file=file_name)) from None
    if not value.strip():
        raise coded_error(message("config.secret_file_empty", where=where, key=key, file=file_name))
    return _printable(value.strip(), message("config.secret_file_not_printable", where=where, key=key, file=file_name))


def section_secret(section: Mapping[str, Any], key: str, where: str, base: Path | None = None) -> str:
    """`resolve_secret` for a config section; errors start with `where`, like those of `parse_section`."""
    return resolve_secret(section, key, base=base, where=f"{where}: ")


def optional_secret(section: Mapping[str, Any], key: str, where: str, base: Path | None = None) -> str | None:
    """`section_secret` for a secret a section may leave out: None if it names neither `<key>_env` nor `<key>_file`."""
    if not (section.get(f"{key}_env") or section.get(f"{key}_file")):
        return None
    return section_secret(section, key, where, base)
