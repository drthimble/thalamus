import time

import pytest

from thalamus.sources.wiki.page import Heading, Link, Section, parse_page, with_author, with_updated

V1 = """# Lavendel

> Last updated: 2026-06-03

**Purpose:** Care facts.

## Facts
- **Lateinisch**: Lavandula angustifolia
- **Lage:** sonnig

## Links
See [ports](../homelab/ports.md) and `[not](a-link.md)`.
"""

V2 = """---
author: tcgoellnitz
updated: 2026-06-03
status: draft
tags: [garten, staude]
---
# Lavendel

**Purpose:** x

## Facts
- **Lage**: sonnig

```
## not a heading
[x](y.md)
```
"""


def test_page_without_front_matter():
    """A page without front matter has no date: the old format's "> Last updated:" line is body text."""
    page = parse_page("garden/lavendel.md", V1)
    assert page.title == "Lavendel"
    assert page.updated is None
    assert not page.has_frontmatter
    assert page.frontmatter == {}
    assert (page.author, page.kind, page.status, page.tags) == (None, "human", "stable", [])
    assert (page.template, page.stale_after) == (None, None)
    assert page.facts == {"Lateinisch": "Lavandula angustifolia", "Lage": "sonnig"}
    assert [(s.heading, s.line) for s in page.sections] == [("", 1), ("Facts", 7), ("Links", 11)]
    assert page.sections[0].text.startswith("> Last updated: 2026-06-03")
    assert page.links == [Link("ports", "../homelab/ports.md", 12)]


def test_v2_front_matter_keeps_dates_as_strings():
    page = parse_page("garden/lavendel.md", V2)
    tags = ["garten", "staude"]
    assert page.frontmatter == {"author": "tcgoellnitz", "updated": "2026-06-03", "status": "draft", "tags": tags}
    assert (page.updated, page.author, page.kind, page.status, page.tags) == (
        "2026-06-03", "tcgoellnitz", "human", "draft", tags
    )
    assert not hasattr(page, "type")  # `type` is a front matter field like any other, not a property
    assert page.body_line == 7
    assert page.body.startswith("# Lavendel")
    assert page.headings == [Heading(1, "Lavendel", 7), Heading(2, "Facts", 11)]
    assert page.sections[-1] == Section("Facts", page.sections[-1].text, 11)
    assert "## not a heading" in page.sections[-1].text
    assert page.links == []  # links inside fenced code do not count
    assert page.facts == {"Lage": "sonnig"}


def test_link_text_may_hold_escaped_brackets():
    """Spine escapes brackets in chat and page titles (`\\[`, `\\]`) when it writes links into README.md/INDEX.md."""
    page = parse_page("chats/README.md", "# Chats\n\n- [2026-01-01 · Fix \\[x\\] in foo](hermes-abcdef12.md)\n")
    assert page.links == [Link("2026-01-01 · Fix \\[x\\] in foo", "hermes-abcdef12.md", 3)]


def test_link_text_may_hold_escaped_backticks():
    """Spine escapes backticks in chat titles (`\\``) when it writes links into README.md/INDEX.md; an escaped
    backtick opens no code span, so the link stays."""
    line = "- [22.06.2026 Bank \\`knowledge_tagged\\`](claude-chat-26dea7d7.md)"
    page = parse_page("chats/2026/README.md", f"# 2026\n\n{line}\n")
    assert page.links == [Link("22.06.2026 Bank \\`knowledge_tagged\\`", "claude-chat-26dea7d7.md", 3)]


def test_link_in_a_code_span_does_not_count():
    page = parse_page("a.md", "# A\n\nWrite `[x](missing.md)` for a link.\n")
    assert page.links == []


def test_placeholder_date_is_not_an_update():
    page = parse_page("homelab/host.md", "---\nupdated: YYYY-MM-DD\n---\n# Host\n")
    assert page.updated is None


def test_unusable_front_matter_is_reported_not_raised():
    bad = parse_page("x.md", "---\n: [\n---\n# T\n")
    assert bad.has_frontmatter and bad.frontmatter == {}
    assert bad.frontmatter_error == "front matter is not valid YAML (ParserError)"
    assert parse_page("x.md", "---\n- a\n---\n# T\n").frontmatter_error == "front matter is not a mapping"
    unclosed = parse_page("x.md", "---\nno closing\n# T")
    assert not unclosed.has_frontmatter
    assert unclosed.title == "T"
    huge = "0x" + "f" * 4000  # YAML 1.1 hex is exempt from Python's int limit, but str() of it raises
    for source in (
        "---\na: &x [1]\nb: *x\n---\n# T\n",  # aliases are rejected (no alias bombs)
        "---\nx: !!int abc\n---\n# T\n",  # a constructor error, not a YAMLError
        "---\nx: " + "[" * 1000 + "\n---\n# T\n",  # nesting deeper than the recursion limit
        f"---\n? {huge}\n: {huge}\n---\n# T\n",  # overlong integers as key and value
    ):
        odd = parse_page("x.md", source)
        assert odd.frontmatter == {}
        assert odd.frontmatter_error.startswith("front matter is not valid YAML (")
        assert odd.title == "T"


def test_long_lines_parse_quickly():
    body = "# T\n\n# a" + " " * 2000 + "b\n\n" + "[a](" * 8000 + "\n"
    start = time.perf_counter()
    page = parse_page("x.md", body)
    assert time.perf_counter() - start < 1.0
    assert page.title == "T"


