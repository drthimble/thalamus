"""Hindsight knowledge pages (>= 0.9.2): upstream results -> envelope items."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from knowledge_proxy.core.envelope import Item
from knowledge_proxy.core.source import SourceError


def day(value: Any) -> str | None:
    """The date part (YYYY-MM-DD) of an upstream timestamp; None for an empty value."""
    return str(value or "")[:10] or None


def _meta(**fields: Any) -> dict[str, Any]:
    return {key: value for key, value in fields.items() if value}


def _title(node: dict[str, Any]) -> str | None:
    return str(node["name"]) if node.get("name") else None


def _pages(nodes: list[Any], path: list[str]) -> Iterator[tuple[dict[str, Any], list[str]]]:
    """Pages of a folder tree, depth first, each with the names of the folders above it."""
    for node in nodes:
        if not isinstance(node, dict):
            continue
        if node.get("kind") == "folder" and isinstance(node.get("children"), list):
            name = node.get("name")
            yield from _pages(node["children"], [*path, str(name)] if name else path)
        elif node.get("kind") == "page" and node.get("id"):
            yield node, path


def tree_items(data: dict[str, Any]) -> list[Item]:
    roots = data.get("roots")
    if not isinstance(roots, list):
        raise SourceError("hindsight get_knowledge_base_tree returned no tree")
    items = []
    for page, path in _pages(roots, []):
        tags = page.get("tags")
        items.append(
            Item(
                ref=str(page["id"]),
                title=_title(page),
                content=str(page.get("description") or ""),
                meta=_meta(
                    path=" / ".join(path),
                    tags=", ".join(str(t) for t in tags if t) if isinstance(tags, list) else None,
                    updated=day(page.get("timestamp")),
                    stale=page.get("is_stale") is True,
                ),
            )
        )
    return items


def hit_items(data: dict[str, Any]) -> list[Item]:
    results = data.get("results")
    if not isinstance(results, list):
        raise SourceError("hindsight search_knowledge_base returned no result list")
    return [
        Item(
            ref=str(hit["id"]),
            title=_title(hit),
            content=str(hit.get("snippet") or ""),
            synthesized=True,
            meta=_meta(question=hit.get("source_query"), updated=day(hit.get("updated_at"))),
        )
        for hit in results
        if isinstance(hit, dict) and hit.get("id")
    ]


def page_item(data: dict[str, Any]) -> Item:
    markdown = data.get("markdown")
    if not data.get("id") or not isinstance(markdown, str):
        raise SourceError("hindsight get_knowledge_page returned no page")
    return Item(
        ref=str(data["id"]),
        title=_title(data),
        content=markdown,
        synthesized=True,
        meta=_meta(updated=day(data.get("timestamp"))),
    )
