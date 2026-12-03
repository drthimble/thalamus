"""One parsed wiki page. Parsed once; used by the index, the tools and the validator.

Line-based on purpose: the wiki is hand-written Markdown (headings, lists, tables, links), so a
small parser that skips fenced code is enough and stays readable.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Literal

import yaml

from thalamus.sources.wiki.authors import Kind, kind_of


class _Loader(yaml.SafeLoader):
    """SafeLoader without implicit timestamps: `updated: 2026-06-03` stays a string.

    Aliases are rejected (no alias bombs); a wiki page needs none.
    """

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise yaml.composer.ComposerError(None, None, "aliases are not allowed", self.peek_event().start_mark)
        return super().compose_node(parent, index)


_Loader.yaml_implicit_resolvers = {
    key: [r for r in resolvers if r[0] != "tag:yaml.org,2002:timestamp"]
    for key, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


def _construct_int(loader: yaml.SafeLoader, node: yaml.Node) -> int:
    # Hex/binary/base-60 literals load past Python's 4300-digit int limit; a later str() or repr()
    # (tags, keys, schema errors) would then raise ValueError.
    if len(node.value) > 100:
        raise yaml.constructor.ConstructorError(None, None, "integer too long", node.start_mark)
    return yaml.SafeLoader.construct_yaml_int(loader, node)


_Loader.add_constructor("tag:yaml.org,2002:int", _construct_int)

_HEADING = re.compile(r"(#{1,6})\s+(.+?)\s*#*\s*$")
FENCE = re.compile(r"\s{0,3}(```|~~~)")  # a line that opens or closes a code block
INLINE_CODE = re.compile(r"(?<!\\)`[^`]*`")  # an escaped backtick (\`) opens no code span (as Spine reads it)
# The link text may hold backslash escapes: Spine writes brackets in titles as \[ and \].
_LINK = re.compile(r"\[((?:[^\]\\]|\\.){0,300})\]\(\s*<?([^)\s>]{1,500})>?(?:\s+\"[^\"]*\")?\s*\)")
# "- **Key**: Value", optionally as a task item ("- [ ] **Key**: Value", as Spine writes facts in chat files)
_FACT = re.compile(r"\s*[-*]\s+(?:\[[ xX]\]\s+)?\*\*(.+?)\*\*\s*:?\s*(.*)$")
_LEGACY_UPDATED = re.compile(r">\s*Last updated:\s*(\S+)", re.IGNORECASE)
_UPDATED = re.compile(r"updated[ \t]*:")  # the top-level front matter key, not a nested one
_AUTHOR = re.compile(r"author[ \t]*:")
_ANY_AUTHOR = re.compile(r"\s*author\s*:")  # also indented: Spine reads every `key: value` line, the last wins
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


@dataclass(frozen=True)
class Heading:
    level: int
    text: str
    line: int  # 1-based line in the file


@dataclass(frozen=True)
class Section:
    heading: str  # H2 text; "" for the part before the first H2
    text: str  # body below the heading, without the heading line
    line: int


@dataclass(frozen=True)
class Link:
    label: str
    target: str  # raw href as written, e.g. "../SCHEMA.md#links"
    line: int


@dataclass(frozen=True)
class Page:
    path: str  # repo-relative POSIX path
    text: str  # the whole file
    body: str  # the file without front matter
    body_line: int  # 1-based file line where `body` starts
    frontmatter: dict[str, Any] = field(default_factory=dict)
    frontmatter_error: str | None = None  # set when a front matter block exists but is unusable
    has_frontmatter: bool = False
    title: str | None = None  # text of the first H1
    headings: list[Heading] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)
    facts: dict[str, str] = field(default_factory=dict)  # "- **Key**: Value" (or "- [ ] **Key**: …"), first wins
    links: list[Link] = field(default_factory=list)
    legacy_updated: str | None = None  # value of a v1 "> Last updated: ..." line, as written
    assumed_author: str | None = None  # the author by the page's path where its head names none (pages.assume_author)

    @property
    def updated(self) -> str | None:
        """ISO date from front matter, else from the v1 line; None if missing or a placeholder."""
        value = self.frontmatter.get("updated", self.legacy_updated)
        return value if isinstance(value, str) and DATE.fullmatch(value) else None

    @property
    def author(self) -> str | None:
        """The `author` line, trimmed; else the assumed author; None if neither is a non-empty text."""
        return _text(self.frontmatter.get("author")) or self.assumed_author

    @property
    def kind(self) -> Kind:
        """Who wrote the page, by its `author` (authors.kind_of), the assumed one included; without one a human."""
        return kind_of(self.author)

    @property
    def template(self) -> str | None:
        """The name of the page's template in `_templates/`, trimmed; None if missing, empty or not a text."""
        return _text(self.frontmatter.get("template"))

    @property
    def stale_after(self) -> int | Literal["never"] | None:
        """Whole days after `updated` until the page is due for review, or "never"; None if missing or invalid (the
        wiki check reports an invalid value through its schema)."""
        value = self.frontmatter.get("stale_after")
        if value == "never" or (isinstance(value, int) and not isinstance(value, bool) and value >= 1):
            return value
        return None

    @property
    def status(self) -> str:
        value = self.frontmatter.get("status")
        return value if isinstance(value, str) else "stable"

    @property
    def tags(self) -> list[str]:
        value = self.frontmatter.get("tags")
        return [str(t) for t in value if t is not None] if isinstance(value, list) else []


