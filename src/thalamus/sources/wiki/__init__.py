"""Git-backed wikis as sources: hybrid search and reads, plus a write tool for agent pages with a token (spec §9.6)."""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import Any

from thalamus.core.capability import Capability
from thalamus.core.config import AppConfig, optional_secret, parse_section
from thalamus.core.envelope import Envelope, Trust
from thalamus.core.privacy import detail
from thalamus.core.semantic import semantic_client
from thalamus.core.source import SmokeResult, SourceError, SourceStatus, cancel, describe, elapsed_ms
from thalamus.forges import FORGES, Forge
from thalamus.sources.wiki.authors import effective_trust
from thalamus.sources.wiki.capabilities import WikiTools
from thalamus.sources.wiki.check import WikiCheck
from thalamus.sources.wiki.config import WikiConfig
from thalamus.sources.wiki.index import SectionIndex
from thalamus.sources.wiki.page import Page
from thalamus.sources.wiki.pages import is_ignored, load_pages, parse_authored, spine_files
from thalamus.sources.wiki.repo import Git, WikiMirror
from thalamus.sources.wiki.schema.rules import INDEX_NAMES
from thalamus.sources.wiki.search import hybrid_search
from thalamus.sources.wiki.semantic import EmbeddingCache, Semantic
from thalamus.sources.wiki.settings import why_not
from thalamus.sources.wiki.write import IDENTITY, WikiWriter

log = logging.getLogger(__name__)
MIN_FILL_INTERVAL = 60.0


