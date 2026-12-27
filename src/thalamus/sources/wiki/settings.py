"""The wiki's own settings, `_meta/wiki.toml`: Spine owns the format. Every wiki needs one with a valid maintainer;
without it no agent writes."""

from __future__ import annotations

import tomllib
import unicodedata
from dataclasses import dataclass
from pathlib import Path

SETTINGS_FILE = "_meta/wiki.toml"
KEYS = {"maintainer", "accepts", "pages", "agents"}
ACCEPTS = {"chats", "facts"}


class WikiSettingsError(ValueError):
    """The settings file is missing or invalid; the message starts with `_meta/wiki.toml:`."""

    def __init__(self, reason: str):
        super().__init__(f"{SETTINGS_FILE}: {reason}")


@dataclass(frozen=True)
class WikiSettings:
    """What thalamus reads of the settings; `maintainer` and `accepts` are only validated (Spine's)."""

    pages: bool
    agents: bool


def _name_problem(name: object) -> str | None:
    """Why `name` is no maintainer name (the rules of Spine's `name_problem`), else None."""
    if not isinstance(name, str) or not name:
        return "maintainer must be a non-empty text"
    if name != name.strip():
        return "maintainer has surrounding whitespace"
    if ":" in name:
        return "maintainer must not contain ':'"
    if name == "spine":
        return "maintainer must not be 'spine'"
    if any(unicodedata.category(c) in ("Cc", "Cs") for c in name):
        return "maintainer has control characters"
    return None


def read_settings(root: Path) -> WikiSettings:
    """The settings of the wiki below root; WikiSettingsError if there are none or they are invalid."""
    file = root / SETTINGS_FILE
    if file.parent.is_symlink() or file.is_symlink():
        raise WikiSettingsError("is a symlink")
    if not file.is_file():
        raise WikiSettingsError("missing; every wiki needs one with a maintainer")
    try:
        data = tomllib.loads(file.read_bytes().decode("utf-8"))
    except OSError:
        raise WikiSettingsError("cannot be read") from None
    except UnicodeDecodeError:
        raise WikiSettingsError("is not UTF-8") from None
    except tomllib.TOMLDecodeError as exc:
        raise WikiSettingsError(f"is not valid TOML ({exc})") from None
    unknown = sorted(set(data) - KEYS)
    if unknown:
        raise WikiSettingsError(f"unknown key {', '.join(unknown)}; valid: {', '.join(sorted(KEYS))}")
    if "maintainer" not in data:
        raise WikiSettingsError("maintainer is missing")
    problem = _name_problem(data["maintainer"])
    if problem:
        raise WikiSettingsError(problem)
    accepts = data.get("accepts", ["chats"])
    if not isinstance(accepts, list) or not all(isinstance(a, str) and a in ACCEPTS for a in accepts):
        raise WikiSettingsError("accepts must be a list of 'chats' and 'facts'")
    for key, default in (("pages", True), ("agents", False)):
        if not isinstance(data.get(key, default), bool):
            raise WikiSettingsError(f"{key} must be true or false")
    return WikiSettings(data.get("pages", True), data.get("agents", False))


def why_not(root: Path) -> str | None:
    """Why agents may not write in the wiki below root, else None."""
    try:
        settings = read_settings(root)
    except WikiSettingsError as exc:
        return str(exc)
    return None if settings.agents else f"{SETTINGS_FILE}: agents is not true"