def _text(value: Any) -> str | None:
    return (value.strip() or None) if isinstance(value, str) else None


def _split_frontmatter(text: str) -> tuple[str | None, str, int]:
    """(front matter source or None, body, 1-based body start line)."""
    lines = text.split("\n")
    if not lines or lines[0].rstrip() != "---":
        return None, text, 1
    for i in range(1, len(lines)):
        if lines[i].rstrip() in ("---", "..."):
            return "\n".join(lines[1:i]), "\n".join(lines[i + 1 :]), i + 2
    return None, text, 1  # no closing marker: treat the file as having no front matter


def _close(lines: list[str]) -> int | None:
    """The index of the closing marker of the front matter in `lines`; None without front matter."""
    if lines[0].rstrip() != "---":
        return None
    return next((i for i in range(1, len(lines)) if lines[i].rstrip() in ("---", "...")), None)


def _set_line(lines: list[str], close: int, key: re.Pattern[str], line: str) -> str:
    """`lines` with the top-level `key` line of the front matter (ending at `close`) replaced by `line`, else `line`
    added before the closing marker. Line endings are kept."""
    cr = "\r" if lines[0].endswith("\r") else ""
    found = next((i for i in range(1, close) if key.match(lines[i])), None)
    if found is None:
        lines.insert(close, line + cr)
    else:
        lines[found] = line + cr
    return "\n".join(lines)


def author_lines(text: str) -> int:
    """How many front matter lines of the page look like an `author` line, indented ones included (Spine's reading)."""
    lines = text.split("\n")
    close = _close(lines)
    return 0 if close is None else sum(1 for line in lines[1:close] if _ANY_AUTHOR.match(line))


def with_updated(text: str, day: str) -> str:
    """The page with `updated: <day>` in its front matter: the top-level line replaced, else added before the closing
    marker. A page without front matter stays as it is. Line endings are kept."""
    lines = text.split("\n")  # as _split_frontmatter; a CRLF line keeps its "\r"
    close = _close(lines)
    return text if close is None else _set_line(lines, close, _UPDATED, f"updated: {day}")


def with_author(text: str, author: str) -> str:
    """The page with `author: <author>` in its front matter: the top-level line replaced, else added before the closing
    marker; a page without front matter gets a new one. The value is quoted where YAML would read it otherwise. Line
    endings are kept."""
    lines = text.split("\n")
    line = f"author: {_scalar(author)}"
    close = _close(lines)
    if close is not None:
        return _set_line(lines, close, _AUTHOR, line)
    newline = "\r\n" if lines[0].endswith("\r") else "\n"
    return newline.join(["---", line, "---", ""]) + text


def _scalar(value: str) -> str:
    """`value` as a YAML scalar: plain where it reads back as the same text, else double-quoted."""
    try:
        plain = yaml.load(value, Loader=_Loader) == value and "\n" not in value
    except (yaml.YAMLError, ValueError, RecursionError):  # as parse_page reads it
        plain = False
    return value if plain else json.dumps(value, ensure_ascii=False)


def parse_page(path: str, text: str) -> Page:
    text = text.replace("\r\n", "\n")
    source, body, body_line = _split_frontmatter(text)
    frontmatter: dict[str, Any] = {}
    error = None
    if source is not None:
        try:
            loaded = yaml.load(source, Loader=_Loader)  # a SafeLoader subclass
        except (yaml.YAMLError, ValueError, KeyError, RecursionError) as exc:
            error = f"front matter is not valid YAML ({type(exc).__name__})"
        else:
            if loaded is None:
                loaded = {}
            if isinstance(loaded, dict):
                frontmatter = {str(k): v for k, v in loaded.items()}
            else:
                error = "front matter is not a mapping"

    headings: list[Heading] = []
    sections: list[Section] = []
    facts: dict[str, str] = {}
    links: list[Link] = []
    legacy = None
    current_heading, current_line, current_lines = "", body_line, []
    in_code = False

    def close_section() -> None:
        content = "\n".join(current_lines).strip()
        if current_heading or content:
            sections.append(Section(current_heading, content, current_line))

    for offset, line in enumerate(body.split("\n")):
        number = body_line + offset
        if FENCE.match(line):
            in_code = not in_code
            current_lines.append(line)
            continue
        if in_code:
            current_lines.append(line)
            continue
        heading = _HEADING.fullmatch(line) if len(line) < 300 else None
        if heading:
            level, title = len(heading.group(1)), heading.group(2).strip()
            headings.append(Heading(level, title, number))
            if level == 2:
                close_section()
                current_heading, current_line, current_lines = title, number, []
                continue
            if level == 1:
                continue  # the title is not section text
        if legacy is None and (match := _LEGACY_UPDATED.match(line)):
            legacy = match.group(1)
        if (fact := _FACT.match(line)) and fact.group(1).strip().rstrip(":"):
            facts.setdefault(fact.group(1).strip().rstrip(":").strip(), fact.group(2).strip())
        for match in _LINK.finditer(INLINE_CODE.sub("", line)):
            links.append(Link(match.group(1), match.group(2), number))
        current_lines.append(line)
    close_section()

    title = next((h.text for h in headings if h.level == 1), None)
    return Page(
        path=path,
        text=text,
        body=body,
        body_line=body_line,
        frontmatter=frontmatter,
        frontmatter_error=error,
        has_frontmatter=source is not None,
        title=title,
        headings=headings,
        sections=sections,
        facts=facts,
        links=links,
        legacy_updated=legacy,
    )