class WikiSource:
    def __init__(
        self,
        name: str,
        config: WikiConfig,
        mirror: WikiMirror,
        semantic: Semantic | None = None,
        writer: WikiWriter | None = None,
        forge: Forge | None = None,
    ):
        self.name = name
        self.config = config
        self.trust = config.trust
        self.purpose = config.purpose
        self.mirror = mirror
        self.semantic = semantic
        self.writer = writer
        self.forge = forge  # `thalamus smoke` checks the token's rights with it
        self._index: SectionIndex | None = None
        self._head: str | None = None  # HEAD that _index was built from
        self._building: asyncio.Task | None = None  # the running build of a new index
        self._started = False
        self._task: asyncio.Task | None = None
        self._warm_error: str | None = None  # why the warm-up failed, until a refresh() works
        self.check = WikiCheck(name, mirror)
        self._tools = WikiTools(name, config, mirror, self.refresh, self.check, semantic, writer)

    def capabilities(self) -> list[Capability]:
        return self._tools.capabilities()

    @property
    def entry_page(self) -> str | None:
        """The page an agent starts with (the instructions' suggested order): INDEX.md at the wiki's root, else
        README.md there, as of the last loaded index; before that, as of the clone on disk (an earlier run's), so a
        client that connects during the warm-up gets it too. None without either."""
        page = self._entry()
        return None if page is None else page.path

    @property
    def entry_trust(self) -> Trust | None:
        """The trust `entry_page` is read with (the wiki's, downgraded by the page's author): a client whose max_trust
        is below it gets no hint to read it. None without an entry page."""
        page = self._entry()
        return None if page is None else effective_trust(self.trust, page)

    def _entry(self) -> Page | None:
        if self._index is not None:
            return next((self._index.pages[name] for name in INDEX_NAMES if name in self._index.pages), None)
        root = self.mirror.directory
        for name in INDEX_NAMES:
            file = root / name
            if is_ignored(name, self.config.ignore) or not file.is_file():
                continue
            try:
                text = file.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                text = ""  # its author unknown: a human's, as everywhere
            return parse_authored(name, text, spine_files(root))
        return None

    async def search_hits(self, query: str) -> Envelope:
        return await self._tools.search_hits(query)

    async def refresh(self) -> SectionIndex:
        """Pull if due; rebuild pages and index on a new HEAD; start the wiki check and the embedding fill if needed.

        The index returned is the one of `mirror.head`: nothing is awaited between comparing the two and the return,
        so a caller that reads `mirror.head` before its next await has a pair."""
        await self.mirror.ensure()
        while self._index is None or self.mirror.head != self._head:  # again if a pull came between build and here
            if self.mirror.head is None:
                raise SourceError(f"{self.name} is unavailable (no successful sync yet)")
            if self._building is None or self._building.done():
                self._building = asyncio.create_task(self._rebuild())
                # Read a failure also if every caller gave up, else asyncio logs it; the next call tries again.
                self._building.add_done_callback(lambda task: task.cancelled() or task.exception())
            # All callers wait for the one build, and it is not theirs to cancel: the worker thread cannot be stopped,
            # and its index is good for the next call.
            await asyncio.shield(self._building)
        if self._started:
            self.check.kick()
            if self.semantic is not None:
                self.semantic.kick(max(self.config.pull_ttl, MIN_FILL_INTERVAL))
        self._warm_error = None
        return self._index

    async def _rebuild(self) -> None:
        """Pages and index of the current HEAD, built in a worker thread (seconds for thousands of pages) under the
        mirror's lock, so no sync changes the files meanwhile. If it fails, the old index stays and the next call
        tries again."""
        built = await self.mirror.examine(self._load)
        if built is None:
            return
        self._index, self._head = built
        pages, sections = len(self._index.pages), len(self._index.sections)
        log.info("%s: indexed %d pages (%d sections) at %s", self.name, pages, sections, self._head[:10])
        if self.semantic is not None:
            self.semantic.use(self._index)

    def _load(self, root: Path, head: str) -> tuple[SectionIndex, str]:
        """Runs in a worker thread under the mirror lock."""
        spine = spine_files(root)
        return SectionIndex(load_pages(root, self.config.ignore, spine), spine), head

    async def start(self) -> None:
        self._started = True
        self._task = asyncio.create_task(self._warm_up())

    async def _warm_up(self) -> None:
        try:
            await self.refresh()
        except Exception as exc:  # tools retry on their own after pull_ttl
            log.warning("%s: warm-up failed: %s: %s", self.name, type(exc).__name__, detail(exc))
            # a SourceError's text is meant for clients; any other message may hold a value
            self._warm_error = str(exc) if isinstance(exc, SourceError) else type(exc).__name__

    async def status(self) -> SourceStatus:
        """Warming while the warm-up runs; then an error if it failed or the last finished wiki check found errors;
        else ready. Each with the progress of the background embedding while it is not through. Starts and waits for
        nothing: a stopped instance must not touch its folder again (a successor may use it), and a page render must
        not wait for a validator run."""
        embedding = self.semantic.progress() if self.semantic is not None else None
        if self._task is not None and not self._task.done():
            return SourceStatus("warming", embedding=embedding)
        if self._warm_error is not None:
            return SourceStatus("error", self._warm_error, embedding=embedding)
        check = self.check.result
        if check is not None and check.problem:
            return SourceStatus("error", f"check could not run: {check.problem}", embedding=embedding)
        if check is not None and check.count("error"):
            return SourceStatus("error", f"check: {check.count('error')} errors", embedding=embedding)
        return SourceStatus("ready", embedding=embedding)

    async def stop(self) -> None:
        """Cancel the background work, then wait for what is not the caller's to cancel (syncs and writes run to their
        end, see WikiMirror.ensure, and so does a running index build): a successor may start in the same folder right
        after. A call still under way may start a build later; it only reads the folder."""
        self._started = False
        await cancel(self._task)
        self._task = None
        await self.check.stop()
        if self.semantic is not None:
            await self.semantic.stop()
        if self.writer is not None:  # first: a write may make the read mirror due, never sync it
            await self.writer.idle()
        await self.mirror.idle()  # a running index build holds the mirror's lock as well

    async def smoke(self) -> SmokeResult:
        started = time.perf_counter()
        try:
            index = await self.refresh()
            hits, notices = await hybrid_search(self.config.smoke_query, 10, index, self.semantic)
        except Exception as exc:
            reason = describe(exc)
            if self.mirror.error:
                reason += f" ({self.mirror.error})"
            return SmokeResult(self.name, False, reason, elapsed_ms(started))
        warnings = []
        if self.mirror.error:
            warnings.append(f"sync failed ({self.mirror.error}); serving the last good state")
        if notices:
            warnings.append("semantic unavailable: TEI or reranker unreachable or failing, search is lexical only")
        if self.forge is not None:  # the token's rights concern writing only: the reads above decide `ok`
            errors, forge_warnings = await self.forge.check()
            if why_not(self.mirror.directory) is None:  # else no agent writes anyway: a read-only token is fine
                warnings += [f"forge: {error}; {self.name}_write will fail" for error in errors]
            warnings += [f"forge: {warning}" for warning in forge_warnings]
        check = await self.check.current()
        if check is not None and check.problem:
            warnings.append(f"check could not run: {check.problem}")
        elif check is not None and check.count("error"):
            errors, others = check.count("error"), check.count("warning")
            warnings.append(f"check: {errors} errors, {others} warnings; list them with {self.name}_check")
        summary = f"search ok ({len(hits)} hits) at {self.mirror.head[:10]}"
        return SmokeResult(self.name, True, summary, elapsed_ms(started), warnings)


def build(name: str, section: dict[str, Any], app: AppConfig) -> WikiSource:
    where = f"source {name!r}"
    config = parse_section(WikiConfig, section, where)
    tei = semantic_client(app.semantic, app.path.parent) if app.semantic is not None else None
    token = optional_secret(section, "token", where)
    data = app.data_dir.absolute()
    git = Git(data / "git-home", token)
    mirror = WikiMirror(name, config.repo_url, config.branch, data / "wikis" / name, git, config.pull_ttl)
    semantic = None
    if tei is not None:
        semantic = Semantic(tei, EmbeddingCache(data / "wikis" / f"{name}.embeddings.sqlite"))
    forge, writer = None, None
    if config.token_env or config.token_file:  # a token: a writer; whether agents may write, the wiki says
        forge = FORGES[config.forge.type](config.forge.api_url, token)  # `thalamus smoke` checks the token's rights
        # writes go through a clone of their own, never the read mirror (spec §9.6)
        clone_dir, clone_git = data / "wikis" / f"{name}.write", Git(data / "git-home", token, identity=IDENTITY)
        clone = WikiMirror(f"{name} (write)", config.repo_url, config.branch, clone_dir, clone_git, 0.0)
        writer = WikiWriter(name, config, clone, mirror)
    return WikiSource(name, config, mirror, semantic, writer, forge)
