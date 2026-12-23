"""Pages of a checked-out wiki: loading them, and the path rules that read, write and history share."""

from __future__ import annotations

import logging
import unicodedata
from pathlib import Path, PurePosixPath, PureWindowsPath

from thalamus.core.privacy import detail
from thalamus.core.source import SourceError
from thalamus.sources.wiki.page import Page, parse_page

log = logging.getLogger(__name__)

_HIDDEN = {"Cc", "Cf", "Cs", "Zl", "Zp"}  # control, format (bidi overrides, zero-width), surrogate, line, paragraph


def has_hidden_characters(text: str) -> bool:
    """True if text holds a control, format, surrogate or line/paragraph separator character: they spoof names and
    break lines. Other spaces (no-break, ideographic) and unassigned code points are ordinary text."""
    return any(unicodedata.category(char) in _HIDDEN for char in text)


def page_path(path: str) -> str:
    """Client path -> repo-relative POSIX path of a .md file; SourceError for anything else.

    No hidden characters (a path is shown in pull request bodies and lines of text: no control or bidi characters
    that spoof a name), and no `.git` in any case: on a case-insensitive file system `.Git` is the repository's own
    directory. No backslash and no drive (`C:`), on any system: on Windows they lead out of the wiki."""
    text = path.strip().lstrip("/")
    rel = PurePosixPath(text)
    unsafe = has_hidden_characters(text) or ".." in rel.parts or "\\" in text  # NUL included
    unsafe = unsafe or any(PureWindowsPath(part).drive for part in rel.parts)
    if unsafe or any(part.casefold() == ".git" for part in rel.parts) or rel.suffix != ".md":
        raise SourceError(f"invalid page path: {path[:200]!r} (expected a .md path inside the wiki)")
    return rel.as_posix()


def is_ignored(path: str, ignore: list[str]) -> bool:
    pure = PurePosixPath(path)
    return any(pure.full_match(pattern) for pattern in ignore)


def load_pages(root: Path, ignore: list[str]) -> dict[str, Page]:
    """Every `*.md` below root (no .git, no symlinks, no ignored globs), parsed, keyed by path."""
    pages: dict[str, Page] = {}
    for file in sorted(root.rglob("*.md")):
        rel = file.relative_to(root).as_posix()
        if rel.startswith(".git/") or file.is_symlink() or not file.is_file() or is_ignored(rel, ignore):
            continue
        try:
            text = file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            log.warning("skipping an unreadable page: %s: %s", type(exc).__name__, detail(f"{rel}: {exc}"))
            continue
        pages[rel] = parse_page(rel, text)
    return pages
