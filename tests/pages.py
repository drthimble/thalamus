"""Helpers of the web page tests: the folds (details.edit) a page holds its forms in."""

import re

FOLD = re.compile(r'<details class="edit[^"]*"[^>]*data-entry="([^"]+)"([^>]*)>')


def fold_of(page: str, at: str) -> str:
    """The whole fold of the form `at` (its anchor: source-<name>, new-source-<kind>, …), nested folds included."""
    start = page.rindex("<details", 0, page.index(f'data-entry="{at}"'))
    depth = 0
    for tag in re.finditer(r"<details\b|</details>", page[start:]):
        depth += 1 if tag.group(0) == "<details" else -1
        if depth == 0:
            return page[start : start + tag.end()]
    raise AssertionError(f"fold {at} is not closed")


def folds(page: str) -> list[str]:
    """The anchors of the page's folds, in order."""
    return [at for at, _ in FOLD.findall(page)]


def open_folds(page: str) -> list[str]:
    """The anchors of the folds the page shows unfolded."""
    return [at for at, rest in FOLD.findall(page) if re.search(r"\sopen\b", rest)]


def duplicate_ids(page: str) -> list[str]:
    """The ids that stand more than once on the page."""
    ids = re.findall(r'\sid="([^"]+)"', page)
    return sorted({value for value in ids if ids.count(value) > 1})
