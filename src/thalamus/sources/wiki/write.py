"""Write tools of a wiki (spec §9.6): change sets through a write clone of its own, validated before every push.

pr_only pushes a new branch thalamus/<client>/<date>-<slug>-<hex> and opens a pull request on the forge; direct_write
pushes to the configured branch. Never a force push, never a ref deletion; every refspec is built here.
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import unicodedata
from collections.abc import Coroutine, Iterable
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, model_validator

from thalamus.core.access import CLIENT
from thalamus.core.envelope import Envelope, Item
from thalamus.core.privacy import detail
from thalamus.core.source import SourceError
from thalamus.sources.wiki.config import WikiConfig
from thalamus.sources.wiki.forge import Forge
from thalamus.sources.wiki.page import with_updated
from thalamus.sources.wiki.pages import has_hidden_characters, is_ignored, page_path
from thalamus.sources.wiki.repo import COMMIT_ID, GitError, WikiMirror, literal
from thalamus.sources.wiki.schema import (
    SCHEMA_FILE,
    Issue,
    ValidateError,
    WikiSchema,
    issue_lines,
    load_schema,
    validate_repo,
    without_root,
)

log = logging.getLogger(__name__)

MAX_LINE = 200  # title or commit message: one line
MAX_DESCRIPTION = 10_000
IDENTITY = ("Thalamus", "thalamus@localhost")  # author and committer of every write (repo.Git)
PUSH_HINT = "(write permission or branch protection?)"  # the first thing to check when a push is refused
_FIELDS = {"put": {"content"}, "edit": {"old", "new"}, "move": {"to"}, "delete": set()}


class Change(BaseModel):
    """One step of a change set: put (path, content), edit (path, old, new), move (path, to), delete (path)."""

    model_config = ConfigDict(extra="forbid")

    op: Literal["put", "edit", "move", "delete"]
    path: str
    content: str | None = None
    old: str | None = None
    new: str | None = None
    to: str | None = None

    @model_validator(mode="after")
    def _fields_match_op(self) -> Change:
        given = {name for name in ("content", "old", "new", "to") if getattr(self, name) is not None}
        if given != _FIELDS[self.op]:
            raise ValueError(f"op {self.op!r} takes path plus {sorted(_FIELDS[self.op])}, got {sorted(given)}")
        if self.op == "edit" and not self.old:
            raise ValueError("op 'edit' needs a non-empty 'old'")
        return self


def _client() -> str:
    client = CLIENT.get()
    if client is None:
        raise SourceError("writing needs an authenticated client")
    return client


def _one_line(text: str, field: str) -> str:
    text = text.strip()
    if not text or len(text) > MAX_LINE or has_hidden_characters(text):  # NUL included: git's argv
        raise SourceError(
            f"{field} must be one non-empty line of at most {MAX_LINE} characters without control or format characters"
        )
    return text


def _base(base: str) -> str:
    base = base.strip().lower()
    if base and not COMMIT_ID.fullmatch(base):
        raise SourceError("base must be a commit id (7 to 40 hex characters), e.g. meta.commit of a read")
    return base


def _normalized(changes: list[Change], limit: int) -> list[Change]:
    """Checked copies with repo-relative paths; SourceError before any git work."""
    if not 1 <= len(changes) <= limit:
        raise SourceError(f"between 1 and {limit} changes per call, got {len(changes)}")
    normalized = []
    for i, change in enumerate(changes):
        if "\0" in (change.content or "") + (change.new or ""):
            raise SourceError(f"changes[{i}]: text must not contain NUL characters")
        try:
            update = {"path": page_path(change.path)}
            if change.to is not None:
                update["to"] = page_path(change.to)
        except SourceError as exc:
            raise SourceError(f"changes[{i}]: {exc}") from None
        normalized.append(change.model_copy(update=update))
    return normalized


def _paths(raw: bytes) -> list[str]:
    """Sorted paths from git's `-z` output."""
    return sorted(path for path in raw.decode("utf-8", errors="replace").split("\0") if path)


def _slug(title: str) -> str:
    """Branch-safe slug of a title: ASCII, lowercase, kebab-case, at most 40 characters."""
    text = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:40].strip("-") or "change"


