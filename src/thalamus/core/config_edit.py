"""Edit Thalamus's own config file (never an included one) for `thalamus app`: tomlkit keeps comments and layout,
a change is written to a draft beside the file and probe-loaded before it replaces the file atomically. Also the
`include` entry of `thalamus app --include` and the token files below `secrets/`."""

from __future__ import annotations

import json
import os
import secrets
import stat
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import tomlkit
from tomlkit.container import Container, OutOfOrderTableProxy
from tomlkit.exceptions import TOMLKitError
from tomlkit.items import InlineTable, String, StringType, Table, Trivia

from thalamus.core.config import _include, _printable, coded_error, load_config, parse_section
from thalamus.core.include import Included
from thalamus.core.messages import message
from thalamus.core.registry import source_models
from thalamus.core.resolve import resolve
from thalamus.core.search_all import SearchAllConfig
from thalamus.core.semantic import SemanticConfig

_TABLES = (Container, Table, InlineTable, OutOfOrderTableProxy)
WRAP = 100  # a `purpose` longer than this is written as a """ block, its lines at most about this long
_ESCAPES = {"\\": "\\\\", '"': '\\"', "\t": "\\t", "\r": "\\r"}


def _escaped(text: str) -> str:
    """`text` as the inside of a TOML basic string: backslash, quote, tab, CR and other control characters escaped."""
    return "".join(
        _ESCAPES.get(ch) or (f"\\u{ord(ch):04x}" if ord(ch) < 0x20 or ch == "\x7f" else ch) for ch in text
    )


def _wrapped(line: str) -> list[str]:
    """One line of a purpose cut after the spaces near WRAP; every piece but the last ends in its spaces, so a line
    continuation (a backslash at its end, which also eats the next piece's leading whitespace) keeps them."""
    pieces, rest = [], line
    while len(rest) > WRAP:
        cut = rest.rfind(" ", 0, WRAP)
        if cut <= 0:
            cut = rest.find(" ", 1)  # a word longer than a line: cut after it
        if cut <= 0:
            break
        end = cut
        while end < len(rest) and rest[end] == " ":
            end += 1  # every space of the gap stays before the backslash
        if end == len(rest):
            break
        pieces.append(rest[:end])
        rest = rest[end:]
    return [*pieces, rest]


def multiline(text: str) -> String:
    """`text` as a TOML multi-line basic string (triple quotes) that reads back as exactly `text`: the newline after the
    opening quotes is dropped by TOML, each line of `text` cut near WRAP with line continuations, its own line breaks
    kept as they are."""
    lines = []
    for line in text.split("\n"):
        pieces = [_escaped(piece) for piece in _wrapped(line)]
        lines.append("\\\n".join(pieces))
    return String(StringType.MLB, text, "\n" + "\n".join(lines), Trivia())  # every quote is escaped


def probe_config(path: Path, included: Sequence[Included], env: Mapping[str, str] | None = None) -> None:
    """Load the file at `path` as the app would and check each own source against the model of its kind, and
    `[semantic]` and `[search_all]` against theirs (`[search_all]` needs `[semantic]`, as build_search_all says).
    Reads no token and skips `[clients]`; a ConfigError says what is wrong."""
    config = load_config(path, env, clients=False)
    models = source_models()
    for spec in resolve(config, included).specs:
        if spec.origin is None:
            parse_section(models[spec.kind], spec.section, f"source {spec.name!r}")
    if config.semantic is not None:
        parse_section(SemanticConfig, config.semantic, "[semantic]")
    if config.search_all is not None:
        parse_section(SearchAllConfig, config.search_all, "[search_all]")
        if config.semantic is None:
            raise coded_error(message("config.search_all_needs_semantic"))


def _draft(path: Path, data: bytes, mode: int) -> Path:
    """`data` in a new file `.<name>.<random>.tmp` beside `path` with `mode` (POSIX), flushed to disk."""
    draft = path.with_name(f".{path.name}.{secrets.token_hex(8)}.tmp")
    fd = os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(fd, "wb") as fh:
            if hasattr(os, "fchmod"):  # not on Windows; os.open's mode passed through the umask
                os.fchmod(fh.fileno(), mode)
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
    except BaseException:
        draft.unlink(missing_ok=True)
        raise
    return draft


def _put(draft: Path, path: Path) -> None:
    """Move `draft` onto `path` atomically; the draft is gone either way."""
    try:
        os.replace(draft, path)
    except BaseException:
        draft.unlink(missing_ok=True)
        raise


def _read(path: Path) -> tomlkit.TOMLDocument:
    try:
        return tomlkit.parse(path.read_bytes().decode("utf-8"))
    except FileNotFoundError:
        raise coded_error(message("config.not_found", path=path)) from None
    except UnicodeDecodeError:
        raise coded_error(message("config.not_utf8", path=path)) from None
    except OSError as exc:
        raise coded_error(message("config.unreadable", path=path, why=exc.strerror or type(exc).__name__)) from None
    except TOMLKitError as exc:
        raise coded_error(message("config.invalid_toml", path=path, why=exc)) from None


