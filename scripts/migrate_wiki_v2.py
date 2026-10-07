"""One-time migration of a v1 wiki clone to format v2 (spec §10.5). Not part of the package.

    uv run python scripts/migrate_wiki_v2.py <clone>           # dry run: print the planned changes
    uv run python scripts/migrate_wiki_v2.py <clone> --apply   # branch migrate-wiki-v2, one commit, report

Pages get front matter (type from the schema globs; updated from "> Last updated:", else the last
commit date plus status: draft) and lose the legacy line; file names become kebab-case ASCII
(git mv) and relative links to renamed files are rewritten. README.md files only get link updates;
skill/** stays untouched. The script never pushes.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

from knowledge_proxy.sources.wiki.page import DATE, parse_page
from knowledge_proxy.sources.wiki.pages import is_ignored, load_pages
from knowledge_proxy.sources.wiki.repo import GIT_BASE_ARGS, git_env
from knowledge_proxy.sources.wiki.schema import (
    SCHEMA_FILE,
    ValidateError,
    format_markdown,
    link_target,
    load_schema,
    validate_repo,
)

BRANCH = "migrate-wiki-v2"
FACTS_SCHEMA = Path(__file__).with_name("facts-wiki-schema.toml")
TEMPLATES = ("_template.md", "kitchen/_recipe_template.md")  # converted too, so new pages start in v2
UNTOUCHED = ["skill/**"]
_LEGACY = re.compile(r">\s*Last updated:\s*(\S+)", re.IGNORECASE)
_INLINE_CODE = re.compile(r"(`[^`]*`)")
_UMLAUTS = {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}


def kebab(name: str) -> str:
    """File name -> kebab-case ASCII: umlauts transliterated, other characters outside [a-z0-9-] -> '-'."""
    stem = unicodedata.normalize("NFC", name.removesuffix(".md")).lower()
    for umlaut, ascii_ in _UMLAUTS.items():
        stem = stem.replace(umlaut, ascii_)
    return re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9-]", "-", stem)).strip("-") + ".md"


def rewrite_links(path: str, text: str, renames: dict[str, str]) -> str:
    """Point relative links at renamed files to the new names; anchors and the relative form stay."""
    lines = text.split("\n")
    for link in parse_page(path, text).links:
        target = link_target(path, link.target)
        if target is None or target[0] not in renames or link.target.startswith(("#", "?")):  # in-page anchors stay
            continue
        href, sep, anchor = link.target.partition("#")
        folder = href.rpartition("/")[0] + "/" if "/" in href else ""
        new = folder + PurePosixPath(renames[target[0]]).name + sep + anchor
        pattern = r"(\]\(\s*<?)" + re.escape(link.target) + r"(?=[>)\s])"
        parts = _INLINE_CODE.split(lines[link.line - 1])  # odd parts are `code` and stay as they are
        parts[::2] = [re.sub(pattern, lambda m: m.group(1) + new, part) for part in parts[::2]]
        lines[link.line - 1] = "".join(parts)
    return "\n".join(lines)


def convert(text: str, type_name: str, updated: str, draft: bool) -> str:
    """Front matter on top; the "> Last updated:" line and one blank line after it go away."""
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if _LEGACY.match(line):
            del lines[i : i + 2 if i + 1 < len(lines) and not lines[i + 1].strip() else i + 1]
            break
    head = ["---", f"type: {type_name}", f"updated: {updated}", *(["status: draft"] if draft else []), "---"]
    return "\n".join(head + lines)


def legacy_date(text: str) -> str | None:
    """The date of the "> Last updated:" line, if it is a real one (not YYYY-MM-DD, not 2026-13-01)."""
    match = next((m for line in text.split("\n") if (m := _LEGACY.match(line))), None)
    try:
        return date.fromisoformat(match.group(1)).isoformat() if match and DATE.fullmatch(match.group(1)) else None
    except ValueError:
        return None


class MigrationError(Exception):
    pass


@dataclass
class Plan:
    renames: dict[str, str] = field(default_factory=dict)  # old path -> new path
    texts: dict[str, str] = field(default_factory=dict)  # old path -> new content
    notes: list[str] = field(default_factory=list)
    add_schema: bool = False


def read_git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory() as home:
        cmd = ["git", *GIT_BASE_ARGS, "-C", str(root), *args]
        return subprocess.run(cmd, env=git_env(Path(home)), capture_output=True, encoding="utf-8", timeout=60)


def write_git(root: Path, *args: str) -> None:
    """Changes run with the user's own git config: the commit needs their identity."""
    subprocess.run(["git", "-C", str(root), *args], check=True)