def _target(root: Path, rel: str, ignore: list[str], where: str) -> Path:
    """The file of `rel` in the clone; SourceError if it leaves the wiki, is excluded from it or passes a symlink."""
    try:
        normalized = page_path(rel)  # the tools normalize first; this keeps apply_changes inside root on its own
    except SourceError as exc:
        raise SourceError(f"{where}: {exc}") from None
    if normalized != rel:  # e.g. "/ a.md" would write "a.md", not the path the caller checked
        raise SourceError(f"{where}: invalid page path: {rel[:200]!r} (not in normalized form)")
    if is_ignored(rel, ignore):
        raise SourceError(f"{where}: {rel[:200]} is excluded by the wiki's ignore globs and cannot be written")
    current = root
    for part in PurePosixPath(rel).parts:
        current = current / part
        if current.is_symlink():
            raise SourceError(f"{where}: {rel[:200]} passes a symlink")
    return current


def _read(file: Path, where: str) -> str:
    try:
        return file.read_bytes().decode("utf-8")  # bytes: keep the line endings as they are
    except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
        raise SourceError(f"{where}: no such page") from None
    except (OSError, UnicodeDecodeError):
        raise SourceError(f"{where}: the page is not readable as UTF-8 text") from None


def _write(file: Path, text: str, where: str, max_kb: int) -> None:
    data = text.encode("utf-8")
    if len(data) > max_kb * 1024:
        raise SourceError(f"{where}: the page would be larger than {max_kb} KB")
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(data)


def apply_changes(root: Path, changes: list[Change], ignore: list[str], max_kb: int, today: date | None = None) -> None:
    """Apply a change set to the files below root, in order; SourceError names the failing change. Then every page
    whose text a put or edit changed gets `updated: <today>`: last, so an edit may still quote the old line."""
    before: dict[str, bytes | None] = {}  # each page put or edited, by its current path: its bytes before this call
    for i, change in enumerate(changes):
        where = f"changes[{i}] ({change.op} {change.path[:200]})"
        try:
            file = _target(root, change.path, ignore, where)
            if change.op == "put":
                if change.path not in before:
                    before[change.path] = file.read_bytes() if file.is_file() else None
                _write(file, change.content, where, max_kb)
            elif change.op == "edit":
                text = _read(file, where)
                before.setdefault(change.path, text.encode("utf-8"))
                first = text.find(change.old)  # two finds, linear: overlapping matches count as well
                if first == -1:
                    raise SourceError(f"{where}: 'old' occurs 0 times, it must occur exactly once")
                if text.find(change.old, first + 1) != -1:
                    raise SourceError(f"{where}: 'old' occurs more than once, it must occur exactly once")
                _write(file, text.replace(change.old, change.new, 1), where, max_kb)
            elif not file.is_file():
                raise SourceError(f"{where}: no such page")
            elif change.op == "move":
                target = _target(root, change.to, ignore, where)
                if target.exists() or target.is_symlink():
                    raise SourceError(f"{where}: {change.to[:200]} exists already")
                target.parent.mkdir(parents=True, exist_ok=True)
                file.rename(target)
                if change.path in before:
                    before[change.to] = before.pop(change.path)
            else:
                file.unlink()
                before.pop(change.path, None)
        except OSError as exc:  # a file system refusal, e.g. a name over 255 bytes or missing permission
            raise SourceError(f"{where}: cannot apply ({exc.strerror})") from None
    day = (today or date.today()).isoformat()  # the validator's today (FRESH)
    for rel, old in before.items():
        file = root / rel
        data = file.read_bytes()  # written by this call: UTF-8
        if data != old:
            _write(file, with_updated(data.decode("utf-8"), day), f"{rel[:200]} (updated)", max_kb)


def _report(headline: str, issues: list[Issue], changed: set[str]) -> str:
    ordered = sorted(issues, key=lambda issue: issue.severity != "error")  # stable: errors first, path order kept
    return "\n".join([headline, *issue_lines(ordered, changed, "- ")])


def _fenced(text: str) -> str:
    """A Markdown code block the text cannot close."""
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}\n{text}\n{fence}"