def _write(path: Path, doc: tomlkit.TOMLDocument, probe: Callable[[Path], None] | None = None) -> None:
    """`doc` onto `path`, keeping the file's mode; `probe` checks the draft first, a failure leaves `path` as it
    was."""
    draft = _draft(path, tomlkit.dumps(doc).encode("utf-8"), stat.S_IMODE(path.stat().st_mode))
    if probe is not None:
        try:
            probe(draft)
        except BaseException:
            draft.unlink(missing_ok=True)
            raise
    _put(draft, path)


class ConfigEditor:
    """Changes to one config file: each `update` reads the file afresh, applies the change and writes the result only
    if `probe` accepts the draft. Not safe for concurrent use: the caller serializes updates."""

    def __init__(self, path: Path, probe: Callable[[Path], None]) -> None:
        self.path = Path(path).resolve()
        self._probe = probe

    def update(self, change: Callable[[tomlkit.TOMLDocument], None]) -> None:
        """Apply `change` to the file; a ConfigError of `change` or of the probe leaves the file unchanged."""
        doc = _read(self.path)
        change(doc)
        _write(self.path, doc, self._probe)


def _same(item: Any, value: Any) -> bool:
    """Whether a TOML item already holds `value`, type included (`1` is not `true`)."""
    old = item.unwrap() if hasattr(item, "unwrap") else item
    return json.dumps(old, sort_keys=True, default=str) == json.dumps(value, sort_keys=True, default=str)


def _sync(table: Any, values: Mapping[str, Any]) -> None:
    for key in [key for key in table if key not in values]:
        del table[key]
    for key, value in values.items():
        if isinstance(value, Mapping):
            if key not in table or not isinstance(table[key], _TABLES):
                table[key] = tomlkit.table()
            _sync(table[key], value)
        elif key not in table or not _same(table[key], value):
            long_purpose = key == "purpose" and isinstance(value, str) and len(value) > WRAP
            table[key] = multiline(value) if long_purpose else value


def _walk(doc: tomlkit.TOMLDocument, keys: Sequence[str], create: bool) -> Any:
    """The table at `keys` (parents created as super tables if `create`); None if it is missing."""
    table: Any = doc
    for depth, key in enumerate(keys):
        if key not in table:
            if not create:
                return None
            table[key] = tomlkit.table(is_super_table=depth < len(keys) - 1)
        table = table[key]
        if not isinstance(table, _TABLES):
            raise coded_error(message("config.not_a_table", where=f"[{'.'.join(keys[: depth + 1])}]"))
    return table


def set_table(doc: tomlkit.TOMLDocument, keys: Sequence[str], values: Mapping[str, Any]) -> None:
    """Make the table at `keys` hold exactly `values`, changing as little as possible: keys missing from `values` go,
    a key is assigned only if its value changes (comments on unchanged lines stay), nested mappings become
    subtables. A `purpose` longer than WRAP is written as a triple-quoted block (multiline) that reads back
    unchanged."""
    _sync(_walk(doc, keys, create=True), values)


def remove_table(doc: tomlkit.TOMLDocument, keys: Sequence[str]) -> None:
    """Remove the table at `keys`; a missing one is fine."""
    parent = _walk(doc, keys[:-1], create=False)
    if parent is not None and keys[-1] in parent:
        del parent[keys[-1]]


def add_include(path: Path, entry: Path) -> bool:
    """Add `entry` (absolute) to `include` of the file at `path` unless an entry resolves to it already (same rule as
    load_config); True if the file was written. No probe (the start loads the file next anyway), but atomic."""
    path = Path(path).resolve()
    try:
        target = entry.expanduser().resolve()
    except RuntimeError:  # `~user` unknown, or no home directory
        raise coded_error(message("config.cannot_expand", where="include:")) from None
    doc = _read(path)
    current = doc.get("include")
    if target in _include(current.unwrap() if current is not None else [], path.parent):
        return False
    if current is None:
        doc["include"] = [str(target)]
    else:
        current.append(str(target))
    _write(path, doc)
    return True


def write_secret(config_path: Path, file_name: str, token: str) -> str:
    """Write `token` (stripped) to `secrets/<file_name>` beside the config file (folder 0o700, file 0o600 on POSIX,
    atomically) and return that path relative to the config file, as `token_file` takes it. An empty token or one
    that is not printable ASCII is a ValueError that never names it."""
    if file_name in ("", ".", "..") or Path(file_name).name != file_name:
        raise ValueError(f"invalid secret file name {file_name!r}")
    value = token.strip()
    if not value:
        raise ValueError("the pasted value is empty")
    _printable(value, message("config.pasted_not_printable"))  # a ConfigError, which is a ValueError
    folder = Path(config_path).parent / "secrets"
    folder.mkdir(mode=0o700, exist_ok=True)
    if os.name != "nt":
        folder.chmod(0o700)  # also tightens a folder that existed with looser rights
    path = folder / file_name
    _put(_draft(path, value.encode("ascii"), 0o600), path)
    return f"secrets/{file_name}"
