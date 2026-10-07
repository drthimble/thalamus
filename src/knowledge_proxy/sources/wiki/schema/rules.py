"""Base rules (base = 1, spec §10.3): one function per code, each returns a list of Issues."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Literal

from jsonschema import Draft202012Validator

from knowledge_proxy.sources.wiki.page import Page, Section
from knowledge_proxy.sources.wiki.schema.model import TypeRule, WikiSchema

Severity = Literal["error", "warning", "info"]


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
    indexed: set[str]  # paths linked from a README.md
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
