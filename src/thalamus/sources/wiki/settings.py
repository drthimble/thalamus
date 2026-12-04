"""The wiki's own settings, `_meta/wiki.toml`: Spine owns the format. Every wiki needs one with a valid maintainer;
without it no agent writes."""

from __future__ import annotations

import tomllib
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from thalamus.sources.wiki.schema import Issue

SETTINGS_FILE = "_meta/wiki.toml"
KEYS = {"maintainer", "accepts", "pages", "agents"}
# Who fixes missing or invalid settings: thalamus cannot, and an agent's write is refused without valid ones.
SETTINGS_FIX = "the maintainer adds it (Spine: spine wiki init/settings; a wiki without a Spine sink: by hand)"
ACCEPTS = {"chats", "facts"}


class SettingsError(ValueError):
    """The settings file is missing or invalid; the message starts with `_meta/wiki.toml:`."""

    def __init__(self, reason: str):
        super().__init__(f"{SETTINGS_FILE}: {reason}")


@dataclass(frozen=True)
class WikiSettings:
    maintainer: str
    accepts: tuple[str, ...] = ("chats",)
    pages: bool = True
    agents: bool = False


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
    """The settings of the wiki below root; SettingsError if there are none or they are invalid."""
    file = root / SETTINGS_FILE
    if file.parent.is_symlink() or file.is_symlink():
        raise SettingsError("is a symlink")
    if not file.is_file():
        raise SettingsError("missing; every wiki needs one with a maintainer")
    try:
        data = tomllib.loads(file.read_bytes().decode("utf-8"))
    except OSError:
        raise SettingsError("cannot be read") from None
    except UnicodeDecodeError:
        raise SettingsError("is not UTF-8") from None
    except tomllib.TOMLDecodeError as exc:
        raise SettingsError(f"is not valid TOML ({exc})") from None
    unknown = sorted(set(data) - KEYS)
    if unknown:
        raise SettingsError(f"unknown key {', '.join(unknown)}")
    if "maintainer" not in data:
        raise SettingsError("maintainer is missing")
    problem = _name_problem(data["maintainer"])
    if problem:
        raise SettingsError(problem)
    accepts = data.get("accepts", ["chats"])
    if not isinstance(accepts, list) or not all(isinstance(a, str) and a in ACCEPTS for a in accepts):
        raise SettingsError("accepts must be a list of 'chats' and 'facts'")
    for key, default in (("pages", True), ("agents", False)):
        if not isinstance(data.get(key, default), bool):
            raise SettingsError(f"{key} must be true or false")
    return WikiSettings(data["maintainer"], tuple(accepts), data.get("pages", True), data.get("agents", False))


def agents_allowed(root: Path) -> bool:
    """Whether the wiki below root lets agents write: valid settings with `agents = true`."""
    return why_not(root) is None


def why_not(root: Path) -> str | None:
    """Why agents may not write in the wiki below root, else None."""
    try:
        settings = read_settings(root)
    except SettingsError as exc:
        return str(exc)
    return None if settings.agents else f"{SETTINGS_FILE}: agents is not true"


def settings_issue(root: Path) -> Issue | None:
    """The check finding for missing or invalid settings, else None."""
    try:
        read_settings(root)
    except SettingsError as exc:
        return Issue("SETTINGS", "error", SETTINGS_FILE, 1, str(exc), SETTINGS_FIX)
    return None
