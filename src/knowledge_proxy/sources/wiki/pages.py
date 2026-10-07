"""Load all pages of a checked-out wiki."""

from __future__ import annotations

import logging
from pathlib import Path, PurePosixPath

from knowledge_proxy.sources.wiki.page import Page, parse_page

log = logging.getLogger(__name__)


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
            log.warning("skipping unreadable page %s: %r", rel, exc)
            continue
        pages[rel] = parse_page(rel, text)
    return pages
