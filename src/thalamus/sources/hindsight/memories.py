"""Hindsight memories: upstream results -> envelope items."""

from __future__ import annotations

from typing import Any

from thalamus.core.envelope import Item
from thalamus.sources.hindsight.pages import day


def memory_item(memory: dict[str, Any]) -> Item:
    start = memory.get("occurred_start")
    date = day(start or memory.get("mentioned_at"))
    mentioned = day(memory.get("mentioned_at"))
    observation = memory.get("fact_type") == "observation"
    tags = memory.get("tags")
    meta = {
        "type": memory.get("fact_type"),
        "date": date,
        "until": day(memory.get("occurred_end")),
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


def best_score(memories: list[Any]) -> float | None:
    """The best reranker score (0-1) of recalled memories; None where one has none, as without a reranker: Hindsight's
    other scores do not tell a good match from a bad one."""
    scores = []
    for memory in memories:
        found = memory.get("scores") if isinstance(memory, dict) else None
        score = found.get("reranker") if isinstance(found, dict) else None
        if not isinstance(score, int | float):
            return None
        scores.append(score)
    return max(scores, default=None)


def restore_contexts(data: dict[str, Any]) -> None:
    """Give each memory of a recall answer its `context` back, in place. From 1.3.2 on Hindsight sends each distinct
    context once in `contexts`, and a memory only names its own by `context_ref`; before, it carried the text."""
    contexts, facts = data.get("contexts"), data.get("source_facts")
    if not isinstance(contexts, dict):
        return
    for memory in [*data["results"], *(facts.values() if isinstance(facts, dict) else [])]:
        if isinstance(memory, dict) and not memory.get("context"):
            memory["context"] = contexts.get(str(memory.get("context_ref")))


def _ids(memory: dict[str, Any]) -> list[str]:
    ids = memory.get("source_fact_ids")
    return [str(i) for i in ids if i] if isinstance(ids, list) else []


def linked_items(results: list[Any], facts: Any) -> list[Item]:
    """Recall results, then the source facts of their observations (recall with include_source_facts). An
    observation lists every source id Hindsight names in `sources`; each fact names its observations in `source_of`.
    A fact that is also a result is shown once, as the result; an id without a returned fact gets no item."""
    memories = [m for m in results if isinstance(m, dict)]
    items = [memory_item(m) for m in memories]
    by_ref = {item.ref: item for item in items}
    facts = facts if isinstance(facts, dict) else {}
    cited: dict[str, list[str]] = {}  # fact id -> observation refs, in first-mention order
    for memory, item in zip(memories, items):
        ids = _ids(memory)
        if ids:
            item.meta["sources"] = ", ".join(ids)
        for fact_id in ids:
            refs = cited.setdefault(fact_id, [])
            if item.ref and item.ref not in refs:
                refs.append(item.ref)
    extra = []
    for fact_id, refs in cited.items():
        target = by_ref.get(fact_id)
        if target is None:
            fact = facts.get(fact_id)
            if not isinstance(fact, dict):
                continue
            target = memory_item({**fact, "id": fact_id})  # the ref an agent follows from `sources`
            extra.append(target)
        if refs:
            target.meta["source_of"] = ", ".join(refs)
    return items + extra


def evidence_items(based_on: Any) -> list[Item]:
    """Reflect's based_on (include_based_on) as items, groups in Hindsight's order. Directives are the bank's
    instructions to Hindsight's LLM, no source of content: as items they would read like instructions to the agent."""
    if not isinstance(based_on, dict):
        return []
    items: list[Item] = []
    seen: set[str] = set()
    for group, entries in based_on.items():
        if group == "directives" or not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict) or not entry.get("id") or not str(entry.get("text") or "").strip():
                continue  # only memory-shaped entries: an id and a text
            item = memory_item(entry)
            if item.ref in seen:
                continue
            seen.add(item.ref)
            item.synthesized = group == "mental-models"  # Hindsight's synthesized overviews
            items.append(item)
    return items
