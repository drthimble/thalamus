"""Who wrote a wiki page, from the `author` line of its front matter, and the trust that follows.

`author` is one line: a name (a human), `spine:<name>` (a chat file), `spine` (a topic page) or `agent:<client>` (an
agent page), compared trimmed and case-sensitive (a person may be called Spine). Without it a page is a human page.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from thalamus.core.envelope import Trust

if TYPE_CHECKING:
    from thalamus.sources.wiki.page import Page

Kind = Literal["human", "chat", "topic", "agent"]

SPINE = "spine"

# Item trust of a page by kind (a human page keeps the wiki's trust); an item's trust only ever downgrades.
_TRUST: dict[Kind, tuple[Trust, str]] = {
    "agent": (Trust.UNVERIFIED, "written by an agent"),
    "chat": (Trust.CONVERSATIONAL, "written by spine"),
    "topic": (Trust.SELECTED, "topic page by spine"),
}


def kind_of(author: object) -> Kind:
    """The kind of a page by its `author` value; anything but a non-empty text is a human."""
    value = author.strip() if isinstance(author, str) else ""
    if value == SPINE:
        return "topic"
    if value.startswith(f"{SPINE}:"):
        return "chat"
    if value.startswith("agent:"):
        return "agent"
    return "human"


def page_trust(page: Page) -> dict[str, Any]:
    """Item trust fields of a page: a draft is unverified, else by author; a human page keeps the wiki's trust."""
    if page.status == "draft":
        return {"trust": Trust.UNVERIFIED, "trust_reason": "draft"}
    found = _TRUST.get(page.kind)
    return {} if found is None else {"trust": found[0], "trust_reason": found[1]}
