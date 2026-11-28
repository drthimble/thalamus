"""Read an included file (Spine's spine.toml, spec §5.3) leniently: only `[wikis.*]`, `[hindsight.*]` and the
`hindsight` + `bank` pairs of `[sinks.*]`. Spine owns that file and may add keys and blocks at any time, so
everything else, unknown keys inside these blocks too, is passed over without a word; a block with an invalid value
drops alone, with a warning, and the rest of the file still counts. Only a file that cannot be read as TOML at all
is an error. Warnings name the block and the key, never a value: a value may be a token or a URL with credentials."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from thalamus.core.config import NAME_RULE, valid_name
from thalamus.core.connections import CONNECTION_KINDS

INCLUDED_KINDS = ("wikis", "hindsight")  # the connection kinds Spine's file has; it has no [lightrag.*]


@dataclass(frozen=True)
class Bank:
    """A `hindsight` + `bank` pair of a sink: one Hindsight source, named after the bank (spec §5.4), or after the
    first sink naming it when the bank's name is no valid source name."""

    sink: str
    hindsight: str  # the name of a [hindsight.*] connection
    bank: str

    @property
    def name(self) -> str:
        """The name of the source this bank becomes."""
        return self.bank if valid_name(self.bank) else self.sink


@dataclass(frozen=True)
class Included:
    path: Path
    # kind ("wikis", "hindsight") -> name -> the block's known keys, raw; a relative token_file is already
    # absolute against path.parent, so it no longer depends on which file named it
    connections: dict[str, dict[str, dict[str, Any]]]
    banks: tuple[Bank, ...]  # in file order; for each (hindsight, bank) pair only the first sink naming it
    warnings: tuple[str, ...]


class IncludeError(Exception):
    """The included file is missing or cannot be read as UTF-8 TOML; the message names its path."""


def _read(path: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise IncludeError(f"included file not found: {path}") from None
    except OSError as exc:
        raise IncludeError(f"cannot read included file {path}: {exc.strerror}") from None
    except UnicodeDecodeError:
        raise IncludeError(f"included file {path} is not UTF-8 text") from None
    except tomllib.TOMLDecodeError as exc:  # its message names line and column, not the text
        raise IncludeError(f"included file {path} is not valid TOML: {exc}") from None


def _blocks(raw: dict[str, Any], kind: str, warn: list[str]) -> dict[str, dict[str, Any]]:
    """The named tables of `[kind.*]` whose name keeps the name rule; anything else is a warning."""
    tables = raw.get(kind, {})
    if not isinstance(tables, dict):
        warn.append(f"[{kind}] skipped: it must be a table")
        return {}
    blocks = {}
    for name, table in tables.items():
        if not valid_name(name):
            warn.append(f"[{kind}] block {name!r} skipped: a name must {NAME_RULE}")
        elif not isinstance(table, dict):
            warn.append(f"[{kind}.{name}] skipped: it must be a table")
        else:
            blocks[name] = table
    return blocks


def _errors(exc: ValidationError) -> str:
    # Built from loc and msg only: the model hides inputs, and this leaves out pydantic's header and doc links.
    return "; ".join(
        f"{'.'.join(map(str, error['loc']))}: {error['msg']}" if error["loc"] else error["msg"]
        for error in exc.errors(include_url=False, include_context=False, include_input=False)
    )


def _connection(kind: str, name: str, block: dict[str, Any], base: Path, warn: list[str]) -> dict[str, Any] | None:
    model = CONNECTION_KINDS[kind]
    known = {key: value for key, value in block.items() if key in model.model_fields}
    try:
        model.model_validate(known)
    except ValidationError as exc:
        warn.append(f"[{kind}.{name}] skipped: {_errors(exc)}")
        return None
    if known.get("token_file"):
        try:
            token_file = Path(known["token_file"]).expanduser()
        except RuntimeError:  # `~user` unknown, or no home directory: never stops Thalamus
            warn.append(f"[{kind}.{name}] skipped: token_file: cannot expand ~")
            return None
        known["token_file"] = str(base / token_file)
    return known


def _banks(sinks: dict[str, dict[str, Any]], warn: list[str]) -> tuple[Bank, ...]:
    banks: dict[tuple[str, str], Bank] = {}
    for name, sink in sinks.items():
        if "hindsight" not in sink:
            continue  # a wiki, radar or home-wiki sink: no Hindsight bank
        hindsight, bank = sink.get("hindsight"), sink.get("bank")
        if not (isinstance(hindsight, str) and hindsight and isinstance(bank, str) and bank):
            warn.append(f"[sinks.{name}] skipped: 'hindsight' and 'bank' must both be non-empty strings")
            continue
        banks.setdefault((hindsight, bank), Bank(name, hindsight, bank))
    return tuple(banks.values())


def read_included(path: Path) -> Included:
    """The connections and Hindsight banks of an included file. Its own `include` is passed over: an included file
    includes nothing (spec §5.3)."""
    raw = _read(path)
    warn: list[str] = []
    connections: dict[str, dict[str, dict[str, Any]]] = {}
    for kind in INCLUDED_KINDS:
        connections[kind] = {}
        for name, block in _blocks(raw, kind, warn).items():
            connection = _connection(kind, name, block, path.parent.absolute(), warn)
            if connection is not None:
                connections[kind][name] = connection
    banks = _banks(_blocks(raw, "sinks", warn), warn)
    return Included(path, connections, banks, tuple(f"{path}: {message}" for message in warn))
