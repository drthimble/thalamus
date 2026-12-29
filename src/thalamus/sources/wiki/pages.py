"""Pages of a checked-out wiki: loading them, and the path rules that read, write and history share."""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import replace
from pathlib import Path, PurePosixPath, PureWindowsPath

from thalamus.core.privacy import detail
from thalamus.core.source import SourceError
from thalamus.sources.wiki.authors import SPINE
from thalamus.sources.wiki.page import Page, parse_page
from thalamus.sources.wiki.settings import WikiSettingsError, read_settings

log = logging.getLogger(__name__)

# Spine's fixed files: Spine writes them without a head, so in a wiki with topic pages they are Spine's by their path.
SPINE_FILES = re.compile(r"README\.md|INDEX\.md|SCHEMA\.md|chats/[0-9]{4}/README\.md")

# A part of a path that is the repository's own directory: `.git` in any case (a case-insensitive file system), and as
# Windows may read it: with dots and spaces at the end, by its short name `git~1`, or with a stream (`.git::$…`).
_GIT_FOLDER = re.compile(r"(\.git|git~[0-9]+)[. ]*(:.*)?", re.IGNORECASE)

_HIDDEN = {"Cc", "Cf", "Cs", "Zl", "Zp"}  # control, format (bidi overrides, zero-width), surrogate, line, paragraph


def has_hidden_characters(text: str) -> bool:
    """True if text holds a control, format, surrogate or line/paragraph separator character: they spoof names and
    break lines. Other spaces (no-break, ideographic) and unassigned code points are ordinary text."""
    return any(unicodedata.category(char) in _HIDDEN for char in text)


def page_path(path: str) -> str:
    """Client path -> repo-relative POSIX path of a .md file; SourceError for anything else.

    No hidden characters (a path is shown in answers, commit diffs and lines of text: no control or bidi characters
    that spoof a name), and no `.git` in any spelling a file system takes for it (_GIT_FOLDER). No backslash
    and no drive (`C:`), on any system: on Windows they lead out of the wiki."""
    text = path.strip().lstrip("/")
    rel = PurePosixPath(text)
    unsafe = has_hidden_characters(text) or ".." in rel.parts or "\\" in text  # NUL included
    unsafe = unsafe or any(PureWindowsPath(part).drive for part in rel.parts)
    if unsafe or any(_GIT_FOLDER.fullmatch(part) for part in rel.parts) or rel.suffix != ".md":
        raise SourceError(f"invalid page path: {path[:200]!r} (expected a .md path inside the wiki)")
    return rel.as_posix()


def is_ignored(path: str, ignore: list[str]) -> bool:
    pure = PurePosixPath(path)
    return any(pure.full_match(pattern) for pattern in ignore)


def spine_files(root: Path) -> bool:
    """Whether Spine's fixed files count as Spine's in the wiki below root: its `_meta/wiki.toml` is valid and says
    `pages = true`."""
    try:
        return read_settings(root).pages
    except WikiSettingsError:
        return False


def parse_authored(path: str, text: str, spine: bool) -> Page:
    """The page parsed, with the assumed author `spine` if `spine` (spine_files of its wiki), its path is one of
    SPINE_FILES and its head names no author."""
    page = parse_page(path, text)
    if spine and page.author is None and SPINE_FILES.fullmatch(path):
        return replace(page, assumed_author=SPINE)
    return page


def load_pages(root: Path, ignore: list[str], spine: bool) -> dict[str, Page]:
    """Every `*.md` below root (no .git, no symlinks, no ignored globs), parsed, keyed by path; `spine`: spine_files
    of root (parse_authored)."""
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
        pages[rel] = parse_authored(rel, text, spine)
    return pages
