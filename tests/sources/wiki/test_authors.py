import pytest

from thalamus.core.envelope import Trust
from thalamus.sources.wiki.authors import delivered, kind_of, page_trust
from thalamus.sources.wiki.page import Page, parse_page


@pytest.mark.parametrize(
    ("author", "kind"),
    [
        (None, "human"),
        ("", "human"),
        ("   ", "human"),
        ("spine", "topic"),
        ("Spine", "human"),  # case counts: a person may be called Spine
        ("spine:tcgoellnitz", "chat"),
        ("spine:tcgoellnitz ", "chat"),
        ("agent:claude", "agent"),
        ("tcgoellnitz", "human"),
        ("spinedoctor", "human"),
    ],
)
def test_kind_of(author, kind):
    assert kind_of(author) == kind


def page(head: str) -> Page:
    return parse_page("a.md", f"---\n{head}---\n# A\n")


@pytest.mark.parametrize(
    ("head", "trust"),
    [
        ("author: tcgoellnitz\n", {}),
        ("updated: 2026-12-01\n", {}),  # no author: the wiki's trust
        # a summary of its sources that nobody checked: no better than an agent's page
        ("author: spine\n", {"trust": Trust.UNVERIFIED, "trust_reason": "topic page by spine"}),
        ("author: spine:tcgoellnitz\n", {"trust": Trust.CONVERSATIONAL, "trust_reason": "written by spine"}),
        ("author: agent:claude\n", {"trust": Trust.UNVERIFIED, "trust_reason": "written by an agent"}),
        ("author: tcgoellnitz\nstatus: draft\n", {"trust": Trust.UNVERIFIED, "trust_reason": "draft"}),
        ("author: spine\nstatus: draft\n", {"trust": Trust.UNVERIFIED, "trust_reason": "draft"}),
        # an unreadable head names no author it can be trusted by: never the wiki's (curated) trust
        ("author: agent:claude\ntitle: Foo: Bar\n", {"trust": Trust.UNVERIFIED, "trust_reason": "unreadable front matter"}),
        ("author: spine:\n", {"trust": Trust.UNVERIFIED, "trust_reason": "unreadable front matter"}),
        ("- author: tcgoellnitz\n", {"trust": Trust.UNVERIFIED, "trust_reason": "unreadable front matter"}),
    ],
)
def test_page_trust(head, trust):
    assert page_trust(page(head)) == trust


def test_page_without_front_matter_is_a_human_page():
    assert page_trust(parse_page("a.md", "# A\n")) == {}


@pytest.mark.parametrize(
    ("wiki", "head", "trust"),
    [
        (Trust.CURATED, "author: tcgoellnitz\n", {"trust": Trust.CURATED}),  # a person's page: the wiki's trust
        (Trust.CURATED, "author: spine\n", {"trust": Trust.UNVERIFIED, "trust_reason": "topic page by spine"}),
        (Trust.CURATED, "author: agent:claude\n", {"trust": Trust.UNVERIFIED, "trust_reason": "written by an agent"}),
        # the wiki's trust caps the page's: the page's own reason is then not the reason
        (Trust.CONVERSATIONAL, "author: tcgoellnitz\n", {"trust": Trust.CONVERSATIONAL}),
        (Trust.CONVERSATIONAL, "author: spine\n", {"trust": Trust.UNVERIFIED, "trust_reason": "topic page by spine"}),
        (Trust.UNVERIFIED, "author: spine:tc\n", {"trust": Trust.UNVERIFIED}),
        (Trust.UNVERIFIED, "author: agent:claude\n", {"trust": Trust.UNVERIFIED, "trust_reason": "written by an agent"}),
    ],
)
def test_a_page_is_delivered_with_its_own_trust_capped_by_the_wikis(wiki, head, trust):
    assert delivered(wiki, page(head)) == trust
