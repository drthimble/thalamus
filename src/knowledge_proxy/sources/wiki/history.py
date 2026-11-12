"""A wiki's history, read from the mirror's git objects: versions on a time axis and pages as they were then.

The time axis is the first-parent line of the commit the mirror serves: a pull request lands with its merge commit, and
a version's date is its committer date. A date `YYYY-MM-DD` means the end of that day in the time zone of the process,
the zone the write tools take `updated` from. Every query runs against a fixed commit `head` that the caller read once
from the mirror, never against HEAD: a sync meanwhile does not change the answer.
"""

from __future__ import annotations

import contextlib
import re
from dataclasses import dataclass, replace
from datetime import date, datetime, time
from typing import NamedTuple

from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.wiki.pages import is_ignored
from knowledge_proxy.sources.wiki.repo import GitError, WikiMirror, rename_steps

ENTRY_LINES = 60  # diff lines of one history entry, over all its pages
ANSWER_LINES = 600  # diff lines of one answer, over all its entries
MAX_PAGES = 20  # pages named in one entry
MAX_MERGED = 5  # merged commits named in one merge entry
BODY_LINES = 20  # lines of a commit message body

UNAVAILABLE = "the wiki history is unavailable (git failed); try again"
SLOW = "the history search took too long; narrow it with since"

_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_COMMIT = re.compile(r"[0-9a-f]{7,40}")
_PAGE_MODES = {"100644", "100755"}  # regular files; a symlink (120000) or a submodule is no page
_FIRST_PARENT = ("--first-parent", "--diff-merges=first-parent")  # a merge counts with its diff to the first parent
# A commit's diff to its first parent (to the empty tree for a root commit), renames detected.
_SHOW_DIFF = ("show", "--diff-merges=first-parent", "-M", "--format=")
_META = "%H%x1f%cI%x1f%an%x1f%P%x1f%s%x1f%(trailers:key=Client,valueonly,separator=%x2C)%x1f%b"
_MERGED = "%H%x1f%an%x1f%s%x1f%(trailers:key=Client,valueonly,separator=%x2C)"
_LABELS = {"A": "created", "D": "deleted"}  # any other change of a page's content: modified
OFF_MAIN_LINE = "until must be a commit on the wiki's main line (the commit of an entry, not a merged one)"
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


_ERE_SPECIAL = set("\\.[()*+?{|^$")  # `]` and `}` are plain characters in an extended regex
_CAPITALS = {"ß": "ẞ"}  # a capital that is not `upper()` (ß.upper() is "SS")


def _case_forms(char: str) -> list[str]:
    """The forms a character of a search text matches in: an ASCII character itself (git's `-i` and re.ASCII fold its
    case), another its one-letter lower and upper case, itself (titlecase ǅ) and a capital of its own (ß, ẞ), never an
    ASCII letter (dotless ı stays ı)."""
    if char.isascii():
        return [char]
    forms = (char.lower(), char.upper(), char, _CAPITALS.get(char, ""))
    return list(dict.fromkeys(form for form in forms if len(form) == 1 and not form.isascii()))


def pickaxe_args(text: str) -> tuple[str, ...]:
    """git arguments that find `text` as a fixed text in any case. git's `-i` folds ASCII letters only (and in the
    Alpine container a UTF-8 locale does not help), so a text with other letters becomes an escaped extended regex in
    which each such letter is an alternation of its forms, e.g. `(ä|Ä)`: independent of the regex library's Unicode
    support. Each is one argv element, never read as an option."""
    if text.isascii():
        return "-i", f"-S{text}"
    parts = []
    for char in text:
        forms = _case_forms(char)
        if len(forms) > 1:
            parts.append("(" + "|".join(forms) + ")")
        else:
            parts.append("\\" + char if char in _ERE_SPECIAL else char)
    return "-i", "--pickaxe-regex", "-S" + "".join(parts)


