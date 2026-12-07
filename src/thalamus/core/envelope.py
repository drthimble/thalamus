"""Provenance envelope: every tool result carries source, trust and freshness."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class Trust(StrEnum):
    """Trust ladder; definition order is the rank (1 = most trustworthy).

    Compare levels by `.rank`, never with `<` (string order is alphabetical).
    """

    CURATED = "curated"
    SELECTED = "selected"
    CONVERSATIONAL = "conversational"
    UNVERIFIED = "unverified"
    EXTERNAL = "external"

    @property
    def rank(self) -> int:
        return list(Trust).index(self) + 1

    def as_dict(self) -> dict[str, Any]:
        return {"level": self.value, "rank": self.rank}


def worst(a: Trust, b: Trust) -> Trust:
    """The less trustworthy of two levels (higher rank)."""
    return a if a.rank >= b.rank else b


@dataclass
class Notice:
    code: str
    message: str
    source: str | None = None  # in a mixed envelope (memory_search_all): the source the notice is about


@dataclass
class Item:
    ref: str
    content: str
    title: str | None = None
    url: str | None = None
    trust: Trust | None = None  # under a source's trust it may only downgrade that, never upgrade it
    trust_reason: str | None = None
    synthesized: bool = False
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class Envelope:
    source: str
    # None: the items carry their own trust (memory_search_all, a wiki, whose pages differ by author); an item
    # without one is then what the tool says itself (a wiki check, a commit), not a statement of the source
    trust: Trust | None
    items: list[Item] = field(default_factory=list)
    warnings: list[Notice] = field(default_factory=list)
    stale: bool = False
    as_of: datetime = field(default_factory=lambda: datetime.now(UTC))

    def effective(self, item: Item) -> tuple[Trust | None, str | None]:
        """The trust an item is delivered with, and its reason (under a source's trust only for a downgrade)."""
        if self.trust is None:
            return item.trust, item.trust_reason
        trust = self.trust if item.trust is None else worst(self.trust, item.trust)
        return trust, item.trust_reason if trust != self.trust else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "trust": None if self.trust is None else self.trust.as_dict(),
            "freshness": {"as_of": self.as_of.isoformat(timespec="seconds"), "stale": self.stale},
            "warnings": [self._notice_dict(w) for w in self.warnings],
            "items": [self._item_dict(item) for item in self.items],
        }

    @staticmethod
    def _notice_dict(notice: Notice) -> dict[str, Any]:
        data = {"code": notice.code, "message": notice.message}
        return data if notice.source is None else data | {"source": notice.source}

    def _item_dict(self, item: Item) -> dict[str, Any]:
        """Only what says something: no empty fields, the item's trust only where it differs from the source's."""
        trust, reason = self.effective(item)
        data = {
            "ref": item.ref,
            "title": item.title,
            "content": item.content,
            "url": item.url,
            "trust": trust.as_dict() if trust is not None and trust != self.trust else None,
            "trust_reason": reason,
            "synthesized": item.synthesized,
            "meta": item.meta,
        }
        return {key: value for key, value in data.items() if value or key in ("ref", "content")}
