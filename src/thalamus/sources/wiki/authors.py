"""Who wrote a wiki page, from the `author` line of its front matter, and the trust that follows.

`author` is one line: a name (a human), `spine:<name>` (a chat file), `spine` (a topic page) or `agent:<client>` (an
agent page), compared trimmed and case-sensitive (a person may be called Spine). Without it a page is a human page.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from thalamus.core.envelope import Trust, worst

if TYPE_CHECKING:
    from thalamus.sources.wiki.page import Page

Kind = Literal["human", "chat", "topic", "agent"]

SPINE = "spine"

# Item trust of a page by kind (a human page keeps the wiki's trust); an item's trust only ever downgrades.
_TRUST: dict[Kind, tuple[Trust, str]] = {
    "agent": (Trust.UNVERIFIED, "written by an agent"),
    "chat": (Trust.CONVERSATIONAL, "written by spine"),
    # Spine's summary of its sources, checked by nobody: no better than an agent's page, and below the chat files
    # it is made of. (Its trust by the sources it rests on is an idea for later.)
    "topic": (Trust.UNVERIFIED, "topic page by spine"),
}


def kind_of(author: str | None) -> Kind:
    """The kind of a page by its trimmed `author` (Page.author); without one a human."""
    value = author or ""
    if value == SPINE:
        return "topic"
    if value.startswith(f"{SPINE}:"):
        return "chat"
    if value.startswith("agent:"):
        return "agent"
    return "human"


def page_trust(page: Page) -> dict[str, Any]:
    """Item trust fields of a page: unreadable front matter or a draft is unverified, else by author; a human page
    keeps the wiki's trust. A head YAML cannot read names no author, and an agent's page must not read as a human's."""
    if page.frontmatter_error:
        return {"trust": Trust.UNVERIFIED, "trust_reason": "unreadable front matter"}
    if page.status == "draft":
        return {"trust": Trust.UNVERIFIED, "trust_reason": "draft"}
    found = _TRUST.get(page.kind)
    return {} if found is None else {"trust": found[0], "trust_reason": found[1]}


def effective_trust(wiki: Trust, page: Page) -> Trust:
    """The trust `page` is read with: the wiki's, downgraded by page_trust (never raised above the wiki's)."""
    return worst(wiki, page_trust(page).get("trust", wiki))


def delivered(wiki: Trust, page: Page) -> dict[str, Any]:
    """The trust fields `page` is delivered with: its effective trust, and page_trust's reason where that trust is
    the page's own (where the wiki's trust caps it, the page's reason is not the reason)."""
    own, trust = page_trust(page), effective_trust(wiki, page)
    return {"trust": trust} if own.get("trust") is not trust else own