def text_pattern(text: str) -> re.Pattern[str]:
    """`text` as pickaxe_args lets git find it, for Python: the hunk lines that hold it (not `casefold`, which would
    also match "Masse" for "Maße")."""
    parts = (_case_forms(char) for char in text)
    alternatives = ("(?:" + "|".join(forms) + ")" if len(forms) > 1 else re.escape(forms[0]) for forms in parts)
    return re.compile("".join(alternatives), re.IGNORECASE | re.ASCII)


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


def cut(lines: list[str], limit: int, commit: str) -> list[str]:
    """At most `limit` of `lines`, then a line naming the rest and the version that holds it whole."""
    if len(lines) <= limit:
        return lines
    return [*lines[:limit], f"… {len(lines) - limit} more lines; read the version with at={commit[:10]}"]


def cap_pages(labels: list[str]) -> list[str]:
    """At most MAX_PAGES of `labels`, then a line counting the rest."""
    if len(labels) <= MAX_PAGES:
        return labels
    return [*labels[:MAX_PAGES], f"… and {len(labels) - MAX_PAGES} more pages"]


def spend(entries: list[Entry], budget: int | None = None) -> list[Entry]:
    """`entries` within a budget of diff lines (default ANSWER_LINES, read now): an entry that crosses the budget is
    still given whole, the entries after it lose their diff (`omitted`)."""
    left = ANSWER_LINES if budget is None else budget
    spent = []
    for entry in entries:
        if left <= 0:
            entry = replace(entry, diff=[], omitted=True)
        left -= len(entry.diff)
        spent.append(entry)
    return spent


@dataclass(frozen=True)
class Version:
    """A state of the wiki: a commit with its committer date."""

    commit: str  # full id
    date: datetime  # committer date


@dataclass(frozen=True)
class Entry:
    """A commit of the first-parent line with what it changed: its pages and their diff to the first parent."""

    commit: str  # full id
    date: datetime  # committer date
    author: str
    subject: str
    body: str  # without `Client:` lines, at most BODY_LINES lines
    client: str  # the `Client` trailer, "" without one
    merged: list[str]  # of a merge: "<id> <author>: <subject>[ (Client: x)]", newest first, at most MAX_MERGED
    # "<path> (created|modified|deleted)", "<new> (renamed|copied from <old>)" or "<path> (text added|removed|changed)"
    pages: list[str]
    diff: list[str]  # per page "=== <label>" and its hunk lines (-U1), cut to ENTRY_LINES over all pages
    omitted: bool = False  # the diff was left out for the answer's budget


