"""Page templates in `_templates/<name>.md`: a page with `template: <name>` needs the template's sections and keys."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from thalamus.sources.wiki.page import parse_page

TEMPLATES = "_templates"


@dataclass(frozen=True)
class TemplateRule:
    sections: tuple[str, ...]  # the template's `##` headings
    keys: tuple[str, ...]  # the template's `- **Key**:` lines


def load_template(root: Path, name: str) -> TemplateRule | None:
    """The rule of `_templates/<name>.md` in the wiki at `root`; None if there is no such file.

    A name with a path in it and a symlink (the file or the folder) count as missing: never read outside the clone.
    The name must match the file's spelling exactly, as on a case-sensitive forge (also on case-insensitive macOS).
    """
    if not name or any(c in name for c in "/\\\0"):
        return None
    folder = root / TEMPLATES
    path = folder / f"{name}.md"
    try:
        exact = TEMPLATES in os.listdir(root) and path.name in os.listdir(folder)
    except OSError:
        return None
    if not exact or folder.is_symlink() or path.is_symlink() or not path.is_file():
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    page = parse_page(f"{TEMPLATES}/{name}.md", text)
    return TemplateRule(tuple(h.text for h in page.headings if h.level == 2), tuple(page.facts))
