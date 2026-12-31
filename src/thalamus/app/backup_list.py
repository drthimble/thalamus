"""`thal app --backup-list`: what of the instance an update of Dr.Thimble must save before it installs, and put back
when that fails. Spine asks every app with this option and copies what they name; the format is the same in Spine,
Thalamus and Colliculus.

Looking changes nothing and reads no file: a broken thalamus.toml does not stop it, no listed path depends on it."""
# Counterparts: Spine's spine_app/backup_list.py and Colliculus' colliculus_app/backup_list.py.

from __future__ import annotations

import json
import stat
from collections.abc import Callable
from pathlib import Path

import thalamus
from thalamus.app.instance import Instance, InstanceError, locate_instance
from thalamus.app.running import fail

# The names in the instance folder that are left out on purpose. data/ holds copies, the search index and the call log
# (a commit in <wiki>.write that was never pushed is dropped by the next write anyway); the rest belongs to one run.
LEFT = frozenset({"data", "logs", "app.json", "app.lock"})


def backup_list(instance: Instance) -> dict:
    """The absolute paths of what `instance` keeps, only those that exist, links resolved: a link stays where it is
    and its target is saved. An OSError when a path cannot be looked at: leaving it out would lose it."""
    return {
        "version": 1,
        "build": _build(),
        "databases": _existing(stat.S_ISREG, instance.db_path),
        "files": _existing(stat.S_ISREG, instance.config_path),
        "folders": _existing(stat.S_ISDIR, instance.secrets_dir),
    }


def print_backup_list(config: str | None) -> int:
    """Print backup_list of the instance of `config` as one line of ASCII JSON (exit code 0); exit code 2 with the
    reason on stderr. Creates nothing, not even the instance folder."""
    try:
        found = backup_list(locate_instance(config))
    except (InstanceError, OSError) as exc:
        return fail(f"thal app: {exc}")
    print(json.dumps(found))
    return 0


def _build() -> str | None:
    if thalamus.__version__ == thalamus.UNKNOWN_VERSION:  # its "+unknown" is no build
        return None
    return thalamus.split_version(thalamus.__version__)[1]


def _existing(is_kind: Callable[[int], bool], path: Path) -> list[str]:
    """[path, resolved] when there is a file or folder of that kind, else []. Not Path.is_file: it also answers False
    for a path that cannot be looked at."""
    path = path.resolve()
    try:
        mode = path.stat().st_mode
    except (FileNotFoundError, NotADirectoryError):
        return []
    return [str(path)] if is_kind(mode) else []
