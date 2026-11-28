"""Facade tools for LightRAG. Tool texts live here; the source purpose comes from the config."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from pydantic import Field

from thalamus.core.capability import Capability
from thalamus.core.envelope import Envelope, Item, Notice
from thalamus.core.privacy import detail
from thalamus.core.source import SourceError, one_line
from thalamus.sources.lightrag.config import LightRagConfig
from thalamus.sources.lightrag.upstream import LightRagUpstream

log = logging.getLogger(__name__)

SEARCH, ASK, DOCUMENTS = "POST /query/data", "POST /query", "POST /documents/paginated"  # upstream operations
# Upstream operation -> facade tool suffixes that depend on it (drift check and `thalamus upstream accept` pin these).
USED_BY: dict[str, tuple[str, ...]] = {SEARCH: ("search",), ASK: ("ask",), DOCUMENTS: ("documents",)}

Mode = Literal["local", "global", "hybrid", "naive", "mix"]  # no "bypass": it only relays to the LLM
SEP = "<SEP>"  # LightRAG's separator inside merged graph values
MIN_QUERY = 3  # LightRAG refuses shorter queries
CHARS_PER_TOKEN = 4  # Thalamus's own size cap of a search result: 4 characters of content per token
PAGE_SIZE = 200  # LightRAG's largest page of /documents/paginated
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def budget(max_tokens: int) -> dict[str, int]:
    """LightRAG's own token budget, split like its defaults (entities 6000 and relations 8000 of 30000)."""
    return {
        "max_total_tokens": max_tokens,
        "max_entity_tokens": max(1, max_tokens // 5),
        "max_relation_tokens": max(1, max_tokens * 4 // 15),
    }


def day(value: Any) -> str | None:
    """UTC date of a LightRAG timestamp: Unix seconds (graph) or ISO text (documents)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        try:
            return datetime.fromtimestamp(value, UTC).date().isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str) and _DATE.match(value):
        return value[:10]
    return None


def _parts(value: Any) -> list[str]:
    return [part.strip() for part in str(value or "").split(SEP) if part.strip()]


def _files(value: Any) -> str:
    # One string like Hindsight's tags: the text block for LLM clients shows scalar meta values only.
    return "; ".join(dict.fromkeys(_parts(value)))


def _meta(**values: Any) -> dict[str, Any]:
    return {key: value for key, value in values.items() if value not in (None, "")}


def _name(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def entity_item(entity: Any) -> Item | None:
    if not isinstance(entity, dict):
        return None
    name, text = _name(entity.get("entity_name")), "\n".join(_parts(entity.get("description")))
    if not name or not text:
        return None
    kind = entity.get("entity_type")
    meta = _meta(
        kind="entity",
        type=str(kind) if kind else None,
        files=_files(entity.get("file_path")),
        indexed=day(entity.get("created_at")),
    )
    return Item(ref=f"entity:{name}", title=name, content=text, synthesized=True, meta=meta)


def relation_item(relation: Any) -> Item | None:
    if not isinstance(relation, dict):
        return None
    source, target = _name(relation.get("src_id")), _name(relation.get("tgt_id"))
    text = "\n".join(_parts(relation.get("description")))
    if not source or not target or not text:
        return None
    meta = _meta(
        kind="relation",
        keywords=", ".join(_parts(relation.get("keywords"))),
        files=_files(relation.get("file_path")),
        indexed=day(relation.get("created_at")),
    )
    return Item(
        ref=f"relation:{source}→{target}", title=f"{source} → {target}", content=text, synthesized=True, meta=meta
    )


def passage_item(chunk: Any) -> Item | None:
    if not isinstance(chunk, dict):
        return None
    ref, path = _name(chunk.get("chunk_id")), _name(chunk.get("file_path"))
    text = str(chunk.get("content") or "").strip()
    if not ref or not text:
        return None
    return Item(ref=ref, title=path, content=text, meta=_meta(kind="passage", file=path))


def document_item(doc: Any) -> Item | None:
    if not isinstance(doc, dict) or not (path := _name(doc.get("file_path"))):
        return None
    status, chars, chunks = doc.get("status"), doc.get("content_length"), doc.get("chunks_count")
    meta = _meta(
        status=str(status) if status else None,
        chars=chars if isinstance(chars, int) else None,
        chunks=chunks if isinstance(chunks, int) else None,
        indexed=day(doc.get("updated_at")),
    )
    return Item(ref=path, title=path, content=str(doc.get("content_summary") or "").strip(), meta=meta)


def _list(data: Any, key: str) -> list[Any]:
    value = data.get(key) if isinstance(data, dict) else None
    return value if isinstance(value, list) else []


def _cap(items: list[Item], limit: int) -> tuple[list[Item], int, bool]:
    """Keep items while their content fits `limit` characters and drop the rest from the end. A first item
    longer than the whole limit is cut instead, so a small budget never returns nothing.
    Returns (kept, dropped, first item cut)."""
    total = 0
    for index, item in enumerate(items):
        total += len(item.content)
        if total <= limit:
            continue
        if index == 0:
            return [replace(item, content=item.content[: max(1, limit - 1)] + "…")], len(items) - 1, True
        return items[:index], len(items) - index, False
    return items, 0, False


def _check_query(text: str) -> None:
    if len(text.strip()) < MIN_QUERY:
        raise SourceError(f"query too short: LightRAG needs at least {MIN_QUERY} characters")


class LightRagTools:
    def __init__(
        self,
        name: str,
        config: LightRagConfig,
        upstream: LightRagUpstream,
        warnings: Callable[[], list[Notice]],
    ):
        self.name = name
        self.config = config
        self.upstream = upstream
        self._warnings = warnings

    def _envelope(self, items: list[Item], extra: list[Notice] | None = None) -> Envelope:
        return Envelope(
            source=self.name, trust=self.config.trust, items=items, warnings=self._warnings() + (extra or [])
        )

    async def _request(self, operation: str, timeout: float, body: dict[str, Any], **options: bool) -> dict[str, Any]:
        """The upstream `operation` (a key of USED_BY, so the drift check pins exactly what is called), named by the
        tool that uses it."""
        method, path = operation.split(" ", 1)
        return await self.upstream.request(USED_BY[operation][0], method, path, timeout, body, **options)

    async def search(self, query: str, mode: Mode = "mix", max_tokens: int | None = None) -> Envelope:
        _check_query(query)
        tokens = max_tokens or self.config.max_tokens
        body = {"query": query, "mode": mode, **budget(tokens)}
        data = await self._request(SEARCH, self.config.timeout, body)
        if data.get("status") == "failure":
            meta = data.get("metadata")
            if isinstance(meta, dict) and meta.get("failure_reason") == "no_results":
                return self._envelope([])  # LightRAG reports a search without hits as a failure
            log.warning("lightrag search reported a failure: %s", detail(one_line(data.get("message"))))
            raise SourceError("lightrag search failed (upstream error)")
        found = data.get("data")
        items = [
            item
            for item in (
                *map(entity_item, _list(found, "entities")),
                *map(relation_item, _list(found, "relationships")),
                *map(passage_item, _list(found, "chunks")),
            )
            if item is not None
        ]
        kept, dropped, cut = _cap(items, CHARS_PER_TOKEN * tokens)
        extra = []
        if dropped or cut:
            message = f"{dropped} of {len(items)} results left out{', the first one shortened' if cut else ''}"
            extra.append(Notice("truncated", f"{message} (size limit max_tokens={tokens})"))
        return self._envelope(kept, extra)

    async def ask(self, question: str, mode: Mode = "mix") -> Envelope:
        _check_query(question)
        body = {"query": question, "mode": mode, "include_references": True}
        data = await self._request(ASK, self.config.ask_timeout, body)
        answer = data.get("response")
        if not isinstance(answer, str) or not answer.strip():
            raise SourceError("lightrag ask returned an empty answer")
        refs = [ref for ref in _list(data, "references") if isinstance(ref, dict)]
        files = _files(SEP.join(str(ref.get("file_path") or "") for ref in refs))
        item = Item(
            ref="answer", title="Answer", content=answer.strip(), synthesized=True, meta=_meta(files=files, mode=mode)
        )
        return self._envelope([item])

    async def documents(self, default_workspace: bool = False) -> Envelope:
        body = {"page": 1, "page_size": PAGE_SIZE, "sort_field": "file_path", "sort_direction": "asc"}
        data = await self._request(DOCUMENTS, self.config.timeout, body, default_workspace=default_workspace)
        if not isinstance(data.get("documents"), list):
            log.warning("lightrag documents returned no document list: %s", detail(one_line(data)))
            raise SourceError("lightrag documents failed (upstream error)")
        items = [item for item in map(document_item, data["documents"]) if item is not None]
        extra = []
        pagination = data.get("pagination")
        if isinstance(pagination, dict) and pagination.get("has_next"):
            message = f"more than {PAGE_SIZE} documents: this list shows the first {PAGE_SIZE} by file name"
            extra.append(Notice("truncated", message))
        return self._envelope(items, extra)

    def capabilities(self) -> list[Capability]:
        n, cfg = self.name, self.config

        async def search(
            query: str,
            mode: Mode = "mix",
            max_tokens: Annotated[int, Field(ge=1, le=30000)] | None = None,
        ) -> Envelope:
            return await self.search(query, mode, max_tokens)

        async def ask(question: str, mode: Mode = "mix") -> Envelope:
            return await self.ask(question, mode)

        async def documents() -> Envelope:
            return await self.documents()

        return [
            Capability(
                f"{n}_search",
                "Search the documents without an LLM answer (a few seconds). Returns knowledge-graph entities and "
                "relations (summaries LightRAG's LLM wrote at ingestion, marked synthesized) and original text "
                "passages (quotable), each with its file. mode: mix (default; graph and passages), local "
                "(entities), global (relations), hybrid (local and global), naive (passages only, fastest, no LLM). "
                f"max_tokens caps the result size (default {cfg.max_tokens}); below about 5000 LightRAG leaves "
                "no room for passages.",
                f"{n}:read",
                search,
                timeout=cfg.timeout + 5,
            ),
            Capability(
                f"{n}_ask",
                "Answer from LightRAG's own LLM over the documents, with the files it used (synthesized; slow, "
                f"can take up to {int(cfg.ask_timeout)} s). Prefer {n}_search when you can answer from the "
                f"passages yourself. mode as in {n}_search.",
                f"{n}:read",
                ask,
                timeout=cfg.ask_timeout + 5,
            ),
            Capability(
                f"{n}_documents",
                "List the documents of this collection: file, processing status, size in characters, chunks, "
                "indexed date and the first lines of the text (often the title page). Fast, no LLM. At most the "
                f"first {PAGE_SIZE} documents by file name (warning 'truncated' if there are more).",
                f"{n}:read",
                documents,
                timeout=cfg.timeout + 5,
            ),
        ]
