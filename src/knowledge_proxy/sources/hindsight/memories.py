"""Hindsight memories: upstream results -> envelope items."""

from __future__ import annotations

from typing import Any

from knowledge_proxy.core.envelope import Item


def memory_item(memory: dict[str, Any]) -> Item:
    start = memory.get("occurred_start")
    date = str(start or memory.get("mentioned_at") or "")[:10] or None
    mentioned = str(memory.get("mentioned_at") or "")[:10] or None
    observation = memory.get("fact_type") == "observation"
    tags = memory.get("tags")
    meta = {
        "type": memory.get("fact_type"),
        "date": date,
        "until": str(memory.get("occurred_end") or "")[:10] or None,
        # date shows the event; when it was said only adds something for a fact (an observation shows it as updated)
        "mentioned": mentioned if start and not observation and mentioned != date else None,
        "tags": ", ".join(str(t) for t in tags if t) if isinstance(tags, list) else None,
        "document": memory.get("document_id"),
        # An observation is dated by the period it covers; Hindsight stamps mentioned_at when it refines it.
        "updated": mentioned if observation else None,
        "context": str(memory.get("context") or "").strip() or None,
    }
    return Item(
        ref=str(memory.get("id") or ""),
        content=str(memory.get("text") or ""),
        meta={key: value for key, value in meta.items() if value},
    )
