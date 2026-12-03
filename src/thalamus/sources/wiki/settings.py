"""The wiki's own settings, `_meta/wiki.toml`: Spine owns the format; Thalamus reads only `agents`."""

from __future__ import annotations

import tomllib
from pathlib import Path

SETTINGS_FILE = "_meta/wiki.toml"


def agents_allowed(root: Path) -> bool:
    """Whether the wiki below root lets agents write: `agents = true` in its _meta/wiki.toml. Missing, a symlink, not
    UTF-8 TOML or any other value: False. Other keys are not checked."""
    file = root / SETTINGS_FILE
    if file.parent.is_symlink() or file.is_symlink() or not file.is_file():
        return False
    try:
        settings = tomllib.loads(file.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return False
    return settings.get("agents") is True
