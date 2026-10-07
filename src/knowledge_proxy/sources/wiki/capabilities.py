"""Facade tools of one wiki: <name>_search, <name>_read, <name>_list. Tool texts live here."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Annotated, Any
from urllib.parse import quote

from pydantic import Field

from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.envelope import Envelope, Item, Notice, Trust
from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.wiki.config import WikiConfig
from knowledge_proxy.sources.wiki.index import SectionIndex
from knowledge_proxy.sources.wiki.page import Page, parse_page
from knowledge_proxy.sources.wiki.repo import FETCH_TIMEOUT, WikiMirror, follow_rename
from knowledge_proxy.sources.wiki.search import hybrid_search, snippet
from knowledge_proxy.sources.wiki.semantic import Semantic

SYNC_FAILED = "wiki sync failed; serving the last good state"


def page_path(path: str) -> str:
    """Client path -> repo-relative POSIX path of a .md file; SourceError for anything else."""
    rel = PurePosixPath(path.strip().lstrip("/"))
    if "\0" in path or ".." in rel.parts or ".git" in rel.parts or rel.suffix != ".md":
        raise SourceError(f"invalid page path: {path[:200]!r} (expected a .md path inside the wiki)")
    return rel.as_posix()


def _scalars(frontmatter: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in frontmatter.items() if isinstance(v, (str, int, float, bool))}


def _trust(page: Page) -> dict[str, Any]:
    """Item trust fields: a draft page is downgraded to unverified, any other keeps the source trust."""
    return {"trust": Trust.UNVERIFIED, "trust_reason": "draft"} if page.status == "draft" else {}


class WikiTools:
    def __init__(
        self,
        name: str,
        config: WikiConfig,
        mirror: WikiMirror,
        refresh: Callable[[], Awaitable[SectionIndex]],
        semantic: Semantic | None,
    ):
        self.name = name
        self.config = config
        self.mirror = mirror
        self.refresh = refresh  # pulls if due and returns the index of the current HEAD
        self.semantic = semantic

    def _url(self, path: str) -> str:
        return f"{self.config.web_url.rstrip('/')}/{quote(path)}"

    def _envelope(self, items: list[Item], notices: list[Notice] | None = None) -> Envelope:
        stale = self.mirror.error is not None
        warnings = ([Notice("sync_failed", SYNC_FAILED)] if stale else []) + (notices or [])
        as_of = self.mirror.last_sync or datetime.now(timezone.utc)
        return Envelope(
            source=self.name, trust=self.config.trust, items=items, warnings=warnings, stale=stale, as_of=as_of
        )

    def _item(self, page: Page, content: str, meta: dict[str, Any], head: str | None = None) -> Item:
        meta = {**meta, "commit": (head or self.mirror.head or "")[:10]}
        return Item(
            ref=page.path,
            title=page.title,
            content=content,
            url=self._url(page.path),
            meta={k: v for k, v in meta.items() if v not in (None, "", {})},
            **_trust(page),
        )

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

    async def search(self, query: str, limit: int) -> Envelope:
        index = await self.refresh()
        head = self.mirror.head  # the HEAD of `index`: refresh() returns it without another await in between
        hits, notices = await hybrid_search(query, limit, index, self.semantic)  # TEI awaits: a refresh may run
        items = [
            self._item(
                hit.page,
                snippet(hit.section.text, query),
                {
                    "type": hit.page.type,
                    "status": hit.page.status if hit.page.status != "stable" else None,
                    "updated": hit.page.updated,
                    "section": hit.section.heading,
                },
                head,
            )
            for hit in hits
        ]
        return self._envelope(items, notices)

    async def read(self, path: str) -> Envelope:
        rel = page_path(path)
        await self.refresh()
        notices = []
        file = self._file(rel)
        if file is None:
            target = follow_rename(rel, await self.mirror.renames(), lambda p: self._file(p) is not None)
            if target is None:
                raise SourceError(f"page not found: {rel[:200]}")
            notices.append(Notice("moved", f"{rel} → {target}"))
            rel, file = target, self._file(target)
        try:
            page = parse_page(rel, file.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            raise SourceError(f"page not readable: {rel}") from None
        meta = {**_scalars(page.frontmatter), "updated": page.updated, "facts": page.facts}
        return self._envelope([self._item(page, page.body, meta)], notices)

    async def list_pages(self, prefix: str) -> Envelope:
        index = await self.refresh()
        start = prefix.strip().lstrip("/")
        items = [
            Item(
                ref=path, title=page.title, content="", meta={"type": page.type} if page.type else {}, **_trust(page)
            )
            for path, page in sorted(index.pages.items())
            if path.startswith(start)
        ]
        return self._envelope(items)

    def capabilities(self) -> list[Capability]:
        n = self.name
        tei = self.semantic.config if self.semantic is not None else None

        async def search(query: str, limit: Annotated[int, Field(ge=1, le=50)] = 10) -> Envelope:
            return await self.search(query, limit)

        async def read(path: str) -> Envelope:
            return await self.read(path)

        async def list_pages(prefix: str = "") -> Envelope:
            return await self.list_pages(prefix)

        how = "lexical (trigram, finds parts of words)" + (" and semantic, reranked" if tei else "")
        return [
            Capability(
                f"{n}_search",
                f"Search the wiki pages ({how}). Returns one hit per page: path, title, the best-matching "
                f"section as snippet, URL, and type/status/updated when known. Read the full page with {n}_read.",
                f"{n}:read",
                search,
                timeout=FETCH_TIMEOUT + (2 * tei.query_timeout if tei else 0) + 5,
            ),
            Capability(
                f"{n}_read",
                f"Full page by path (from {n}_search or {n}_list): text without front matter, front matter "
                "fields, structured facts (meta.facts), commit, URL. Old paths of moved pages are followed "
                "(warning 'moved').",
                f"{n}:read",
                read,
                timeout=FETCH_TIMEOUT + 15 + 5,
            ),
            Capability(
                f"{n}_list",
                f"Compact list of all pages (path, title, type), optionally only below a path prefix such as "
                f"'garden/'. For browsing; to find content use {n}_search.",
                f"{n}:read",
                list_pages,
                timeout=FETCH_TIMEOUT + 5,
            ),
        ]