class Log(NamedTuple):
    """Entries of the history, newest first."""

    entries: list[Entry]
    more: bool  # there are older entries: the next call takes until=<commit of the last entry>
    # with a path, on the last page: the version that created the page while an earlier page had its name
    created_again: Version | None = None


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
            found = await self._last_version(head, when)
            if found is not None:
                return found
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

    async def page_log(self, head: str, path: str, since: date | None, until: date | str | None, limit: int) -> Log:
        """The changes of a page on the first-parent line of `head`, newest first: at most `limit` entries, and whether
        there are more. `path` is the page's name at `head` or, for a deleted page, its last name; renames are followed
        backwards, and the page's creation (or a copy git sees) ends its history: `created_again` names a creation
        after which git followed an earlier page of the same name. `since` and `until` are days (both included);
        `until` as a full commit id of the first-parent line lists only the entries older than that commit."""
        found, again = await self._life(head, path, since, until, f"-n{limit + 1}")
        entries = []
        for commit, status, old, new in found[:limit]:
            if status in ("R", "C"):
                label = f"{new} ({'renamed' if status == 'R' else 'copied'} from {old})"
            else:
                label = f"{new} ({_LABELS.get(status, 'modified')})"
            hunks = await self._hunks(commit, *_paths(status, old, new))
            entries.append(await self._entry(commit, [label], cut([f"=== {label}", *hunks], ENTRY_LINES, commit)))
        return Log(entries, len(found) > limit, again)

    async def text_log(
        self, head: str, text: str, path: str | None, since: date | None, until: date | str | None, limit: int
    ) -> Log:
        """The commits on the first-parent line of `head` that change how often `text` occurs (a fixed text, in any
        case), newest first: at most `limit` entries, and whether there are more. Searched are the pages outside
        `ignore`; with `path` only that page, in its own life as page_log follows it (`created_again` as there).
        `since` and `until` as there."""
        pickaxe = pickaxe_args(text)
        again = None
        if path is None:
            start = await self._start(head, until)
            if start is None:
                return Log([], False)
            candidates = [(commit, ("*.md",)) for commit in await self._pickaxe(pickaxe, since, start, "*.md")]
        else:
            life, again = await self._life(head, path, since, until)
            if not life:
                return Log([], False)
            own = {commit: tuple(map(literal, _paths(status, old, new))) for commit, status, old, new in life}
            found = await self._pickaxe(pickaxe, since, life[0][0], *sorted(set().union(*own.values())))
            # a hit outside the page's life, or of another page under one of its names, drops out here or below
            candidates = [(commit, own[commit]) for commit in found if commit in own]
        ignore = self.ignore if path is None else []  # a page named by `path` counts even if it is ignored
        pattern = text_pattern(text)
        entries: list[Entry] = []
        for commit, pathspec in candidates:
            if len(entries) == limit:
                return Log(entries, True)  # `again` waits for the last page, as in page_log
            entry = await self._text_entry(commit, pickaxe, pattern, pathspec, ignore)
            if entry is not None:
                entries.append(entry)
        return Log(entries, False, again)

    async def _life(
        self, head: str, path: str, since: date | None, until: date | str | None, *limits: str
    ) -> tuple[list[tuple[str, str, str, str]], Version | None]:
        """The changes of the page `path` (as in page_log) from `until` back, newest first: (commit, status letter, old
        path, new path) from the follow log. Its creation, or a copy git sees, is the last: older commits git follows
        there belong to another page (or another life). Second: the version of that creation if git followed past it
        into an earlier page of the same name, else None (also when the page was created under another name: a call
        with `until` for `path` would not find that earlier page)."""
        start = await self._start(head, until)
        if start is None:
            return [], None
        name = path
        if start != head:  # the page may have had another name then; a page deleted before `start` keeps its last name
            name = await self.name_at(head, start, path) or path
        # `--until` would drop the newer commits before `--follow` sees their renames: the log starts at `start` instead
        out = await self._git(
            "log", *_FIRST_PARENT, "--follow", "-M", "--name-status", "-z", "--format=%H", *limits, *_since(since),
            start, "--", literal(name),
        )
        found = _follow_log(out)
        end = next((i for i, change in enumerate(found) if change[1] in ("A", "C")), len(found) - 1)
        if end + 1 < len(found) and found[end][1] == "A" and found[end][3] == name:
            return found[: end + 1], (await self._versions("-1", found[end][0]))[0]
        return found[: end + 1], None

    async def _pickaxe(self, pickaxe: tuple[str, ...], since: date | None, start: str, *pathspec: str) -> list[str]:
        """The commits on the first-parent line from `start` back whose diff to the first parent (renames detected)
        changes how often the text occurs in `pathspec`, newest first."""
        out = await self._git(
            "log", *_FIRST_PARENT, "-M", "-s", *pickaxe, "--format=%H", *_since(since), start, "--", *pathspec,
            slow=SLOW,
        )
        return out.decode().split()

    async def _text_entry(
        self,
        commit: str,
        pickaxe: tuple[str, ...],
        pattern: re.Pattern[str],
        pathspec: tuple[str, ...],
        ignore: list[str],
    ) -> Entry | None:
        """The entry of `commit` for its pages in `pathspec` (outside the globs `ignore`) where the count of the text
        changes, sorted by path; None if there is none. `pattern` is the text as text_pattern finds it."""
        out = await self._git(*_SHOW_DIFF, *pickaxe, "--name-status", "-z", commit, "--", *pathspec)
        changes = sorted((c for c in _name_status(out) if not is_ignored(c[2], ignore)), key=lambda c: c[2])
        if not changes:
            return None
        labels, diff = [], []
        for status, old, new in changes[:MAX_PAGES]:  # the pages beyond are only counted
            kind, hunks = _text_hunks(await self._hunks(commit, *_paths(status, old, new)), pattern)
            labels.append(f"{new} (text {kind})")
            diff += [f"=== {labels[-1]}", *hunks]
        rest = [new for _, _, new in changes[MAX_PAGES:]]
        return await self._entry(commit, cap_pages(labels + rest), cut(diff, ENTRY_LINES, commit))

    async def _start(self, head: str, until: date | str | None) -> str | None:
        """Where a log up to `until` starts: `head`, the last version up to the end of the day `until`, or the first
        parent of the commit `until`; None if there is none. A commit `until` off the first-parent line is a
        SourceError."""
        if until is None:
            return head
        if isinstance(until, date):
            version = await self._last_version(head, until)
            return version.commit if version else None
        return await self._main_line_parent(head, until)

    async def _main_line_parent(self, head: str, commit: str) -> str | None:
        """The first parent of `commit` (full id), None for a root commit; SourceError(OFF_MAIN_LINE) unless `commit` is
        on the first-parent line of `head` (a commit of a merged pull request is not)."""
        parents = (await self._git("log", "-1", "--format=%P", commit)).decode().split()
        # the first-parent line of `head` down to the parents of `commit`: it holds `commit` if it is on that line
        line = (await self._git("rev-list", "--first-parent", head, "--not", *parents)).decode().split()
        if commit not in line:
            raise SourceError(OFF_MAIN_LINE)
        return parents[0] if parents else None

    async def _last_version(self, head: str, day: date) -> Version | None:
        """The last version on the first-parent line of `head` up to the end of `day`; None if there is none."""
        found = await self._versions("-1", "--first-parent", f"--before={day_end(day).isoformat()}", head)
        return found[0] if found else None

    async def _hunks(self, commit: str, *paths: str) -> list[str]:
        """The hunk lines of `commit`'s diff to its first parent for `paths` (-U1): no file headers, no `\\ No newline`
        notes."""
        raw = await self._git(*_SHOW_DIFF, "-U1", commit, "--", *map(literal, paths))
        lines, inside = [], False
        for line in raw.decode("utf-8", "replace").split("\n"):
            if line.startswith("diff --git "):
                inside = False
            elif line.startswith("@@"):
                inside = True
                lines.append(line)
            elif inside and line[:1] in ("+", "-", " "):
                lines.append(line)
        return lines

    async def _entry(self, commit: str, pages: list[str], diff: list[str]) -> Entry:
        """The entry of `commit` with these pages and diff, plus its date, author, message and merged commits."""
        out = (await self._git("show", "-s", f"--format={_META}", commit)).decode("utf-8", "replace")
        full, stamp, author, parents, subject, client, body = out.split("\x1f", 6)
        merged = await self._merged(full, parents.split())
        when = datetime.fromisoformat(stamp)
        return Entry(full, when, author, subject, _body(body), client.strip(), merged, pages, diff)

    async def _merged(self, commit: str, parents: list[str]) -> list[str]:
        """What the merge `commit` brings to the first-parent line, newest first, at most MAX_MERGED and then a count of
        the rest: "<id> <author>: <subject>[ (Client: x)]". [] for a commit with fewer than two parents."""
        if len(parents) < 2:
            return []
        out = await self._git("log", "-z", "--no-merges", f"--format={_MERGED}", f"{parents[0]}..{commit}")
        merged = []
        for record in filter(None, out.decode("utf-8", "replace").split("\0")):
            full, author, subject, client = (part.strip() for part in record.split("\x1f", 3))
            merged.append(f"{full[:10]} {author}: {subject}" + (f" (Client: {client})" if client else ""))
        if len(merged) > MAX_MERGED:
            merged[MAX_MERGED:] = [f"… and {len(merged) - MAX_MERGED} more"]
        return merged

    async def _versions(self, *args: str) -> list[Version]:
        """`git log <args>` as versions, newest first."""
        out = await self._git("log", "--format=%H%x1f%cI", *args)
        rows = (line.split("\x1f") for line in out.decode().splitlines())
        return [Version(commit, datetime.fromisoformat(stamp)) for commit, stamp in rows]

    async def _git(self, *args: str, failure: str = UNAVAILABLE, slow: str | None = None) -> bytes:
        """git in the mirror; a GitError becomes SourceError(failure), a timeout SourceError(slow) if that is given."""
        try:
            return await self.mirror.git.run(*args, cwd=self.mirror.directory)
        except GitError as exc:
            raise SourceError(slow if slow and "timed out" in str(exc) else failure) from None


