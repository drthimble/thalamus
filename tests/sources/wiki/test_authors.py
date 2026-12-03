import pytest

from thalamus.core.envelope import Trust
from thalamus.sources.wiki.authors import kind_of, page_trust
from thalamus.sources.wiki.page import Page, parse_page


@pytest.mark.parametrize(
    ("author", "kind"),
    [
        (None, "human"),
        ("", "human"),
        ("   ", "human"),
        (42, "human"),
        (["spine"], "human"),
        ("spine", "topic"),
        (" spine ", "topic"),
        ("Spine", "human"),  # case counts: a person may be called Spine
        ("spine:tcgoellnitz", "chat"),
        ("spine:tcgoellnitz ", "chat"),
        ("agent:claude", "agent"),
        (" agent:claude", "agent"),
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
        ("author: spine\n", {"trust": Trust.SELECTED, "trust_reason": "topic page by spine"}),
        ("author: spine:tcgoellnitz\n", {"trust": Trust.CONVERSATIONAL, "trust_reason": "written by spine"}),
        ("author: agent:claude\n", {"trust": Trust.UNVERIFIED, "trust_reason": "written by an agent"}),
        ("author: tcgoellnitz\nstatus: draft\n", {"trust": Trust.UNVERIFIED, "trust_reason": "draft"}),
        ("author: spine\nstatus: draft\n", {"trust": Trust.UNVERIFIED, "trust_reason": "draft"}),
    ],
)
def test_page_trust(head, trust):
    assert page_trust(page(head)) == trust


def test_page_without_front_matter_is_a_human_page():
    assert page_trust(parse_page("a.md", "# A\n")) == {}
