"""The suggested order over the sources a client may read (the instructions' "How to choose"): from most to least
trustworthy, at equal trust overview before detail, each source with the read tools it offers. Built from trust,
kind and the actual tool names, so every installation gets it without configuring anything."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from thalamus.core.envelope import Trust

# Appended to the default purposes of conversational sources, so that clients which see only the tool descriptions get
# the same rule as step 3 below.
NEWER_WINS = "At the same trust, the newer statement wins for decisions and preferences, so compare dates."

# Tool verb -> what it is for, in the order an agent should use them. A tool counts only as exactly <name>_<verb>.
VERB_HINTS: tuple[tuple[str, str], ...] = (
    ("list", "list pages (narrow with prefix or author)"),
    ("search", "find passages"),
    ("read", "read a whole page"),
    ("explore", "get an overview"),
    ("ask", "get a synthesized answer"),
    ("recall", "find specifics"),
    ("reflect", "analyze"),
)
# What an entry page offers: Spine's INDEX.md has every topic with its time span; a README.md only an overview.
ENTRY_HINTS = {"INDEX.md": "to see what the wiki holds and how recent it is"}
KIND_ORDER = {"wiki": 0, "lightrag": 1, "hindsight": 2}  # at equal trust: overview before memory; unknown kinds last
_UNKNOWN_KIND = len(KIND_ORDER)
HEADING = "How to choose (unless the user names a source):"


@dataclass(frozen=True)
class Route:
    name: str
    trust: Trust
    kind: str | None  # the source kind of its spec ("wiki", "hindsight", "lightrag"); None if unknown
    tools: tuple[str, ...]  # the names of its read tools
    entry: str | None = None  # the page to start with (a wiki's INDEX.md or README.md); None without one


def ordered(routes: Sequence[Route]) -> list[Route]:
    """By trust rank, then kind, then input order."""

    def key(pair: tuple[int, Route]) -> tuple[int, int, int]:
        position, route = pair
        return route.trust.rank, KIND_ORDER.get(route.kind or "", _UNKNOWN_KIND), position

    return [route for _, route in sorted(enumerate(routes), key=key)]


def _hints(route: Route) -> str:
    offered = set(route.tools)
    parts = [f"{route.name}_{verb} to {hint}" for verb, hint in VERB_HINTS if f"{route.name}_{verb}" in offered]
    if route.entry and f"{route.name}_read" in offered:
        what = ENTRY_HINTS.get(route.entry, "for an overview of the wiki")
        parts.insert(0, f"{route.name}_read '{route.entry}' {what}")
    return ", ".join(parts)


def routing_text(routes: Sequence[Route], search_all_tool: str | None) -> str:
    """The "How to choose" section; "" if no route offers a known tool."""
    lines = [
        f"   - {route.name} ({route.trust.value}): {hints}" for route in ordered(routes) if (hints := _hints(route))
    ]
    if not lines:
        return ""
    head = [HEADING, "1. Pick the sources whose purpose fits the question (list above)."]
    if search_all_tool:
        head.append(f"   None clearly fits: {search_all_tool}, then follow up in the sources it hits.")
    head.append(
        "2. Among fitting sources, go from most to least trustworthy, overview before detail; among sources of the\n"
        "   same trust and kind the order means nothing, their purposes decide:"
    )
    tail = [
        (
            "3. Sources disagree: say so; for current facts the more trustworthy source wins; "
            "at the same trust, for decisions and preferences the newer one wins (compare dates)."
        )
    ]
    return "\n".join(head + lines + tail)