def _follow_log(raw: bytes) -> list[tuple[str, str, str, str]]:
    """Output of `log --follow --name-status -z --format=%H` -> [(commit, status letter, old path, new path)], newest
    first; the paths are equal unless renamed or copied. Each commit carries the one change of the followed file:
    `<id>\\0\\n<status>\\0<path>[\\0<new path>]\\0`."""
    tokens = raw.decode("utf-8", "replace").split("\0")
    found, i = [], 0
    while i + 2 < len(tokens):
        commit, status = tokens[i].strip(), tokens[i + 1].strip()[:1]
        if status in ("R", "C"):  # R094 old new
            found.append((commit, status, tokens[i + 2], tokens[i + 3]))
            i += 4
        else:
            found.append((commit, status, tokens[i + 2], tokens[i + 2]))
            i += 3
    return found


def _name_status(raw: bytes) -> list[tuple[str, str, str]]:
    """Output of `--name-status -z --format=` for one commit -> [(status letter, old path, new path)]; the paths are
    equal unless renamed or copied."""
    tokens = raw.decode("utf-8", "replace").split("\0")
    found, i = [], 0
    while i + 1 < len(tokens):
        status = tokens[i].strip()[:1]
        if status in ("R", "C"):  # R094 old new
            found.append((status, tokens[i + 1], tokens[i + 2]))
            i += 3
        else:
            found.append((status, tokens[i + 1], tokens[i + 1]))
            i += 2
    return found


