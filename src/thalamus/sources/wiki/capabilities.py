"""Facade tools of one wiki: <name>_search, <name>_read, <name>_list, <name>_check, <name>_history and, with a token,
<name>_write. Tool texts live here."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime
from pathlib import Path, PurePosixPath
from typing import Annotated, Any
from urllib.parse import quote

from pydantic import Field

from thalamus.core.access import within_grant
from thalamus.core.capability import Capability
from thalamus.core.envelope import Envelope, Item, Notice, Trust
from thalamus.core.source import SourceError
from thalamus.sources.wiki.authors import delivered, effective_trust
from thalamus.sources.wiki.check import WikiCheck
from thalamus.sources.wiki.config import WikiConfig, fix_hint
from thalamus.sources.wiki.history import Entry, Version, WikiHistory, local_time, parse_when, spend
from thalamus.sources.wiki.index import SectionIndex
from thalamus.sources.wiki.page import Page
from thalamus.sources.wiki.pages import has_hidden_characters, page_path, parse_authored
from thalamus.sources.wiki.repo import CLONE_TIMEOUT, FETCH_TIMEOUT, WikiMirror, follow_rename, last_name
from thalamus.sources.wiki.schema import MAX_REPORT, SCHEMA_FILE, SEVERITIES, issue_lines
from thalamus.sources.wiki.search import hybrid_search, snippet
from thalamus.sources.wiki.semantic import Semantic
from thalamus.sources.wiki.write import MAX_LINE, Change, WikiWriter

SYNC_FAILED = "wiki sync failed; serving the last good state"
HIDDEN = "{path} is not readable at your max_trust"  # a page whose trust is beyond the caller's limit
SEARCH_ALL_LIMIT = 10  # memory_search_all (spec §11a): hits like the default of <wiki>_search
# A first write clones; then fetch, push and a fetch after a rejected push, with room to spare.
WRITE_TIMEOUT = CLONE_TIMEOUT + 6 * FETCH_TIMEOUT
CHANGES_HELP = (
    "`changes` is applied in order; each item is one of: {op: 'put', path, content} creates or replaces a whole "
    "page; {op: 'edit', path, old, new} replaces text `old` that must occur exactly once; {op: 'move', path, to} "
    "renames a page; {op: 'delete', path}. "
)


LIST_FIELDS = ("status", "sources", "description")  # front matter fields <name>_list shows after author and updated
MAX_DESCRIPTION = 200  # characters of a description in <name>_list


def list_meta(page: Page) -> dict[str, str]:
    """The meta of a page in <name>_list: author, updated, status, sources and description when set to a text or a
    number, all as strings (lists, tables and true/false are left out); a long description is cut to MAX_DESCRIPTION
    characters."""
    values: dict[str, Any] = {"author": page.author, "updated": page.updated}
    values |= {key: page.frontmatter.get(key) for key in LIST_FIELDS}
    shown = {key: value for key, value in values.items() if isinstance(value, (str, int, float))}
    meta = {key: " ".join(str(value).split()) for key, value in shown.items() if not isinstance(value, bool)}
    meta = {key: value for key, value in meta.items() if value}
    if len(meta.get("description", "")) > MAX_DESCRIPTION:
        meta["description"] = meta["description"][: MAX_DESCRIPTION - 1] + "…"
    return meta


def _read_meta(page: Page) -> dict[str, Any]:
    """The meta of a page in <name>_read: its scalar front matter fields, author, updated and facts."""
    scalars = {k: v for k, v in page.frontmatter.items() if isinstance(v, (str, int, float, bool))}
    return {**scalars, "author": page.author, "updated": page.updated, "facts": page.facts}


def _history_args(
    path: str, text: str, since: str, until: str
) -> tuple[str | None, str, date | None, date | str | None]:
    """The checked arguments of <name>_history: the page path (None without one), the text ("" without one), `since`
    as a date and `until` as a date or a commit id (None if not given)."""
    needle = text.strip()
    if not path.strip() and not needle:
        raise SourceError("give path, text or both")
    rel = page_path(path) if path.strip() else None
    bad_text = not 3 <= len(needle) <= 200 or has_hidden_characters(needle)  # control characters break lines
    if needle and bad_text:
        raise SourceError("text must be one line of 3 to 200 characters")
    first = parse_when(since, "since", commits=False) if since.strip() else None
    last = parse_when(until, "until") if until.strip() else None
    return rel, needle, first, last


class WikiTools:
    def __init__(
        self,
        name: str,
        config: WikiConfig,
        mirror: WikiMirror,
        refresh: Callable[[], Awaitable[SectionIndex]],
        check: WikiCheck,
        semantic: Semantic | None,
        writer: WikiWriter | None = None,
    ):
        self.name = name
        self.config = config
        self.mirror = mirror
        self.refresh = refresh  # pulls if due and returns the index of the current HEAD
        self.check = check  # its notice joins search, read and list answers of a HEAD with errors
        self.semantic = semantic
        self.history_reader = WikiHistory(mirror, config.ignore)
        self.writer = writer  # set exactly when the config has a token

    def _url(self, path: str) -> str:
        return f"{self.config.page_url.rstrip('/')}/{quote(path)}"

    def _envelope(self, items: list[Item], notices: list[Notice] | None = None) -> Envelope:
        stale = self.mirror.error is not None
        warnings = ([Notice("sync_failed", SYNC_FAILED)] if stale else []) + (notices or [])
        as_of = self.mirror.last_sync or datetime.now(UTC)
        # no trust of the wiki's: each page carries its own (authors.delivered), a report or a commit none
        return Envelope(source=self.name, trust=None, items=items, warnings=warnings, stale=stale, as_of=as_of)

    def _item(
        self, page: Page, content: str, meta: dict[str, Any], head: str | None = None, url: bool = True
    ) -> Item:
        meta = {**meta, "commit": (head or self.mirror.head or "")[:10]}
        return Item(
            ref=page.path,
            title=page.title,
            content=content,
            url=self._url(page.path) if url else None,
            meta={k: v for k, v in meta.items() if v not in (None, "", {})},
            **delivered(self.config.trust, page),
        )

    def _readable(self, page: Page) -> bool:
        """Whether the running call may see `page`: its effective trust (the wiki's, downgraded by the page) is within
        the caller's limit for this wiki. Internal calls see every page."""
        return within_grant(self.name, effective_trust(self.config.trust, page))

    def _file(self, rel: str) -> Path | None:
        """The page file inside the clone; None if missing, unresolvable, or if a symlink leads outside or into .git."""
        try:
            root = self.mirror.directory.resolve()
            file = (root / rel).resolve()
            if not file.is_relative_to(root) or not file.is_file():
                return None
        except (OSError, ValueError):  # name or path too long, lone surrogate: the page does not exist
            return None
        inner = PurePosixPath(file.relative_to(root).as_posix())
        return None if ".git" in inner.parts or inner.suffix != ".md" else file

    async def search(self, query: str, limit: int, whole: bool = False) -> Envelope:
        """`whole`: each hit with its whole best section instead of a snippet (memory_search_all, spec §11a)."""
        index = await self.refresh()
        head = self.mirror.head  # the HEAD of `index`: refresh() returns it without another await in between
        # TEI awaits: a refresh may run; pages the caller may not see take no place among the `limit` hits
        hits, notices = await hybrid_search(query, limit, index, self.semantic, self._readable)
        items = [
            self._item(
                hit.page,
                hit.section.text.strip() if whole else snippet(hit.section.text, query),
                {
                    "author": hit.page.author,
                    "status": hit.page.status if hit.page.status != "stable" else None,
                    "updated": hit.page.updated,
                    "section": hit.section.heading,
                },
                head,
            )
            for hit in hits
        ]
        return self._envelope(items, [*notices, *self.check.notices(head)])

    async def search_hits(self, query: str) -> Envelope:
        return await self.search(query, SEARCH_ALL_LIMIT, whole=True)

    async def read(self, path: str, at: str = "") -> Envelope:
        rel = page_path(path)
        when = parse_when(at, "at") if at.strip() else None
        spine = (await self.refresh()).spine  # of `head`, which the history below works on
        if when is None:
            return await self._read_current(rel)
        head = self.mirror.head or ""
        version = await self.history_reader.resolve(head, when)
        if version.commit == head:
            return await self._read_current(rel)
        return await self._read_at(rel, head, version, spine)

    async def _read_current(self, rel: str) -> Envelope:
        asked, notices = rel, []
        if self._file(rel) is None:
            target, _ = await self._moved(rel)
            if target is None:
                raise SourceError(f"page not found: {rel[:200]}")
            notices.append(Notice("moved", f"{rel} → {target}"))
            rel = target
        # The spine rule and the file of one HEAD: no await from this refresh to the read. A pull during an await
        # above (another call's) must not pair the new file with the old settings, e.g. once `pages` turned true.
        spine = (await self.refresh()).spine
        file = self._file(rel)
        if file is None:  # gone with that pull
            raise SourceError(f"page not found: {rel[:200]}")
        try:
            page = parse_authored(rel, file.read_text(encoding="utf-8"), spine)
        except (OSError, UnicodeDecodeError):
            raise SourceError(f"page not readable: {rel}") from None
        if not self._readable(page):
            raise SourceError(HIDDEN.format(path=asked))
        notices += self.check.notices(self.mirror.head)
        # the whole text, with front matter: as an edit sees it
        return self._envelope([self._item(page, page.text, _read_meta(page))], notices)

    async def _read_at(self, rel: str, head: str, version: Version, spine: bool) -> Envelope:
        """The page `rel` of `head` as it was in `version`, an older commit; its author assumed by `spine`, the settings
        of `head` (a fixed file without `author` in an old commit counts as Spine's if `pages = true` now, whatever the
        settings said then). Text and rule come from git objects, never the working tree: a pull meanwhile does not
        mix them."""
        history = self.history_reader
        commit = version.commit
        stamp = local_time(version.date)
        gone = await history.blob_id(head, rel) is None
        target, last = await self._moved(rel) if gone else (None, None)
        name = await history.name_at(head, commit, rel)
        if name is None and (target or last):
            name = await history.name_at(head, commit, target or last)
        elif name == rel and (target or last) and await history.name_at(head, commit, target or last) != rel:
            target = last = None  # `rel` named another page then, one that reused the name and is gone now
        if name is None:
            message = f"page did not exist at {stamp} ({commit[:10]}): {rel[:200]}"
            first = await history.first_version(head, rel)
            if first is not None and first.date > version.date:
                message += f"; its first version is of {local_time(first.date)}"
            raise SourceError(message)
        text = await history.page_at(commit, name)
        if text is None:  # name_at saw a page there
            raise SourceError(f"page not readable: {name}")
        page = parse_authored(name, text, spine)
        if not self._readable(page):  # by its `author` then, a fixed file without one by today's settings
            raise SourceError(HIDDEN.format(path=rel))
        notices = [Notice("moved", f"{rel} → {name} (at {commit[:10]})")] if name != rel else []
        if gone and target is None:
            state = f"the page no longer exists (last at {last})" if last else "the page no longer exists at this path"
        else:
            now = await history.blob_id(head, target or rel)
            verdict = "is the same" if now == await history.blob_id(commit, name) else "differs"
            state = f"the current page is at {target} and {verdict}" if target else f"the current page {verdict}"
        what = f"version of {stamp} (commit {commit[:10]}), not the current page; {state}"
        notices.append(Notice("historical", what))
        meta = {**_read_meta(page), "version_date": stamp}
        return self._envelope([self._item(page, page.text, meta, commit, url=False)], notices)

    async def _moved(self, rel: str) -> tuple[str | None, str | None]:
        """For a path no page has at HEAD: the page it was renamed to that exists now, else None; and, without such a
        page, the last name of a page renamed and later deleted, else None."""
        renames = await self.mirror.renames()
        target = follow_rename(rel, renames, lambda p: self._file(p) is not None)
        return target, None if target else last_name(rel, renames)

    async def history(self, path: str, text: str, since: str, until: str, limit: int) -> Envelope:
        """The changes of a page, or the commits that added or removed a text, newest first (spec §5, §6). Entries
        that show a page the caller may not see are left out (`_entry_readable`); the history of such a page is
        refused.
        They are left out after git's `limit`: a limited client may get fewer entries than `limit` (or none) while the
        warning 'more' still pages on."""
        rel, needle, first, last = _history_args(path, text, since, until)
        asked = rel
        index = await self.refresh()
        head = self.mirror.head or ""
        if isinstance(last, str):  # the log takes the full id of a commit on the main line
            last = (await self.history_reader.resolve(head, last)).commit
        notices = []
        if rel is not None and await self.history_reader.blob_id(head, rel) is None:
            # a page renamed and later deleted goes on under its last name; a deleted page never renamed keeps its name
            current, last_known = await self._moved(rel)
            target = current or last_known
            if target is not None:
                notices.append(Notice("moved", f"{rel} → {target}"))
                rel = target
        if rel is not None and (page := index.pages.get(rel)) is not None and not self._readable(page):
            raise SourceError(HIDDEN.format(path=asked))
        if needle:
            log = await self.history_reader.text_log(head, needle, rel, first, last, limit)
        else:
            log = await self.history_reader.page_log(head, rel or "", first, last, limit)
        # `newer` stays the entry before in the whole log: until its commit, limit=1 returns exactly this entry
        kept = [
            (entry, newer)
            for entry, newer in zip(log.entries, [None, *log.entries], strict=False)
            if await self._entry_readable(index, entry)
        ]
        spent = spend([entry for entry, _ in kept])
        items = [self._history_item(entry, newer) for entry, (_, newer) in zip(spent, kept, strict=True)]
        if log.more:
            notices.append(Notice("more", f"more entries: call again with until={log.entries[-1].commit[:10]}"))
        if log.created_again is not None:
            again, when = log.created_again.commit[:10], local_time(log.created_again.date)
            what = f"{rel} was created again in {again} ({when}); an earlier page had this name: "
            notices.append(Notice("earlier_page", what + f"call again with until={again}"))
        if not items:
            what = f"no change of {rel}"
            if needle:
                what = f"no commit added or removed '{needle}'" + (f" in {rel}" if rel else "")
            for name, value in (("since", since), ("until", until)):
                what += f" {name} {value.strip()}" if value.strip() else ""  # as given: a date or a short commit
            notices.append(Notice("nothing_found", what))
        return self._envelope(items, notices)

    async def _entry_readable(self, index: SectionIndex, entry: Entry) -> bool:
        """Whether the caller may see every page whose diff `entry` shows: each path is judged as it is now (if it
        exists) and as the entry's versions have it (`_readable_then`); either one hides the entry."""
        if within_grant(self.name, Trust.EXTERNAL):  # sees every page: no git call needed
            return True
        for path in entry.shown:
            now = index.pages.get(path)
            if now is not None and not self._readable(now):
                return False
            if not await self._readable_then(entry.commit, path, index.spine):
                return False
        return True

    async def _readable_then(self, commit: str, path: str, spine: bool) -> bool:
        """Whether the caller may see the page `path` both in `commit` and in its first parent, where it exists: a diff
        shows both sides (a page a human adopted from Spine shows Spine's text as removed lines; a page deleted and
        later created again under its path is judged by its own versions). False if neither has it, or if one is no
        UTF-8 text (its author is unknown)."""
        found = False
        for version in (commit, f"{commit}^"):
            try:
                blob = await self.history_reader.blob_id(version, path)
            except SourceError:  # a root commit has no parent
                continue
            if blob is None:
                continue
            try:
                text = await self.history_reader.blob_text(blob, path)
            except SourceError:
                return False
            if not self._readable(parse_authored(path, text, spine)):
                return False
            found = True
        return found

    def _history_item(self, entry: Entry, newer: Entry | None) -> Item:
        """`newer`: the entry before this one in the log; until its commit, limit=1 returns exactly this entry."""
        n, short = self.name, entry.commit[:10]
        if entry.omitted:
            bounds = f"until={newer.commit[:10]} and limit=1" if newer else "limit=1"
            diff = (
                f"(diff left out: the answer is full. For this entry with its diff, call {n}_history again with the "
                f"same arguments but {bounds}; for a whole page as it was then, {n}_read with at={short})"
            )
        else:
            diff = "\n".join(entry.diff)
        merged = "merged:\n" + "\n".join("- " + m for m in entry.merged) if entry.merged else ""
        meta = {
            "date": local_time(entry.date), "author": entry.author, "client": entry.client,
            "pages": "; ".join(entry.pages),
        }
        return Item(
            ref=short,
            title=entry.subject,
            content="\n\n".join(part for part in (entry.body, merged, diff) if part),
            meta={k: v for k, v in meta.items() if v},
        )

    async def list_pages(self, prefix: str, author: str = "") -> Envelope:
        """`author`: only pages of exactly this author (trimmed, case-sensitive), or of every author starting with it
        when it ends with a colon ("agent:", "spine:"); empty: all."""
        index = await self.refresh()
        start = prefix.strip().lstrip("/")
        wanted = author.strip()

        def chosen(page: Page) -> bool:
            if not self._readable(page):
                return False
            if not wanted:
                return True
            if wanted.endswith(":"):
                return (page.author or "").startswith(wanted)
            return page.author == wanted

        items = [
            Item(ref=path, title=page.title, content="", meta=list_meta(page), **delivered(self.config.trust, page))
            for path, page in sorted(index.pages.items())
            if path.startswith(start) and chosen(page)
        ]
        return self._envelope(items, self.check.notices(self.mirror.head))

    async def report(self) -> Envelope:
        """All validator findings of the wiki at the current HEAD, errors first (spec §9.7)."""
        await self.refresh()
        result = await self.check.current()
        if result is None:  # refresh() has raised already if there is no HEAD
            raise SourceError(f"{self.name} is unavailable (no successful sync yet)")
        head = result.head[:10]
        if result.problem:  # with the findings that did not need the schema (SETTINGS)
            lines = [f"the wiki check could not run: {result.problem}", *issue_lines(result.issues, bullet="- ")]
            raise SourceError("\n".join(lines))
        if not result.schema and not result.issues:
            content = f"This wiki has no {SCHEMA_FILE}: there is nothing to check."
            return self._envelope([Item(ref=head, title="Wiki check", content=content, meta={"commit": head})])
        counts = {"errors": result.count("error"), "warnings": result.count("warning"), "hints": result.count("info")}
        headline = f"Wiki check at {head}: " + ", ".join(f"{count} {name}" for name, count in counts.items()) + "."
        if not result.schema:  # only the settings are checked
            headline += f" This wiki has no {SCHEMA_FILE}, so its pages are not checked."
        ordered = sorted(result.issues, key=lambda issue: SEVERITIES[issue.severity])  # stable: path order kept
        content = "\n".join([headline, *issue_lines(ordered, bullet="- ")])
        return self._envelope([Item(ref=head, title="Wiki check", content=content, meta={"commit": head, **counts})])

    def capabilities(self) -> list[Capability]:
        n = self.name
        tei = self.semantic.config if self.semantic is not None else None

        async def search(query: str, limit: Annotated[int, Field(ge=1, le=50)] = 10) -> Envelope:
            return await self.search(query, limit)

        async def read(path: str, at: str = "") -> Envelope:
            return await self.read(path, at)

        async def list_pages(prefix: str = "", author: str = "") -> Envelope:
            return await self.list_pages(prefix, author)

        async def check() -> Envelope:
            return await self.report()

        async def history(
            path: str = "",
            text: str = "",
            since: str = "",
            until: str = "",
            limit: Annotated[int, Field(ge=1, le=50)] = 10,
        ) -> Envelope:
            return await self.history(path, text, since, until, limit)

        how = "lexical (trigram, finds parts of words)" + (" and semantic, reranked" if tei else "")
        entry = f"Overview first: read the wiki's INDEX.md or README.md with {n}_read, if it has one. "
        fix = f"Findings: {fix_hint(n)}."
        tools = [
            Capability(
                f"{n}_search",
                entry
                + f"Search the wiki pages ({how}). Returns one hit per page: path, title, the best-matching "
                f"section as snippet, URL, and author/status/updated when known. Read the full page with {n}_read.",
                f"{n}:read",
                search,
                timeout=FETCH_TIMEOUT + (2 * tei.query_timeout if tei else 0) + 5,
            ),
            Capability(
                f"{n}_read",
                f"Full page by path (from {n}_search or {n}_list): the whole file including its front matter, the "
                "scalar front matter fields, structured facts (meta.facts), commit, URL. Old paths of moved pages are "
                "followed (warning 'moved'). `at` (a date YYYY-MM-DD or a commit id) returns the page as it was "
                "then, marked with the warning 'historical' (dates and times in the server's time zone); use it only "
                f"when the user asks about an earlier state or when {n}_history shows a commit whose whole version "
                "you need.",
                f"{n}:read",
                read,
                timeout=FETCH_TIMEOUT + 15 + 5,
            ),
            Capability(
                f"{n}_list",
                entry
                + "Compact list of all pages: path, title and, when the page has them, author, updated, status, "
                "sources (number of source chats) and description. Optionally only below a path prefix such as "
                "'garden/' and only by one `author`: a person's name, 'spine' (topic pages), or a prefix ending in "
                "':' such as 'spine:' (chat files) or 'agent:' (agent pages). Use it to see which pages exist and how "
                f"recent they are; to find content use {n}_search.",
                f"{n}:read",
                list_pages,
                timeout=FETCH_TIMEOUT + 5,
            ),
            Capability(
                f"{n}_check",
                "Check the whole wiki with its validator against its wiki-schema.toml, and its _meta/wiki.toml "
                "(SETTINGS): all errors, warnings and hints "
                f"at the current commit, errors first, at most {MAX_REPORT} findings, then '… and N more'. "
                f"While the wiki has errors, answers of {n}_search, {n}_read and {n}_list carry the warning "
                f"'wiki_issues'. {fix}",
                f"{n}:read",
                check,
                timeout=FETCH_TIMEOUT + 30,  # a sync, then one validator run (about 1 s for 3,700 pages)
            ),
            Capability(
                f"{n}_history",
                "Changes of the wiki over time, newest first, on the branch as changes landed (a merged pull request "
                "counts at its merge). With `path`: the changes of that page (date, author, commit message, `Client` "
                "of agent writes, merged commits, the changed lines). With `text`: the commits that added or removed "
                "this text (case-insensitive, fixed text), on all pages or only on `path`. `since`/`until` are dates "
                "(YYYY-MM-DD) in the server's time zone, as are the times shown; `until` also takes a commit to page "
                "on (see the warning 'more'). Use this only when the user asks about an earlier state or about "
                "something no longer in the wiki: read the current page first and, if it keeps its own change log, "
                "that log; the history also shows changes the log does not mention. Commit messages vary in quality: "
                "if the reason for a change is not clear from them, tell the user so instead of guessing. The whole "
                f"version at a commit: {n}_read with `at`.",
                f"{n}:read",
                history,
                timeout=FETCH_TIMEOUT + 45,
            ),
        ]
        if self.writer is not None:
            tools.append(self._write_capability())
        return tools

    def _write_capability(self) -> Capability:
        n, writer = self.name, self.writer
        text = (
            "Write directly to the wiki: one commit per call, no review. Agents write agent pages only: create new "
            "pages, or change, move and delete pages whose `author` starts with 'agent:'; touching any other page (a "
            "person's, or Spine's) refuses the whole call, and so does every call while the wiki's _meta/wiki.toml "
            "lacks a valid maintainer or agents = true: tell the user then. On every page whose text a put or edit "
            "changes, `author` becomes agent:<you> and `updated` today: leave both as they are. "
            + CHANGES_HELP
            + f"Read the pages first ({n}_read) and pass that read's meta.commit as `base`: the call fails if a "
            "touched page changed since. Front matter like the wiki's other agent pages (see SCHEMA.md if present). "
            "The wiki validator runs before the push and reports all findings at once. `message`: the commit message, "
            f"one line of at most {MAX_LINE} characters. At most {self.config.max_changes} changes per call, "
            f"{self.config.max_page_kb} KB per written page. A timeout does not stop a write: it finishes in the "
            "background, so read the pages before calling again. Returns the commit."
        )

        async def write(
            message: str,
            changes: Annotated[list[Change], Field(min_length=1)],
            base: str = "",
        ) -> Envelope:
            return await writer.write(message, changes, base)

        return Capability(f"{n}_write", text, f"{n}:write", write, timeout=WRITE_TIMEOUT)
