"""Base rules (base = 1, spec §10.3): one function per code, each returns a list of Issues."""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass
from datetime import date
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Literal
from urllib.parse import unquote

from jsonschema import Draft202012Validator

from knowledge_proxy.sources.wiki.page import FENCE, INLINE_CODE, Page, Section
from knowledge_proxy.sources.wiki.repo import follow_rename

if TYPE_CHECKING:  # model imports RULE_CODES from here
    from knowledge_proxy.sources.wiki.schema.model import TypeRule, WikiSchema

Severity = Literal["error", "warning", "info"]

_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")  # http:, https:, mailto:, …
_KEBAB = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*\.md")
# YYYY-MM-DD, the word TODO, and <…> template markers (not autolinks, comments, e-mails, closing tags,
# common inline HTML tags, comparisons or arrows)
_TAGS = "a|b|i|s|u|br|hr|img|em|strong|kbd|sub|sup|small|mark|del|ins|details|summary|span|div|p|code|pre"
_PLACEHOLDER = re.compile(
    rf"YYYY-MM-DD|\bTODO\b|(?<!\]\()<(?![A-Za-z][A-Za-z0-9+.-]*:|[!/\s=-]|(?:{_TAGS})(?=[\s/>]))[^<>@\n]+>"
)


@dataclass(frozen=True)
class Issue:
    code: str
    severity: Severity
    path: str
    line: int
    message: str
    fix: str | None = None


@dataclass(frozen=True)
class Repo:
    """What the rules need besides the page itself."""

    schema: WikiSchema
    pages: dict[str, Page]  # every *.md of the repo, ignored ones included (anchor targets)
    files: set[str]  # every file and folder path, spelled exactly as on disk (Forgejo is case-sensitive)
    renames: dict[str, str]  # old -> new path from the git history (empty without git)
    indexed: set[str]  # paths linked from an index page (README.md, INDEX.md)
    today: date


def section_key(heading: str) -> str:
    """Tolerant section name: case-insensitive, without a trailing ':' and a trailing '(…)'."""
    text = re.sub(r"\s*\([^()]*\)$", "", heading.strip().rstrip(":").rstrip())
    return text.rstrip(":").strip().casefold()


def _rule(page: Page, repo: Repo) -> TypeRule | None:
    name = repo.schema.type_for(page.path)
    return repo.schema.types[name] if name else None


def check_fm(page: Page, repo: Repo) -> list[Issue]:
    def issue(message: str, fix: str | None = None, code: str = "FM", severity: Severity = "error") -> Issue:
        return Issue(code, severity, page.path, 1, message, fix)

    if not page.has_frontmatter:
        return [issue("front matter missing", "start the file with a --- block (type, updated)")]
    if page.frontmatter_error:
        return [issue(page.frontmatter_error, "fix the YAML between the --- lines")]
    type_name = repo.schema.type_for(page.path)
    schema = repo.schema.frontmatter_schema(type_name)
    validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
    try:
        errors = sorted(validator.iter_errors(page.frontmatter), key=lambda e: (e.json_path, e.message))
    except RecursionError:  # e.g. format "regex" compiles page values, deep nesting overflows the stack
        return [issue("a front matter value is too complex to check", "simplify the values")]
    issues = []
    for error in errors:
        message = f"{error.json_path}: {error.message}"
        if error.validator == "additionalProperties":  # typo or unknown field
            issues.append(issue(message, "check the spelling or remove the field", "FM_UNKNOWN", "warning"))
        else:
            issues.append(issue(message))
    if type_name and page.type and page.type != type_name:
        message = f"type {page.type!r} does not match the path (expected {type_name!r})"
        issues.append(issue(message, f"set type: {type_name}"))
    return list(dict.fromkeys(issues))  # a type fragment may repeat a base constraint


def check_title(page: Page, repo: Repo) -> list[Issue]:
    h1 = [h for h in page.headings if h.level == 1]
    if len(h1) != 1:
        line = h1[1].line if h1 else page.body_line
        message = f"expected exactly one H1, found {len(h1)}"
        return [Issue("TITLE", "error", page.path, line, message, "keep one '# Title'")]
    if page.headings[0].level != 1:
        line = page.headings[0].line
        return [Issue("TITLE", "error", page.path, line, "the H1 is not the first heading", "move '# Title' up")]
    return []


def check_section(page: Page, repo: Repo) -> list[Issue]:
    rule = _rule(page, repo)
    found: dict[str, list[Section]] = {}
    for section in page.sections:
        if section.heading:
            found.setdefault(section_key(section.heading), []).append(section)
    issues = []
    for name in rule.sections if rule else []:
        matches = found.get(section_key(name))
        if not matches:
            message, fix = f"section '## {name}' missing", f"add '## {name}'"
            issues.append(Issue("SECTION", "error", page.path, page.body_line, message, fix))
        elif not any(s.text for s in matches):
            message = f"section '## {name}' is empty"
            issues.append(Issue("SECTION", "warning", page.path, matches[0].line, message, "fill it in"))
    return issues


def check_keys(page: Page, repo: Repo) -> list[Issue]:
    rule = _rule(page, repo)
    have = {key.casefold() for key in page.facts}
    return [
        Issue("KEYS", "warning", page.path, page.body_line, f"fact '{key}' missing", f"add '- **{key}**: …'")
        for key in (rule.keys if rule else [])
        if key.casefold() not in have
    ]


