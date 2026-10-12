"""Git-backed wikis as sources: hybrid search and reads, plus write tools with a write `mode` (spec §9.6)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from typing import Any

from pydantic import ValidationError

from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.config import AppConfig, ConfigError, resolve_secret
from knowledge_proxy.core.source import SmokeResult, SourceError
from knowledge_proxy.sources.wiki.capabilities import WikiTools
from knowledge_proxy.sources.wiki.check import WikiCheck
from knowledge_proxy.sources.wiki.config import SemanticConfig, WikiConfig
from knowledge_proxy.sources.wiki.forge import FORGES, Forge
from knowledge_proxy.sources.wiki.index import SectionIndex
from knowledge_proxy.sources.wiki.page import Page
from knowledge_proxy.sources.wiki.pages import load_pages
from knowledge_proxy.sources.wiki.repo import Git, WikiMirror
from knowledge_proxy.sources.wiki.search import hybrid_search
from knowledge_proxy.sources.wiki.semantic import EmbeddingCache, Semantic, TeiClient
from knowledge_proxy.sources.wiki.write import IDENTITY, WikiWriter

log = logging.getLogger(__name__)

MIN_FILL_INTERVAL = 60.0


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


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
        self.forge = forge  # `kp smoke` checks the token's rights with it
        self._pages: dict[str, Page] = {}
        self._index: SectionIndex | None = None
        self._head: str | None = None  # HEAD that _pages and _index were built from
        self._started = False
        self._task: asyncio.Task | None = None
        self.check = WikiCheck(name, mirror, config.mode)
        self._tools = WikiTools(name, config, mirror, self.refresh, self.check, semantic, writer)

    def capabilities(self) -> list[Capability]:
        return self._tools.capabilities()

    async def refresh(self) -> SectionIndex:
        """Pull if due; rebuild pages and index on a new HEAD; start the wiki check and the embedding fill if needed."""
        await self.mirror.ensure()
        head = self.mirror.head
        if head is None:
            raise SourceError(f"{self.name} is unavailable (no successful sync yet)")
        if self._index is None or head != self._head:
            self._pages = load_pages(self.mirror.directory, self.config.ignore)
            self._index = SectionIndex(self._pages)
            self._head = head
            sections = len(self._index.sections)
            log.info("%s: indexed %d pages (%d sections) at %s", self.name, len(self._pages), sections, head[:10])
            if self.semantic is not None:
                self.semantic.use(self._index)
        if self._started:
            self.check.kick()
            if self.semantic is not None:
                self.semantic.kick(max(self.config.pull_ttl, MIN_FILL_INTERVAL))
        return self._index

    async def start(self) -> None:
        self._started = True
        self._task = asyncio.create_task(self._warm_up())

    async def _warm_up(self) -> None:
        try:
            await self.refresh()
        except Exception as exc:  # tools retry on their own after pull_ttl
            log.warning("%s: warm-up failed: %r", self.name, exc)

    async def stop(self) -> None:
        self._started = False
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        await self.check.stop()
        if self.semantic is not None:
            await self.semantic.stop()

    async def smoke(self) -> SmokeResult:
        started = time.perf_counter()
        try:
            index = await self.refresh()
            hits, notices = await hybrid_search(self.config.smoke_query, 10, index, self.semantic)
        except Exception as exc:
            reason = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
            if self.mirror.error:
                reason += f" ({self.mirror.error})"
            return SmokeResult(self.name, False, reason, _ms(started))
        warnings = []
        if self.mirror.error:
            warnings.append(f"sync failed ({self.mirror.error}); serving the last good state")
        if notices:
            warnings.append("semantic unavailable: TEI or reranker unreachable or failing, search is lexical only")
        if self.forge is not None:
            errors, forge_warnings = await self.forge.check()
            if errors:
                return SmokeResult(self.name, False, "forge: " + "; ".join(errors), _ms(started), warnings)
            warnings += [f"forge: {warning}" for warning in forge_warnings]
        check = await self.check.current()
        if check is not None and check.problem:
            warnings.append(f"check could not run: {check.problem}")
        elif check is not None and check.count("error"):
            errors, others = check.count("error"), check.count("warning")
            warnings.append(f"check: {errors} errors, {others} warnings; list them with {self.name}_check")
        detail = f"search ok ({len(hits)} hits) at {self.mirror.head[:10]}"
        return SmokeResult(self.name, True, detail, _ms(started), warnings)


def build(name: str, section: dict[str, Any], app: AppConfig) -> WikiSource:
    try:
        config = WikiConfig(**section)
    except ValidationError as exc:
        raise ConfigError(f"source {name!r}: {exc}") from None
    try:
        semantic_config = SemanticConfig(**app.semantic) if app.semantic is not None else None
    except ValidationError as exc:
        raise ConfigError(f"[semantic]: {exc}") from None
    rerank_token = None
    if semantic_config is not None and (semantic_config.rerank_token_env or semantic_config.rerank_token_file):
        try:
            rerank_token = resolve_secret(app.semantic, "rerank_token")
        except ConfigError as exc:
            raise ConfigError(f"[semantic]: {exc}") from None
    token = None
    if config.token_env or config.token_file:
        try:
            token = resolve_secret(section, "token")
        except ConfigError as exc:
            raise ConfigError(f"source {name!r}: {exc}") from None
    data = app.data_dir.absolute()
    git = Git(data / "git-home", token)
    mirror = WikiMirror(name, config.repo_url, config.branch, data / "wikis" / name, git, config.pull_ttl)
    semantic = None
    if semantic_config is not None:
        cache = EmbeddingCache(data / "wikis" / f"{name}.embeddings.sqlite")
        semantic = Semantic(semantic_config, TeiClient(semantic_config, rerank_token=rerank_token), cache)
    forge = FORGES[config.forge.type](config.forge.api_url, token) if config.forge is not None else None
    writer = None
    if config.mode != "read":  # writes go through a clone of their own, never the read mirror (spec §9.6)
        clone_dir, clone_git = data / "wikis" / f"{name}.write", Git(data / "git-home", token, identity=IDENTITY)
        clone = WikiMirror(f"{name} (write)", config.repo_url, config.branch, clone_dir, clone_git, 0.0)
        writer = WikiWriter(name, config, clone, mirror, forge)
    return WikiSource(name, config, mirror, semantic, writer, forge)
