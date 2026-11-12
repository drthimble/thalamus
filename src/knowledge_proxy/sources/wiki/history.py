"""A wiki's history, read from the mirror's git objects: versions on a time axis and pages as they were then.

The time axis is the first-parent line of the commit the mirror serves: a pull request lands with its merge commit, and
a version's date is its committer date. A date `YYYY-MM-DD` means the end of that day in the time zone of the process,
the zone the write tools take `updated` from. Every query runs against a fixed commit `head` that the caller read once
from the mirror, never against HEAD: a sync meanwhile does not change the answer.
"""

from __future__ import annotations

import contextlib
import re
from dataclasses import dataclass
from datetime import date, datetime, time

from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.wiki.repo import GitError, WikiMirror, rename_steps

ENTRY_LINES = 60  # diff lines of one history entry, over all its pages
ANSWER_LINES = 600  # diff lines of one answer, over all its entries
MAX_PAGES = 20  # pages named in one entry
MAX_MERGED = 5  # merged commits named in one merge entry
BODY_LINES = 20  # lines of a commit message body

UNAVAILABLE = "the wiki history is unavailable (git failed); try again"

_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_COMMIT = re.compile(r"[0-9a-f]{7,40}")
_PAGE_MODES = {"100644", "100755"}  # regular files; a symlink (120000) or a submodule is no page
_FIRST_PARENT = ("--first-parent", "--diff-merges=first-parent")  # a merge counts with its diff to the first parent
# git reads dates of the years 1970 to 2099 only (`--before=2100-01-01` matches nothing), and a local time needs a year
# in 1 to 9999. The range starts on 1970-01-02 so that its first second lies after the epoch in every time zone.
_FIRST_DAY, _LAST_DAY = date(1970, 1, 2), date(2099, 12, 31)


def parse_when(value: str, name: str, commits: bool = True) -> date | str:
    """`YYYY-MM-DD` -> date; with `commits` also a commit id (7 to 40 hex characters) -> its lower-case hex.
    Anything else is a SourceError naming the parameter `name`."""
    text = value.strip()
    if _DATE.fullmatch(text):
        with contextlib.suppress(ValueError):  # 2026-13-01
            return date.fromisoformat(text)
    if not commits:
        raise SourceError(f"{name} must be a date (YYYY-MM-DD)")
    if _COMMIT.fullmatch(text.lower()):
        return text.lower()
    raise SourceError(f"{name} must be a date (YYYY-MM-DD) or a commit id (7 to 40 hex characters)")


def literal(path: str) -> str:
    """`path` as a git pathspec without magic: `[`, `*`, `?` or a leading `:` in a page name stay plain characters."""
    return f":(literal){path}"


def _git_day(day: date) -> date:
    """`day` moved into the years git reads; no commit lies outside them, so a bound there selects the same commits."""
    return min(max(day, _FIRST_DAY), _LAST_DAY)


def day_start(day: date) -> datetime:
    """The first second of `day` in the time zone of the process, for git (a day outside 1970 to 2099 is clamped)."""
    return datetime.combine(_git_day(day), time.min).astimezone()


def day_end(day: date) -> datetime:
    """The last second of `day` in the time zone of the process, for git (a day outside 1970 to 2099 is clamped; git
    dates are whole seconds)."""
    return datetime.combine(_git_day(day), time(23, 59, 59)).astimezone()


def local_time(when: datetime) -> str:
    """`YYYY-MM-DD HH:MM` in the time zone of the process."""
    return when.astimezone().strftime("%Y-%m-%d %H:%M")


@dataclass(frozen=True)
class Version:
    """A state of the wiki: a commit with its committer date."""

    commit: str  # full id
    date: datetime  # committer date


class WikiHistory:
    """Read-only git queries in the mirror of one wiki. Failures are SourceErrors: git's own text goes to the log only.

    The queries read objects of fixed commits and do not touch the working tree, so they run without the mirror's lock:
    only a fresh clone of the mirror midway can make them fail (then with the generic error)."""

    def __init__(self, mirror: WikiMirror, ignore: list[str]):
        self.mirror = mirror
        self.ignore = ignore  # globs of files that are no pages

    async def resolve(self, head: str, when: date | str) -> Version:
        """The version `when` names in the history of `head`. A date: the last version on the first-parent line up to
        the end of that day. A commit id: that commit if `head` contains it (a commit of a merged pull request
        counts)."""
        if isinstance(when, date):
            found = await self._versions("-1", "--first-parent", f"--before={day_end(when).isoformat()}", head)
            if found:
                return found[0]
            first = (await self._versions("--first-parent", "--max-parents=0", head))[-1].date.astimezone()
            raise SourceError(f"no version on or before {when}: the wiki's first commit is of {first:%Y-%m-%d}")
        missing = f"commit not found in the history of this wiki: {when}"
        verify = ("rev-parse", "--verify", "--quiet", "--end-of-options", f"{when}^{{commit}}")
        commit = (await self._git(*verify, failure=missing)).decode().strip()
        await self._git("merge-base", "--is-ancestor", commit, head, failure=missing)
        return (await self._versions("-1", commit))[0]

    async def blob_id(self, commit: str, path: str) -> str | None:
        """Id of the page `path` in `commit`; None if the path is missing there or no regular file."""
        out = await self._git("ls-tree", "-z", commit, "--", literal(path))
        entry = out.split(b"\t", 1)[0].decode().split()  # "<mode> <type> <id>", [] if missing
        return entry[2] if len(entry) == 3 and entry[0] in _PAGE_MODES else None

    async def page_at(self, commit: str, path: str) -> str | None:
        """Text of the page `path` in `commit`; None if the path is missing there or no regular file (a symlink)."""
        blob = await self.blob_id(commit, path)
        if blob is None:
            return None
        try:
            return (await self._git("cat-file", "blob", blob)).decode("utf-8")
        except UnicodeDecodeError:
            raise SourceError(f"page not readable: {path}") from None

    async def name_at(self, head: str, commit: str, path: str) -> str | None:
        """The name the file `path` of `head` had in `commit`, if it was a page there: renames are followed backwards
        from `head` on the first-parent line (a rename inside a merged pull request counts with the merge)."""
        if await self.blob_id(commit, path) is not None:
            return path
        raw = await self._git(
            "log", *_FIRST_PARENT, "--follow", "-M", "--diff-filter=R", "--name-status", "-z", "--format=",
            f"{commit}..{head}", "--", literal(path),
        )
        name = path
        for old, new in rename_steps(raw):  # newest first
            if new == name:
                name = old
        if name != path and await self.blob_id(commit, name) is not None:
            return name
        return None

    async def first_version(self, head: str, path: str) -> Version | None:
        """The first version on the first-parent line of `head` that added `path` under this name; None if none did."""
        found = await self._versions(*_FIRST_PARENT, "-s", "--diff-filter=A", head, "--", literal(path))
        return found[-1] if found else None

    async def _versions(self, *args: str) -> list[Version]:
        """`git log <args>` as versions, newest first."""
        out = await self._git("log", "--format=%H%x1f%cI", *args)
        rows = (line.split("\x1f") for line in out.decode().splitlines())
        return [Version(commit, datetime.fromisoformat(stamp)) for commit, stamp in rows]

    async def _git(self, *args: str, failure: str = UNAVAILABLE) -> bytes:
        """git in the mirror; a GitError becomes SourceError(failure)."""
        try:
            return await self.mirror.git.run(*args, cwd=self.mirror.directory)
        except GitError:
            raise SourceError(failure) from None