INDEX_NAMES = ("README.md", "INDEX.md")  # INDEX.md: the full index of Spine wikis next to a short README.md


def is_index(path: str) -> bool:
    return PurePosixPath(path).name in INDEX_NAMES


def link_target(page_path: str, href: str) -> tuple[str, str] | None:
    """Relative href -> (repo-relative path, anchor), both URL-decoded; None for URLs, mailto: etc.

    `#anchor` alone points to the page itself; a path starting with `../` leaves the repository.
    """
    if _SCHEME.match(href) or href.startswith("//"):  # URLs, mailto:, protocol-relative //host/x
        return None
    raw, _, anchor = href.partition("#")
    raw = unquote(raw.partition("?")[0])
    if not raw:
        return page_path, unquote(anchor)
    base = "" if raw.startswith("/") else posixpath.dirname(page_path)
    return posixpath.normpath(posixpath.join(base, raw.lstrip("/"))), unquote(anchor)


def slugs(page: Page, anchors: str = "forgejo") -> set[str]:
    """Heading anchors as the forge builds them; repeated headings get -1, -2, …

    forgejo: the runs of word characters joined by `-`, lowercase. gitlab: lowercase, everything but word
    characters, `-` and the space removed, then every space a `-` (no run of `-` collapsed).
    """
    seen: dict[str, int] = {}
    result = set()
    for heading in page.headings:
        if anchors == "gitlab":
            slug = re.sub(r"[^\w\- ]", "", heading.text.lower()).replace(" ", "-")
        else:
            slug = "-".join(re.findall(r"\w+", heading.text)).lower()
        count = seen.get(slug, 0)
        seen[slug] = count + 1
        result.add(f"{slug}-{count}" if count else slug)
    return result


def overdue(page: Page, schema: WikiSchema, today: date) -> bool:
    """The FRESH condition: `updated` is older than max_age_days of the page's type (or the default)."""
    max_age = schema.max_age(schema.type_for(page.path))
    if not max_age or page.updated is None:
        return False
    try:
        return (today - date.fromisoformat(page.updated)).days > max_age
    except ValueError:  # e.g. 2026-13-01; FM reports it
        return False


def check_link(page: Page, repo: Repo) -> list[Issue]:
    issues = []
    anchors: dict[str, set[str]] = {}  # target path -> its slugs, computed once per page
    for link in page.links:
        target = link_target(page.path, link.target)
        if target is None:
            continue
        path, anchor = target
        if path == ".." or path.startswith("../"):
            issues.append(Issue("LINK", "error", page.path, link.line, f"link leaves the repository: {link.target}"))
        elif path not in repo.files:  # exact spelling: Forgejo would answer 404 for a wrong case
            moved = follow_rename(path, repo.renames, lambda p: p in repo.files)
            fix = None
            if moved:
                fix = f"moved to {posixpath.relpath(moved, posixpath.dirname(page.path) or '.')}"
                fix += f"#{anchor}" if anchor else ""
            issues.append(Issue("LINK", "error", page.path, link.line, f"link target missing: {link.target}", fix))
        elif anchor and path in repo.pages:
            if path not in anchors:
                anchors[path] = slugs(repo.pages[path], repo.schema.anchors)
            if anchor not in anchors[path]:
                issues.append(Issue("LINK", "error", page.path, link.line, f"anchor #{anchor} not found in {path}"))
    return issues


def check_index(page: Page, repo: Repo) -> list[Issue]:
    if page.path in repo.indexed:
        return []
    fix = "link it from INDEX.md or its folder's README.md"
    return [Issue("INDEX", "warning", page.path, 1, "not linked from any README.md or INDEX.md", fix)]


def check_fresh(page: Page, repo: Repo) -> list[Issue]:
    if not overdue(page, repo.schema, repo.today):
        return []
    max_age = repo.schema.max_age(repo.schema.type_for(page.path))
    message = f"updated {page.updated} is older than {max_age} days"
    return [Issue("FRESH", "info", page.path, 1, message, "review the page, then set updated to today")]


def check_name(page: Page, repo: Repo) -> list[Issue]:
    name = PurePosixPath(page.path).name
    if _KEBAB.fullmatch(name):
        return []
    message = f"file name {name!r} is not kebab-case ASCII"
    return [Issue("NAME", "warning", page.path, 1, message, "rename it (a-z, 0-9, '-') and update the links to it")]


def check_placeholder(page: Page, repo: Repo) -> list[Issue]:
    issues, in_code = [], False
    for offset, line in enumerate(page.body.split("\n")):
        if FENCE.match(line):
            in_code = not in_code
            continue
        found = [] if in_code else _PLACEHOLDER.findall(INLINE_CODE.sub("", line))
        if found:
            message = f"template marker left: {', '.join(dict.fromkeys(found))}"
            issues.append(Issue("PLACEHOLDER", "warning", page.path, page.body_line + offset, message, "replace it"))
    return issues


PAGE_RULES = (
    check_fm, check_title, check_section, check_keys, check_link,
    check_index, check_fresh, check_name, check_placeholder,
)
INDEX_RULES = (check_title, check_link, check_placeholder)  # README.md and INDEX.md files are index pages
# every code the rules above emit: what [types.*] skip_rules may name
RULE_CODES = frozenset({
    "FM", "FM_UNKNOWN", "TITLE", "SECTION", "KEYS", "LINK", "INDEX", "FRESH", "NAME", "PLACEHOLDER",
})