def _paths(status: str, old: str, new: str) -> tuple[str, ...]:
    """The paths of a page's change for its diff: both names of a rename, else the page's (a copy's source is another
    page)."""
    return (old, new) if status == "R" else (new,)


def _since(since: date | None) -> list[str]:
    """git's bound for the commits from the start of the day `since` on."""
    return [f"--since={day_start(since).isoformat()}"] if since else []


def _text_hunks(lines: list[str], pattern: re.Pattern[str]) -> tuple[str, list[str]]:
    """From a page's hunk lines (`_hunks`): whether the text (`pattern`, from text_pattern) was added, removed or
    changed there, by the number of `+` and `-` lines that hold it, and only the hunks with such a line."""

    def holds(line: str) -> bool:
        return line[0] in "+-" and pattern.search(line[1:]) is not None

    hunks: list[list[str]] = []
    for line in lines:  # each hunk starts with its `@@` line
        if line.startswith("@@"):
            hunks.append([])
        hunks[-1].append(line)
    kept = [line for hunk in hunks if any(map(holds, hunk)) for line in hunk]
    signs = [line[0] for line in kept if holds(line)]
    added, removed = signs.count("+"), signs.count("-")
    return "added" if added > removed else "removed" if removed > added else "changed", kept


def _body(text: str) -> str:
    """A commit message body without its `Client:` lines (the trailer is a field of its own), at most BODY_LINES
    lines: the last one then counts the rest."""
    kept = "\n".join(line for line in text.split("\n") if not line.lower().startswith("client:"))
    lines = kept.strip().split("\n")
    if len(lines) > BODY_LINES:
        lines[BODY_LINES - 1 :] = [f"… {len(lines) - BODY_LINES + 1} more lines"]
    return "\n".join(lines)
