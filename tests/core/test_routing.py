from thalamus.core.envelope import Trust
from thalamus.core.routing import Route, ordered, routing_text, trust_label

WIKI = Route("facts", Trust.CURATED, "wiki", ("facts_search", "facts_read", "facts_list", "facts_check"))
BANK = Route("mem", Trust.CONVERSATIONAL, "hindsight", ("mem_recall", "mem_explore", "mem_reflect", "mem_pages_tree"))
TOPICS = Route("topics", Trust.CONVERSATIONAL, "wiki", ("topics_list", "topics_read"))
ODD = Route("odd", Trust.CURATED, None, ("odd_whoami",))


def test_routing_text_exact():
    assert routing_text([BANK, WIKI], "kp_search_all") == (
        "How to choose (unless the user names a source):\n"
        "1. Pick the sources whose purpose fits the question (list above).\n"
        "   None clearly fits: kp_search_all, then follow up in the sources it hits.\n"
        "2. Among fitting sources, go from most to least trustworthy, overview before detail (a wiki ranks by the most\n"
        "   trusted pages it may hold); among sources of the same trust and kind the order means nothing, their\n"
        "   purposes decide:\n"
        "   - facts (per page (by author)): facts_list to list pages (narrow with prefix or author), "
        "facts_search to find passages, facts_read to read a whole page\n"
        "   - mem (conversational): mem_explore to get an overview, mem_recall to find specifics, "
        "mem_reflect to analyze\n"
        "3. Sources or pages disagree: say so; for current facts the more trustworthy one wins; "
        "at the same trust, for decisions and preferences the newer one wins (compare dates)."
    )


def test_entry_page_comes_first():
    wiki = Route("facts", Trust.CURATED, "wiki", ("facts_search", "facts_read", "facts_list"), "INDEX.md")
    assert routing_text([wiki], None).splitlines()[5] == (
        "   - facts (per page (by author)): facts_read 'INDEX.md' to see what the wiki holds and how recent it is, "
        "facts_list to list pages (narrow with prefix or author), facts_search to find passages, "
        "facts_read to read a whole page"
    )


def test_readme_entry_promises_only_an_overview():
    wiki = Route("notes", Trust.UNVERIFIED, "wiki", ("notes_read",), "README.md")
    assert routing_text([wiki], None).splitlines()[5] == (
        "   - notes (per page (by author), at most unverified): notes_read 'README.md' for an overview of the wiki, "
        "notes_read to read a whole page"
    )


def test_entry_without_read_tool_is_ignored():
    odd = Route("odd", Trust.CURATED, None, ("odd_search",), "INDEX.md")
    text = routing_text([odd], None)
    assert "INDEX.md" not in text and "   - odd (curated): odd_search to find passages" in text


def test_without_search_all_no_fallback_line():
    text = routing_text([WIKI], None)
    assert "None clearly fits" not in text
    assert "1. Pick the sources whose purpose fits the question (list above).\n2. Among" in text


def test_routes_sorted_by_trust_then_kind():
    assert [r.name for r in ordered([BANK, TOPICS, WIKI])] == ["facts", "topics", "mem"]
    late = Route("late", Trust.CONVERSATIONAL, "hindsight", ("late_explore",))
    assert [r.name for r in ordered([late, BANK])] == ["late", "mem"]  # same trust and kind: input order


def test_source_without_known_tools_is_left_out():
    text = routing_text([ODD, WIKI], None)
    assert "odd" not in text and "- facts (per page (by author))" in text


def test_no_routes_no_section():
    assert routing_text([], "kp_search_all") == ""
    assert routing_text([ODD], "kp_search_all") == ""


def test_trust_label_per_page_for_wikis_only():
    assert trust_label(Trust.CURATED, "wiki") == "per page (by author)"
    assert trust_label(Trust.UNVERIFIED, "wiki") == "per page (by author), at most unverified"  # the cap shows
    assert trust_label(Trust.SELECTED, "lightrag") == "selected"
    assert trust_label(Trust.CURATED, None) == "curated"