def plan_migration(root: Path) -> Plan:
    plan = Plan(add_schema=not (root / SCHEMA_FILE).exists())
    schema = load_schema(FACTS_SCHEMA if plan.add_schema else root / SCHEMA_FILE)
    files = load_pages(root, UNTOUCHED)  # every .md except skill/**, parsed
    pages = [p for p in files if PurePosixPath(p).name != "README.md" and not is_ignored(p, schema.ignore)]
    for path in pages:
        new = str(PurePosixPath(path).with_name(kebab(PurePosixPath(path).name)))
        if new != path:
            plan.renames[path] = new
    targets = list(plan.renames.values())
    clashes = sorted({new for new in targets if targets.count(new) > 1 or new in files})
    if clashes:
        raise MigrationError(f"renaming would overwrite {clashes}; rename these files by hand first")
    old_names = {PurePosixPath(old).name for old in plan.renames}
    for path, page in files.items():
        text = (root / path).read_bytes().decode("utf-8")  # bytes: keep line endings exactly
        new_text = rewrite_links(path, text, plan.renames)
        if new_text != text:
            plan.notes.append(f"links         {path}")
        is_template = path in TEMPLATES
        if (path in pages or is_template) and not page.has_frontmatter:
            type_name = schema.type_for(path)
            if type_name is None:
                raise MigrationError(f"no type in {SCHEMA_FILE} matches {path}")
            updated = "YYYY-MM-DD" if is_template else legacy_date(text)
            draft = updated is None
            if draft:
                last_commit = read_git(root, "log", "-1", "--format=%cs", "--", path).stdout.strip()
                updated = last_commit or date.today().isoformat()
            new_text = convert(new_text, type_name, updated, draft)
            plan.notes.append(f"front matter  {path} ({type_name}, {updated}{', draft' if draft else ''})")
        if new_text != text:
            plan.texts[path] = new_text
        # old names still present: links the parser misses (reference definitions, HTML, <a b.md>), or prose
        if stale := sorted(name for name in old_names if name in unquote(new_text)):
            plan.notes.append(f"check         {path}: still names {', '.join(stale)}")
    plan.notes += [f"rename        {old} -> {new}" for old, new in plan.renames.items()]
    if plan.add_schema:
        plan.notes.append(f"add           {SCHEMA_FILE}")
    return plan


def check_ready(root: Path) -> None:
    status = read_git(root, "status", "--porcelain")
    if status.returncode != 0 or status.stdout.strip():
        raise MigrationError("the working tree is not clean (or not a git clone); commit or stash first")
    if read_git(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{BRANCH}").returncode == 0:
        raise MigrationError(f"branch {BRANCH} exists already; delete it or use a fresh clone")


def apply(root: Path, plan: Plan) -> None:
    write_git(root, "switch", "-q", "-c", BRANCH)
    for path, text in plan.texts.items():
        (root / path).write_bytes(text.encode("utf-8"))
    for old, new in plan.renames.items():
        write_git(root, "mv", "--", old, new)
    if plan.add_schema:
        (root / SCHEMA_FILE).write_bytes(FACTS_SCHEMA.read_bytes())
    write_git(root, "add", "-A")
    message = ["-m", "Migrate the wiki to format v2", "-m", "Generated by scripts/migrate_wiki_v2.py."]
    write_git(root, "commit", "-q", *message)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="One-time migration of a wiki clone to format v2.")
    parser.add_argument("clone", type=Path, help="path to a clean clone of the wiki")
    parser.add_argument("--apply", action="store_true", help=f"create branch {BRANCH} and commit the changes")
    args = parser.parse_args(argv)
    root = args.clone
    try:
        if not (root / ".git").exists():
            raise MigrationError(f"{root} is not a git clone")
        if args.apply:
            check_ready(root)
        plan = plan_migration(root)
    except (MigrationError, ValidateError) as exc:
        print(f"migrate: {exc}", file=sys.stderr)
        return 1
    print("\n".join(plan.notes) or "nothing to migrate")
    if not args.apply:
        print("\ndry run: nothing changed; rerun with --apply")
        return 0
    try:
        apply(root, plan)
    except subprocess.CalledProcessError as exc:
        print(f"migrate: {exc}", file=sys.stderr)
        print("nothing was pushed; delete this clone and start again from a fresh one", file=sys.stderr)
        return 1
    print(f"\ncommitted on branch {BRANCH} (not pushed). Validator report:\n")
    print(format_markdown(validate_repo(root)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
