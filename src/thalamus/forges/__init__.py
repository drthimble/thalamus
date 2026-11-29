"""The forges that host a wiki: one file per forge (forgejo.py, gitlab.py, github.py), what they share in base.py,
and here the one registry FORGES. Everything that differs between forges hangs on the forge's class: its name on
the pages, its addresses (API, page links), its rule of heading anchors, pull requests and the rights check.
Adding a forge: one file here, one entry in base.ForgeName and FORGES. Spine has the same split
(spine/wiki/forges/), and both read one `[wikis.<name>]` block by the same rules."""

from __future__ import annotations

from urllib.parse import quote

from thalamus.forges.base import Forge, ForgeName
from thalamus.forges.forgejo import ForgejoForge
from thalamus.forges.gitlab import GitLabForge

# A wiki connection's `forge` names the entry; the order is the one of the app's forms (the first is the default).
FORGES: dict[str, type[Forge]] = {"forgejo": ForgejoForge, "gitlab": GitLabForge}
# The forges that open pull requests (Task 2 makes this all of FORGES).
PR_FORGES = frozenset({"forgejo"})


def forge_urls(forge: str, web_url: str, branch: str) -> tuple[str, str]:
    """(api_url, page_prefix) of a wiki's repository page `web_url` on `forge`: the repository's API address and
    the web address that a page's quoted path is appended to. Anything but the forge's repository address is a
    ValueError whose message never repeats the value, which might hold credentials."""
    cls = FORGES.get(forge)
    if cls is None:
        raise ValueError(f"unknown forge; known: {list(FORGES)}")
    return cls.api_of(web_url), cls.page_prefix(web_url, quote(branch, safe="/"))


__all__ = ["FORGES", "PR_FORGES", "Forge", "ForgeName", "forge_urls"]