def _pr_body(description: str, user: str, changed: list[str], issues: list[Issue]) -> str:
    """The facade's facts first, the agent's description last: it cannot hide or fake them."""
    lines = [f"Proposed by user `{user}` through Thalamus.", "", "Changed pages:"]
    lines.append(_fenced("\n".join(changed)))  # a path is the agent's text: in a code block it cannot add Markdown
    if issues:
        lines += ["", "Validator warnings and hints:", _fenced("\n".join(issue_lines(issues, set(changed))))]
    if description:
        lines += ["", "Description by the agent:", "", description]
    return "\n".join(lines)


@dataclass(frozen=True)
class _Commit:
    """A validated commit in the write clone, not pushed yet."""

    sha: str
    changed: list[str]  # paths, a move as old and new path
    issues: list[Issue]  # warnings and hints only: errors stop before this


class WikiWriter:
    """Applies change sets through its own write clone (never the read mirror), one at a time per wiki."""

    def __init__(self, name: str, config: WikiConfig, clone: WikiMirror, mirror: WikiMirror, forge: Forge | None):
        self.name = name
        self.config = config
        self.clone = clone  # TTL 0: every ensure() fetches and resets to origin/<branch>
        self.mirror = mirror  # the read mirror: made due when behind the write clone, and after a direct write
        self.forge = forge
        self._lock = asyncio.Lock()

    async def idle(self) -> None:
        """Return once no write runs (one whose caller gave up runs to its end, see _shielded) and the write clone
        does not sync."""
        async with self._lock:
            pass
        await self.clone.idle()

    async def propose(self, title: str, changes: list[Change], description: str = "", base: str = "") -> Envelope:
        """pr_only: the change set as one commit on a new branch plus a pull request into the configured branch."""
        client = _client()
        title = _one_line(title, "title")
        if len(description) > MAX_DESCRIPTION:
            raise SourceError(f"description is longer than {MAX_DESCRIPTION} characters")
        if "\0" in description:  # the forge would refuse it after the branch is pushed
            raise SourceError("description must not contain NUL characters")
        changes = _normalized(changes, self.config.max_changes)
        return await self._shielded(self._propose(client, title, description.strip(), changes, _base(base)))

    async def write(self, message: str, changes: list[Change], base: str = "") -> Envelope:
        """direct_write: the change set as one commit pushed to the configured branch."""
        client = _client()
        message = _one_line(message, "message")
        changes = _normalized(changes, self.config.max_changes)
        return await self._shielded(self._write(client, message, changes, _base(base)))

    async def _shielded(self, work: Coroutine[Any, Any, Envelope]) -> Envelope:
        """Run one write to its end even if the caller gives up: git killed midway leaves lock files behind, and a
        branch pushed without its pull request would be lost silently. The outcome then reaches the log only."""
        task = asyncio.create_task(self._serial(work))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            task.add_done_callback(self._log_orphan)
            raise

    async def _serial(self, work: Coroutine[Any, Any, Envelope]) -> Envelope:
        try:
            async with self._lock:  # one write clone, one write at a time
                return await work
        finally:
            work.close()  # cancelled while waiting for the lock: never started, so no "never awaited" warning

    def _log_orphan(self, task: asyncio.Task) -> None:
        if task.cancelled():
            log.warning("%s: a write was cancelled after its caller gave up", self.name)
        elif (exc := task.exception()) is not None:
            log.warning(
                "%s: a write failed after its caller gave up: %s: %s", self.name, type(exc).__name__, detail(exc)
            )
        else:
            log.info("%s: a write finished after its caller gave up: %s", self.name, detail(task.result().items[0].ref))

    async def _propose(self, client: str, title: str, description: str, changes: list[Change], base: str) -> Envelope:
        done = await self._commit(title, client, changes, base)
        day = datetime.now(timezone.utc).date().isoformat()
        branch = f"thalamus/{client}/{day}-{_slug(title)}-{secrets.token_hex(2)}"
        try:
            if await self._tip(branch):
                raise SourceError(f"branch {branch} exists already; nothing was written, call again")
        except GitError as exc:
            raise SourceError(f"{self.name}: {exc}; nothing was written") from None
        await self._push_branch(branch, done.sha)
        log.info("%s: pushed %s (branch %s)", self.name, done.sha[:10], detail(branch))  # if the pull request is lost
        body = _pr_body(description, client, done.changed, done.issues)
        try:
            url = await self.forge.open_pr(branch, self.config.branch, title, body)
        except SourceError:
            raise SourceError(
                f"pushed branch {branch}, but opening the pull request failed: tell the user to open it by hand; "
                "calling again pushes another branch"
            ) from None
        text = f"Opened pull request {url} (branch {branch}); it changes nothing until a human merges it."
        return self._result(done, url, title, text, branch, url)

    async def _write(self, client: str, message: str, changes: list[Change], base: str) -> Envelope:
        done = await self._commit(message, client, changes, base)
        git, root, branch = self.clone.git, self.clone.directory, self.config.branch
        try:
            await git.run("push", "--quiet", "origin", f"HEAD:refs/heads/{branch}", cwd=root)
        except GitError:
            problem = await self._rejected(done.sha)
            if problem is not None:
                sha = done.sha[:10]
                log.warning("%s: push of %s not confirmed: %s", self.name, sha, detail(f"{branch}: {problem}"))
                raise SourceError(problem) from None
        log.info("%s: pushed %s to %s", self.name, done.sha[:10], detail(branch))
        await self.mirror.invalidate()  # the next read pulls the new commit
        return self._result(done, done.sha[:10], message, f"Committed {done.sha[:10]} to {branch}.", branch)

    async def _commit(self, subject: str, client: str, changes: list[Change], base: str) -> _Commit:
        """Write clone at origin/<branch> plus the change set as one local, validated commit. Pushes nothing."""
        await self.clone.ensure()
        if self.clone.error is not None or self.clone.head is None:
            raise SourceError(  # the reason is in the log (WikiMirror), not in the answer: it may name host paths
                f"{self.name}: cannot update the write clone: the repository is unreachable, or a git lock file "
                "left by an interrupted write blocks it (docs/tools.md, Wiki write tools)"
            )
        git, root, origin = self.clone.git, self.clone.directory, self.clone.head
        if self.mirror.head != origin:  # reads lag up to pull_ttl: "read them again" must see what this write saw
            await self.mirror.invalidate()
        try:
            await git.run("clean", "--quiet", "-f", "-d", "-x", cwd=root)  # leftovers of an aborted write
            ignore = self.config.ignore + self._schema(root).ignore
            if base:  # early, with the agent's spelling: a stale `edit` is told so rather than "'old' not found"
                await self._check_base(base, origin, {p for change in changes for p in (change.path, change.to) if p})
            apply_changes(root, changes, ignore, self.config.max_page_kb)
            await git.run("add", "--all", cwd=root)
            left_out = _paths(await git.run("ls-files", "--others", "--ignored", "--exclude-standard", "-z", cwd=root))
            if left_out:  # validated in the tree but never committed
                raise SourceError(f"{', '.join(left_out)}: excluded by the repository's .gitignore")
            if not await git.run("status", "--porcelain", cwd=root):
                raise SourceError("nothing to change: the pages already look like this")
            await git.run("commit", "--quiet", "-m", subject, "-m", f"Client: {client}", cwd=root)
            sha = (await git.run("rev-parse", "HEAD", cwd=root)).decode().strip()
            changed = _paths(await git.run("diff", "--name-only", "--no-renames", "-z", origin, "HEAD", cwd=root))
            if base:  # again, in git's spelling: on a case-insensitive file system "HOST.md" is host.md
                await self._check_base(base, origin, changed)
        except GitError as exc:
            raise SourceError(f"{self.name}: {exc}; nothing was written") from None
        # git's spelling: on a case-insensitive file system "schema.md" is SCHEMA.md
        excluded = [path for path in changed if is_ignored(path, ignore)]
        if excluded:
            raise SourceError(f"{', '.join(excluded)}: excluded by the wiki's ignore globs and cannot be written")
        return _Commit(sha, changed, await self._validate(root, origin, set(changed)))

    def _schema(self, root: Path) -> WikiSchema:
        """The write clone's schema, loaded per write: a pull may have made the wiki Spine's since the last one."""
        try:
            schema = load_schema(root / SCHEMA_FILE)
        except ValidateError as exc:
            problem = without_root(str(exc), root)
            raise SourceError(f"{self.name}: cannot write without a valid {SCHEMA_FILE}: {problem}") from None
        if schema.managed_by:
            raise SourceError(f"{self.name} is managed by {schema.managed_by}; Thalamus does not write to it")
        return schema

    async def _check_base(self, base: str, origin: str, paths: Iterable[str]) -> None:
        git, root = self.clone.git, self.clone.directory
        try:
            await git.run("rev-parse", "--quiet", "--verify", f"{base}^{{commit}}", cwd=root)
        except GitError:
            raise SourceError(f"unknown base commit {base}: read the pages again and pass their meta.commit") from None
        pathspecs = [literal(path) for path in sorted(paths)]  # no pathspec magic from page names
        diff = ("diff", "--name-only", "--no-renames", "-z", base, origin, "--", *pathspecs)
        moved = _paths(await git.run(*diff, cwd=root))
        if moved:
            raise SourceError(f"changed since base {base}: {', '.join(moved)}; read them again, then retry")

    async def _validate(self, root: Path, origin: str, changed: set[str]) -> list[Issue]:
        try:
            issues = await asyncio.to_thread(validate_repo, root, origin)
        except ValidateError as exc:
            raise SourceError(f"{self.name}: validation could not run: {without_root(str(exc), root)}") from None
        errors = sum(issue.severity == "error" for issue in issues)
        if errors:
            raise SourceError(_report(f"validation failed with {errors} errors; nothing was written", issues, changed))
        return issues

    async def _tip(self, branch: str) -> str:
        """Commit id of `branch` on the remote, "" if there is none; GitError if the remote does not answer."""
        out = await self.clone.git.run(
            "ls-remote", "--heads", "origin", f"refs/heads/{branch}", cwd=self.clone.directory
        )
        return out.decode().partition("\t")[0]

    async def _push_branch(self, branch: str, sha: str) -> None:
        """Push HEAD as the new `branch`. Git may fail although the remote took the push (a timeout): look first."""
        try:
            await self.clone.git.run("push", "--quiet", "origin", f"HEAD:refs/heads/{branch}", cwd=self.clone.directory)
        except GitError as exc:
            try:
                tip = await self._tip(branch)
                if tip == sha:
                    return
                problem = "nothing was written" + ("" if tip else f" {PUSH_HINT}")  # no branch: the remote refused
            except GitError:
                problem = f"branch {branch} may exist, look before calling again"
            log.warning("%s: push of %s not confirmed: %s", self.name, sha[:10], detail(f"{branch}: {exc}; {problem}"))
            raise SourceError(f"{self.name}: {exc}; {problem}") from None

    async def _rejected(self, sha: str) -> str | None:
        """Why the push of `sha` to the branch failed, for the agent; None if it landed after all (git timed out
        after the remote took it, or someone pushed on top meanwhile)."""
        git, root, branch = self.clone.git, self.clone.directory, self.config.branch
        try:
            await git.run("fetch", "--quiet", "origin", cwd=root)
            now = (await git.run("rev-parse", f"refs/remotes/origin/{branch}", cwd=root)).decode().strip()
            landed = (await git.run("merge-base", sha, now, cwd=root)).decode().strip() == sha  # sha is behind `now`
        except GitError:
            return f"could not check whether the push to {branch} landed; read {branch} before calling again"
        if landed:
            return None
        if now != self.clone.head:
            return f"{branch} moved while writing; nothing was written, call again"
        return f"the push to {branch} was rejected {PUSH_HINT}; nothing was written"

    def _result(self, done: _Commit, ref: str, title: str, text: str, branch: str, url: str | None = None) -> Envelope:
        if done.issues:
            text += "\n" + _report(f"Validator: {len(done.issues)} warnings or hints.", done.issues, set(done.changed))
        issues = [asdict(issue) for issue in done.issues]
        meta = {"branch": branch, "commit": done.sha[:10], "changed": done.changed, "issues": issues}
        item = Item(ref=ref, content=text, title=title, url=url, meta=meta)
        return Envelope(source=self.name, trust=self.config.trust, items=[item])