def test_crlf_and_missing_title():
    page = parse_page("skill/SKILL.md", "Intro line\r\n\r\n## Usage\r\nRun it.\r\n")
    assert page.title is None
    assert [(s.heading, s.text) for s in page.sections] == [("", "Intro line"), ("Usage", "Run it.")]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("---\ntype: fact\nupdated: 2026-06-03\n---\n# T\n", "---\ntype: fact\nupdated: 2026-10-14\n---\n# T\n"),
        ("---\r\nupdated: '2026-06-03'  # reviewed\r\n---\r\n", "---\r\nupdated: 2026-10-14\r\n---\r\n"),
        ("---\ntype: fact\n---\n# T\n", "---\ntype: fact\nupdated: 2026-10-14\n---\n# T\n"),  # missing: added
        (  # a nested key is not the page's date
            "---\r\nreview:\r\n  updated: 2025-01-01\r\n...\r\n",
            "---\r\nreview:\r\n  updated: 2025-01-01\r\nupdated: 2026-10-14\r\n...\r\n",
        ),
        ("# T\n\nupdated: 2026-06-03\n", "# T\n\nupdated: 2026-06-03\n"),  # no front matter: the validator says so
        ("---\nupdated: 2026-06-03\n# T\n", "---\nupdated: 2026-06-03\n# T\n"),  # no closing marker: no front matter
    ],
)
def test_with_updated_sets_the_front_matter_date(text, expected):
    assert with_updated(text, "2026-10-14") == expected


def test_a_fact_may_start_with_a_checkbox():
    """Spine's chat files write hard facts as task items, so a reader can tick them; the key and value stay the same."""
    text = (
        "---\nupdated: \"2026-11-20\"\n---\n# Chat\n\n## Facts\n"
        "- [ ] **homelab port**: `30008` (config; host; current; user)\n"
        "- [x] **garden Lage**: sonnig\n"
        "- [X] **garden Boden**: sandig\n"
        "- **Plain**: as before\n"
        "- [ ] no key, just a task\n"
        "- [] **Not a box**: the brackets need a space or an x\n"
    )
    page = parse_page("chats/x.md", text)
    assert page.updated == "2026-11-20"
    assert page.facts == {
        "homelab port": "`30008` (config; host; current; user)",
        "garden Lage": "sonnig",
        "garden Boden": "sandig",
        "Plain": "as before",
    }


@pytest.mark.parametrize(
    ("head", "author", "kind"),
    [
        ("author: spine\n", "spine", "topic"),
        ("author: ' spine:tcgoellnitz '\n", "spine:tcgoellnitz", "chat"),
        ("author: agent:claude\n", "agent:claude", "agent"),
        ("author: Spine\n", "Spine", "human"),
        ("author: ''\n", None, "human"),
        ("author: 42\n", None, "human"),
        ("author: [spine]\n", None, "human"),
    ],
)
def test_author_and_kind(head, author, kind):
    page = parse_page("a.md", f"---\n{head}---\n# A\n")
    assert (page.author, page.kind) == (author, kind)


def test_unreadable_front_matter_is_a_human_page():
    page = parse_page("a.md", "---\nauthor: spine\n  bad: [\n---\n# A\n")
    assert page.frontmatter_error and (page.author, page.kind) == (None, "human")


@pytest.mark.parametrize(
    ("head", "template"),
    [("template: recipe\n", "recipe"), ("template: ' recipe '\n", "recipe"), ("template: ''\n", None),
     ("template: 3\n", None), ("", None)],
)
def test_template(head, template):
    assert parse_page("a.md", f"---\n{head}---\n# A\n").template == template


@pytest.mark.parametrize(
    ("value", "stale_after"),
    [("30", 30), ("1", 1), ("0", None), ("never", "never"), ("Never", None), ("-1", None), ("true", None), ("1.5", None),
     ("'30'", None), ("[30]", None), ("", None)],
)
def test_stale_after(value, stale_after):
    """Whole days or `never`; anything else is None (the wiki check reports it through its schema)."""
    page = parse_page("a.md", f"---\nstale_after: {value}\n---\n# A\n")
    assert page.stale_after == stale_after


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("---\nauthor: tc\nupdated: 2026-06-03\n---\n# T\n", "---\nauthor: agent:claude\nupdated: 2026-06-03\n---\n# T\n"),
        ("---\r\nauthor: tc  # me\r\n---\r\n", "---\r\nauthor: agent:claude\r\n---\r\n"),
        ("---\nupdated: 2026-06-03\n---\n# T\n", "---\nupdated: 2026-06-03\nauthor: agent:claude\n---\n# T\n"),
        (  # a nested key is not the page's author
            "---\nreview:\n  author: tc\n...\n",
            "---\nreview:\n  author: tc\nauthor: agent:claude\n...\n",
        ),
        ("# T\n\nText.\n", "---\nauthor: agent:claude\n---\n# T\n\nText.\n"),  # no front matter: a new head
        ("# T\r\n", "---\r\nauthor: agent:claude\r\n---\r\n# T\r\n"),
        ("", "---\nauthor: agent:claude\n---\n"),
    ],
)
def test_with_author_sets_the_front_matter_author(text, expected):
    assert with_author(text, "agent:claude") == expected


# "agent:x: y: z": YAML cannot load it at all, so it is quoted too
@pytest.mark.parametrize(
    "author", ["tc", "spine:tc", "agent:claude", "true", "42", "#x", "a: b", "agent:x: y: z", "line\nbreak"]
)
def test_with_author_writes_a_value_that_reads_back(author):
    for text in ("# T\n", "---\nupdated: 2026-06-03\n---\n# T\n"):
        page = parse_page("a.md", with_author(text, author))
        assert page.frontmatter_error is None and page.frontmatter["author"] == author
