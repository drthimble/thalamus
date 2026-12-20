"""Thalamus: one MCP endpoint for all memory sources.

`__version__` is the installed one (the package's metadata), so the MCP server and the sidebar of the pages name the
same: the release of pyproject.toml, and from a Dr.Thimble package also its build as a local version
(`2.0.0rc1+26k26p07`)."""
# Counterpart: Spine's spine_app/version.py (split_version).
# The same pattern, adapted to each side: a change to what both share goes to both.

from __future__ import annotations

import importlib.metadata

# The version of a Thalamus that is not installed (no metadata, e.g. the sources on PYTHONPATH).
UNKNOWN_VERSION = "0+unknown"
# The name Thalamus is installed under: its pyproject.toml's name, which differs from the import
# name thalamus, as PyPI has a different project called thalamus.
DISTRIBUTION = "drthimble-thalamus"


def installed_version() -> str:
    """The version in the installed metadata of drthimble-thalamus, UNKNOWN_VERSION without them."""
    try:
        return importlib.metadata.version(DISTRIBUTION)
    except importlib.metadata.PackageNotFoundError:
        return UNKNOWN_VERSION


def split_version(version: str) -> tuple[str, str | None]:
    """`version` as (release, build): the build is the local version after "+", None without one (started from the
    source code, not from a Dr.Thimble package)."""
    release, _, build = version.partition("+")
    return release, build or None


__version__ = installed_version()
