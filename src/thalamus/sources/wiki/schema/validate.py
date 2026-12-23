"""validate_repo: the base rules over a whole wiki clone, plus Markdown and JSON reports."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from dataclasses import asdict
from datetime import date
from pathlib import Path

from thalamus.sources.wiki.page import Page
from thalamus.sources.wiki.pages import is_ignored, load_pages, spine_files
from thalamus.sources.wiki.repo import RENAME_LOG_ARGS, git_base_args, git_env, parse_renames
from thalamus.sources.wiki.schema.model import SCHEMA_FILE, ValidateError, load_schema
from thalamus.sources.wiki.schema.rules import (
    INDEX_RULES,
    PAGE_RULES,
    Issue,
    Repo,
    is_index,
    link_target,
)
from thalamus.sources.wiki.schema.templates import TEMPLATES, load_template

SEVERITIES = {"error": 0, "warning": 1, "info": 2}
MAX_REPORT = 50  # issue lines in one answer to an agent


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    with tempfile.TemporaryDirectory() as home:
        cmd = ["git", *git_base_args(), "-C", str(root), *args]
        # git must not walk up to an enclosing repository
        env = {**git_env(Path(home)), "GIT_CEILING_DIRECTORIES": str(Path(root).absolute().parent)}
        return subprocess.run(cmd, env=env, capture_output=True, timeout=60, check=False)  # callers read returncode


def _renames(root: Path) -> dict[str, str]:
    """Rename history for LINK fix hints; no git repository (or no git) -> no hints."""
    if not (root / ".git").exists():
        return {}
    try:
        result = _git(root, *RENAME_LOG_ARGS)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    return parse_renames(result.stdout) if result.returncode == 0 else {}


def _files(root: Path) -> set[str]:
    """Every file and folder below root except .git, spelled as on disk (also on case-insensitive macOS)."""
    files = {"."}
    for folder, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d != ".git"]
        base = Path(folder).relative_to(root).as_posix()
        files.update(name if base == "." else f"{base}/{name}" for name in dirs + names if name != ".git")
    return files


def _changed(root: Path, since: str) -> set[str]:
    if since.startswith("-"):
        raise ValidateError(f"invalid revision {since!r}")
    if not (root / ".git").exists():
        raise ValidateError(f"--changed-since needs a git repository: {root}")
    try:
        result = _git(root, "diff", "--name-only", "--no-renames", "-z", since, "HEAD", "--")
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValidateError(f"git diff failed: {exc!r}") from None
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip().splitlines()[:1]
        raise ValidateError(f"git diff {since} HEAD failed: {' '.join(detail) or result.returncode}")
    return {path for path in result.stdout.decode("utf-8", errors="replace").split("\0") if path}


def _targets(page: Page) -> set[str]:
    return {target[0] for link in page.links if (target := link_target(page.path, link.target))}


def _template_path(page: Page) -> str | None:
    return f"{TEMPLATES}/{page.template}.md" if page.template else None


def validate_repo(root: Path, changed_since: str | None = None, today: date | None = None) -> list[Issue]:
    """Issues of the wiki at `root` (needs wiki-schema.toml), sorted by path, severity and line.

    With `changed_since` only pages changed since that commit, pages linking to them and pages whose template changed
    are checked; INDEX still sees every index page (README.md, INDEX.md).
    """
    root = Path(root)
    schema = load_schema(root / SCHEMA_FILE)
    every = load_pages(root, [], spine_files(root))
    pages = {path: page for path, page in every.items() if not is_ignored(path, schema.ignore)}
    indexed = set().union(*(_targets(page) for path, page in pages.items() if is_index(path)))
    selected = list(pages)
    if changed_since is not None:
        changed = _changed(root, changed_since)
        if SCHEMA_FILE not in changed:  # new rules concern every page
            selected = [
                path for path, page in pages.items()
                if path in changed or _targets(page) & changed or _template_path(page) in changed
            ]
    names = {name for path in selected if not is_index(path) and (name := pages[path].template)}
    templates = {name: load_template(root, name) for name in sorted(names)}
    repo = Repo(schema, every, _files(root), _renames(root), indexed, templates, today or date.today())
    issues: list[Issue] = []
    for path in selected:
        index = is_index(path)
        rule = None if index else schema.kinds.get(pages[path].kind)  # an index page has no kind
        skip = rule.skip_rules if rule else []
        for check in INDEX_RULES if index else PAGE_RULES:
            issues += [issue for issue in check(pages[path], repo) if issue.code not in skip]
    return sorted(issues, key=_order)


def _order(issue: Issue) -> tuple[str, int, int, str]:
    return issue.path, SEVERITIES[issue.severity], issue.line, issue.code


def format_markdown(issues: list[Issue]) -> str:
    """Report for humans: one section per page, pages with errors first, errors first within a page."""
    counts = {severity: sum(i.severity == severity for i in issues) for severity in SEVERITIES}
    summary = f"{counts['error']} errors, {counts['warning']} warnings, {counts['info']} infos"
    out = ["# Wiki validation", "", summary, ""]
    groups: dict[str, list[Issue]] = {}
    for issue in sorted(issues, key=_order):
        groups.setdefault(issue.path, []).append(issue)
    for path, group in sorted(groups.items(), key=lambda item: (SEVERITIES[item[1][0].severity], item[0])):
        out += [f"## {path}", ""]
        for issue in group:
            fix = f" — fix: {issue.fix}" if issue.fix else ""
            out.append(f"- **{issue.severity}** `{issue.code}` line {issue.line}: {issue.message}{fix}")
        out.append("")
    return "\n".join(out)


def issue_lines(issues: list[Issue], changed: set[str] | None = None, bullet: str = "") -> list[str]:
    """`<severity> <code> <path>:<line>: <message> — fix: <fix>` per issue, at most MAX_REPORT plus "… and N more".
    With `changed` (the pages of a write), issues on other pages say "(not in your change)"."""
    lines = []
    for issue in issues[:MAX_REPORT]:
        fix = f" — fix: {issue.fix}" if issue.fix else ""
        outside = " (not in your change)" if changed is not None and issue.path not in changed else ""
        lines.append(f"{bullet}{issue.severity} {issue.code} {issue.path}:{issue.line}: {issue.message}{fix}{outside}")
    if len(issues) > MAX_REPORT:
        lines.append(f"{bullet}… and {len(issues) - MAX_REPORT} more")
    return lines


def format_json(issues: list[Issue]) -> str:
    return json.dumps([asdict(issue) for issue in issues], ensure_ascii=False, indent=2) + "\n"


def without_root(text: str, root: Path) -> str:
    """An error text for agents without the clone's absolute path: the host's layout is not theirs to know."""
    return text.replace(f"{root}{os.sep}", "").replace(f"{root}/", "").replace(str(root), "the repository")
