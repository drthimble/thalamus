"""memory_search_all (spec §11a): one search over every source the client may read, reranked together.

Knows the sources only through the `Searchable` protocol. Not a source itself: no trust of its own, no smoke.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import re
import time
from dataclasses import dataclass, replace
from typing import Annotated, Protocol, runtime_checkable

from pydantic import Field

from thalamus.core.access import CALL_MAX_TRUST, GRANT, within_grant
from thalamus.core.capability import Capability
from thalamus.core.config import AppConfig, PositiveDuration, StrictModel, coded_error, parse_section
from thalamus.core.envelope import Envelope, Item, Notice, Trust
from thalamus.core.guard import Guard
from thalamus.core.messages import message
from thalamus.core.privacy import exc_info
from thalamus.core.semantic import SemanticError, TeiClient, semantic_client
from thalamus.core.source import Source, SourceError, elapsed_ms

log = logging.getLogger(__name__)

NAME = "memory"  # tool memory_search_all: no source may carry this name
TOOL = f"{NAME}_search_all"
MIN_QUERY = 3
MAX_TITLE = 100  # characters of a hit's title put before each of its windows as context
MIN_WORD = 4  # characters of a query word that counts when a long hit chooses its windows
UNAVAILABLE = "reranker unavailable; hits in trust order, alternating between sources"
# The purpose while [search_all] sets none; hand-curated, a config's own purpose replaces it.
DEFAULT_PURPOSE = (
    "When it is unclear which source knows the answer: one search across all memory sources you may read, hits "
    "reranked together, each with source, trust and date. If a question clearly fits one source's purpose (the "
    "user's books, explicitly long-term memory, a hard current fact), use that source's tools directly. Follow up "
    "on hits with the source tools."
)


@runtime_checkable
class Searchable(Protocol):
    """A source taking part in memory_search_all: a bounded list of candidates with their full text, in the
    source's own order, with the source's warnings and `stale` as its tools return them."""

    name: str
    trust: Trust

    async def search_hits(self, query: str) -> Envelope: ...


class SearchAllConfig(StrictModel):
    """The optional `[search_all]` section."""

    purpose: str = Field(DEFAULT_PURPOSE, min_length=1)
    timeout: PositiveDuration = 20.0
    rerank_timeout: PositiveDuration = 15.0
    rerank_texts: int = Field(64, ge=1, le=256)
    source_min_score: float | None = None


def windows(text: str, size: int) -> list[str]:
    """`text` in pieces of at most `size` characters, each cut at the last whitespace before the limit if any."""
    pieces = []
    rest = text.strip()
    while rest:
        if len(rest) <= size:
            pieces.append(rest)
            break
        cut = max(rest.rfind(c, 0, size + 1) for c in " \n\t")
        cut = cut if cut > 0 else size
        pieces.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    return pieces


def fit(counts: list[int], limit: int) -> list[int]:
    """Windows kept per hit, at most `limit` in all (if every hit keeps one): the longest lose windows first."""
    kept = list(counts)
    while sum(kept) > limit:
        longest = max(range(len(kept)), key=kept.__getitem__)
        if kept[longest] <= 1:
            break
        kept[longest] -= 1
    return kept


def query_words(query: str) -> set[str]:
    """The distinct lowercase words of the query with at least MIN_WORD characters (shorter ones are mostly function
    words)."""
    return {word for word in re.findall(r"\w+", query.lower()) if len(word) >= MIN_WORD}


def best_windows(pieces: list[str], count: int, words: set[str]) -> list[int]:
    """The indices of the `count` best windows, best first. A query word is in a window if it occurs in its lowercased
    text, also inside a compound; it counts as many points as the hit has windows without it, so a word in every
    window counts nothing ("port" in most windows of a page does not outweigh "litellm" in one). On a tie the earlier
    window wins, so without any query word these are the first windows."""
    low = [piece.lower() for piece in pieces]
    held = {word: sum(word in text for text in low) for word in words}
    found = [sum(len(pieces) - held[word] for word in words if word in text) for text in low]
    return sorted(range(len(pieces)), key=lambda w: (-found[w], w))[:count]


def interleave[T](groups: list[list[T]]) -> list[T]:
    """One of each group in turn, in group order."""
    return [x for row in itertools.zip_longest(*groups) for x in row if x is not None]


@dataclass
class _Hit:
    item: Item  # its source's effective trust and `meta.source` already set
    source: str  # the name of its source
    prefix: str  # the title as context before each window
    pieces: list[str]  # the windows of its content


def _blank(item: Item) -> bool:
    """Neither a title nor text: nothing to show and nothing for the reranker (some reject an empty document)."""
    return not ((item.title or "").strip() or item.content.strip())


def _admitted(hit: _Hit) -> bool:
    """Whether the call sees the hit: its effective trust within the call's `max_trust` (CALL_MAX_TRUST) and its
    source's limit in the caller's rights (a curated wiki also holds pages of lower trust)."""
    return within_grant(hit.source, hit.item.trust)


def _shown(hit: _Hit, window: int, score: float | None) -> Item:
    last = len(hit.pieces) - 1
    content = ("…" if window else "") + hit.pieces[window] + ("…" if window < last else "")
    meta = hit.item.meta if score is None else {**hit.item.meta, "score": round(score, 2)}
    return replace(hit.item, content=content, meta=meta)


def _retrieve(task: asyncio.Task) -> None:
    """A cancelled search may still fail while it cleans up, and one that failed before the caller was cancelled is
    never looked at: fetch the exception so asyncio does not log it."""
    if not task.cancelled():
        task.exception()


class SearchAll:
    def __init__(
        self,
        config: SearchAllConfig,
        sources: list[Searchable],
        tei: TeiClient,
    ):
        self.config = config
        self.purpose = config.purpose
        self.sources = sorted(sources, key=lambda s: s.trust.rank)  # stable: config order within a rank
        self.tei = tei
        # Like a source's: once a newer state has its own memory_search_all, this one closes when its searches end.
        self.guard = Guard(NAME)

    async def close(self) -> None:
        await self.tei.close()

    def _chosen(self, max_trust: int) -> list[Searchable]:
        grant = GRANT.get()  # the interface sets it per call, like CLIENT
        if grant is None:
            raise SourceError(f"{TOOL} needs a client identity")
        chosen = [s for s in self.sources if s.name in grant.read and s.trust.rank <= max_trust]
        if not chosen:
            raise SourceError("no sources to search (check max_trust and your rights)")
        return chosen

    def _hit(self, name: str, envelope: Envelope, item: Item) -> _Hit:
        trust, reason = envelope.effective(item)
        if trust is None:  # only what a source's tool says itself has none, and that is no hit
            raise ValueError(f"{name}: a hit without trust")
        size = self.tei.config.rerank_max_chars
        title = (item.title or "").strip()[: min(MAX_TITLE, size // 4)]
        prefix = f"{title}\n" if title else ""
        # `source` last: the source's own name is the label fetch_result filters a job's hits by
        shown = replace(item, trust=trust, trust_reason=reason, meta={**item.meta, "source": name})
        return _Hit(shown, name, prefix, windows(item.content, size - len(prefix)) or [""])

    async def _ask(
        self, sources: list[Searchable], query: str
    ) -> tuple[list[list[_Hit]], list[Notice], bool, list[str]]:
        """Fan-out: every source in parallel, at most `timeout`; the rest is cancelled without waiting for it.
        Returns the hits per answering source that the call may see (`_admitted`), the warnings, `stale` and the log
        report. A source that cuts its hits to a limit leaves out what the call may not see first (CALL_MAX_TRUST)."""
        times: dict[str, int] = {}

        async def timed(source: Searchable) -> tuple[Envelope, list[_Hit]]:
            # the conversion belongs to the source's task: hits that cannot be converted fail this source alone
            started = time.perf_counter()
            try:
                envelope = await source.search_hits(query)
                items = [item for item in envelope.items if not _blank(item)]
                hits = [self._hit(source.name, envelope, item) for item in items]
                return envelope, [hit for hit in hits if _admitted(hit)]
            finally:
                times[source.name] = elapsed_ms(started)

        tasks = [asyncio.create_task(timed(source)) for source in sources]
        try:
            await asyncio.wait(tasks, timeout=self.config.timeout)
        finally:
            for task in tasks:
                task.cancel()  # no effect on a finished one
                task.add_done_callback(_retrieve)  # runs for a finished one too
        groups, warnings, stale, report = [], [], False, []
        for source, task in zip(sources, tasks):
            name = source.name
            if not task.done() or task.cancelled():
                warnings.append(Notice("source_timeout", f"{name}: no answer within {self.config.timeout:g} s", name))
                report.append(f"{name} timeout")
                continue
            if (exc := task.exception()) is not None:
                if isinstance(exc, SourceError):  # its text is meant for clients
                    message = f"{name}: {exc}"
                else:  # masked like an unexpected tool error; the details go to the log
                    log.warning("%s: source %s failed: %s", TOOL, name, type(exc).__name__, exc_info=exc_info(exc))
                    message = f"{name}: failed"
                warnings.append(Notice("source_failed", message, name))
                report.append(f"{name} failed")
                continue
            envelope, hits = task.result()
            stale = stale or envelope.stale
            warnings += [Notice(w.code, f"{name}: {w.message}", name) for w in envelope.warnings]
            groups.append(hits)
            report.append(f"{name} {times[name]} ms {len(hits)} hits")
        return groups, warnings, stale, report

    def _visible(
        self, hits: list[_Hit], ranked: list[int], best: dict[int, tuple[float, int]], limit: int
    ) -> list[int]:
        """The `limit` best hits. With `source_min_score`, every source that answered but has none among them gets
        its best hit in if that scores enough: it replaces the lowest result of a source with at least two (sources in
        trust order); if there is none, the limit wins. Sorted by score."""
        result, floor = ranked[:limit], self.config.source_min_score
        if floor is None:
            return result
        for source in self.sources:
            names = [hits[i].source for i in result]
            if source.name in names:
                continue
            first = next((i for i in ranked if hits[i].source == source.name), None)
            if first is None or best[first][0] < floor:
                continue
            several = [i for i in result if names.count(hits[i].source) > 1]
            if not several:
                break
            # an inserted hit is alone in its source, so `several` holds only the first results, in score order
            result.remove(several[-1])
            result.append(first)
        return sorted(result, key=lambda i: -best[i][0])

    async def search(self, query: str, limit: int = 10, max_trust: int = 4) -> Envelope:
        async with self.guard.use():
            return await self._search(query, limit, max_trust)

    async def _search(self, query: str, limit: int, max_trust: int) -> Envelope:
        if len(query.strip()) < MIN_QUERY:
            raise SourceError(f"query too short: at least {MIN_QUERY} characters")
        chosen = self._chosen(max_trust)
        token = CALL_MAX_TRUST.set(max_trust)  # the source tasks inherit it
        try:
            groups, warnings, stale, report = await self._ask(chosen, query)
        finally:
            CALL_MAX_TRUST.reset(token)
        hits = interleave(groups)[: self.config.rerank_texts]  # the fallback order
        kept = fit([len(hit.pieces) for hit in hits], self.config.rerank_texts)
        words = query_words(query)
        chosen = [best_windows(hit.pieces, count, words) for hit, count in zip(hits, kept)]  # per hit, best first
        spans = [(i, w) for i, picked in enumerate(chosen) for w in picked]
        items: list[Item] = []
        if spans:
            started = time.perf_counter()
            try:
                scores = await self.tei.rerank(
                    query[: self.tei.config.rerank_max_chars],
                    [hits[i].prefix + hits[i].pieces[w] for i, w in spans],
                    self.config.rerank_timeout,
                )
            except SemanticError:
                report.append(f"rerank {len(spans)} texts failed after {elapsed_ms(started)} ms")
                warnings.append(Notice("semantic_unavailable", UNAVAILABLE))
                items = [_shown(hit, picked[0], None) for hit, picked in zip(hits[:limit], chosen)]
            else:
                report.append(f"rerank {len(spans)} texts {elapsed_ms(started)} ms")
                best: dict[int, tuple[float, int]] = {}
                for (i, w), score in zip(spans, scores):
                    if i not in best or score > best[i][0]:
                        best[i] = (score, w)
                ranked = sorted(best, key=lambda i: -best[i][0])
                items = [_shown(hits[i], best[i][1], best[i][0]) for i in self._visible(hits, ranked, best, limit)]
        log.info("%s: %s", TOOL, "; ".join(report))
        return Envelope(source=TOOL, trust=None, items=items, warnings=warnings, stale=stale)

    def capability(self) -> Capability:
        cfg = self.config

        async def search_all(
            query: str,
            limit: Annotated[int, Field(ge=1, le=30)] = 10,
            max_trust: Annotated[int, Field(ge=1, le=5)] = 4,
        ) -> Envelope:
            return await self.search(query, limit, max_trust)

        return Capability(
            TOOL,
            "Searches every memory source you may read at once and reranks all hits together (can take up to "
            f"{int(cfg.timeout + cfg.rerank_timeout)} s). Each hit names its source and trust and shows its "
            "best-matching passage; score is the reranker's relevance (higher is more relevant). Dates keep their "
            "source's meaning: updated (a wiki page's last review, a memory observation's last revision), date "
            "(when a memory happened or was mentioned), until (when a memory's period ended), mentioned (when a "
            "memory dated by its event was said), indexed (when a document was ingested); text passages have "
            "none. synthesized marks "
            "summaries an LLM wrote. max_trust (1-5, default 4) leaves out hits of less trustworthy levels; "
            "5 includes external sources. Sources that fail or time out are named in warnings.",
            "",  # no scope: every principal that may read a source gets it, over exactly those sources (§5.5)
            search_all,
            timeout=cfg.timeout + cfg.rerank_timeout + 5,
        )


def build_search_all(app: AppConfig, sources: list[Source]) -> SearchAll | None:
    """memory_search_all over the sources that implement `Searchable`; None without `[search_all]`."""
    if app.search_all is None:
        return None
    config = parse_section(SearchAllConfig, app.search_all, "[search_all]")
    if app.semantic is None:
        raise coded_error(message("config.search_all_needs_semantic"))
    if any(source.name == NAME for source in sources):
        raise coded_error(message("config.search_all_name", name=NAME, tool=TOOL))
    searchable = [source for source in sources if isinstance(source, Searchable)]
    return SearchAll(config, searchable, semantic_client(app.semantic, app.path.parent))
