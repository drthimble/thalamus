"""Write tools of a wiki (spec §9.6): change sets through a write clone of its own, validated before every push.

pr_only pushes a new branch kp/<client>/<date>-<slug>-<hex> and opens a pull request on the forge; direct_write
pushes to the configured branch. Never a force push, never a ref deletion; every refspec is built here.
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.wiki.pages import is_ignored

_FIELDS = {"put": {"content"}, "edit": {"old", "new"}, "move": {"to"}, "delete": set()}


class Change(BaseModel):
    """One step of a change set: put (path, content), edit (path, old, new), move (path, to), delete (path)."""

    model_config = ConfigDict(extra="forbid")

    op: Literal["put", "edit", "move", "delete"]
    path: str
    content: str | None = None
    old: str | None = None
    new: str | None = None
    to: str | None = None

    @model_validator(mode="after")
    def _fields_match_op(self) -> Change:
        given = {name for name in ("content", "old", "new", "to") if getattr(self, name) is not None}
        if given != _FIELDS[self.op]:
            raise ValueError(f"op {self.op!r} takes path plus {sorted(_FIELDS[self.op])}, got {sorted(given)}")
        if self.op == "edit" and not self.old:
            raise ValueError("op 'edit' needs a non-empty 'old'")
        return self


def _target(root: Path, rel: str, ignore: list[str], where: str) -> Path:
    """The file of `rel` in the clone; SourceError if it is excluded from the wiki or its way passes a symlink."""
    if is_ignored(rel, ignore):
        raise SourceError(f"{where}: {rel} is excluded by the wiki's ignore globs and cannot be written")
    current = root
    for part in PurePosixPath(rel).parts:
        current = current / part
        if current.is_symlink():
            raise SourceError(f"{where}: {rel} passes a symlink")
    return current


def _read(file: Path, where: str) -> str:
    try:
        return file.read_bytes().decode("utf-8")  # bytes: keep the line endings as they are
    except (FileNotFoundError, IsADirectoryError):
        raise SourceError(f"{where}: no such page") from None
    except (OSError, UnicodeDecodeError):
        raise SourceError(f"{where}: the page is not readable as UTF-8 text") from None


def _write(file: Path, text: str, where: str, max_kb: int) -> None:
    data = text.encode("utf-8")
    if len(data) > max_kb * 1024:
        raise SourceError(f"{where}: the page would be larger than {max_kb} KB")
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
    except OSError as exc:
        raise SourceError(f"{where}: cannot write ({exc.strerror})") from None


def apply_changes(root: Path, changes: list[Change], ignore: list[str], max_kb: int) -> None:
    """Apply a change set to the files below root, in order; SourceError names the failing change."""
    for i, change in enumerate(changes):
        where = f"changes[{i}] ({change.op} {change.path})"
        file = _target(root, change.path, ignore, where)
        if change.op == "put":
            _write(file, change.content, where, max_kb)
        elif change.op == "edit":
            text = _read(file, where)
            count = text.count(change.old)
            if count != 1:
                raise SourceError(f"{where}: 'old' occurs {count} times, it must occur exactly once")
            _write(file, text.replace(change.old, change.new, 1), where, max_kb)
        elif not file.is_file():
            raise SourceError(f"{where}: no such page")
        elif change.op == "move":
            target = _target(root, change.to, ignore, where)
            if target.exists() or target.is_symlink():
                raise SourceError(f"{where}: {change.to} exists already")
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                file.rename(target)
            except OSError as exc:
                raise SourceError(f"{where}: cannot move ({exc.strerror})") from None
        else:
            file.unlink()
