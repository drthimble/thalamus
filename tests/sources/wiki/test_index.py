import gc
import warnings

import pytest

from knowledge_proxy.sources.wiki.index import SectionIndex, fts_query
from knowledge_proxy.sources.wiki.page import parse_page

PAGES = {
    "kitchen/weizensauerteig.md": "# Weizensauerteig\n\n## Zutaten:\n- Mehl\n\n## Zubereitung:\nSauerteig ansetzen.\n",
    "garden/apfelbaum-goldparmäne.md": "# Apfelbaum Goldparmäne\n\n## Facts\n- **Lage**: sonnig\n",
    "garden/lavendel.md": "---\ntags: [staude]\n---\n# Lavendel\n\n## Facts\n- **Lage**: sonnig\n",
    "homelab/ports.md": "# Ports\n\nIntro text.\n\n## Assigned Ports\n- **30008**: TEI\n",
}


def build(pages):
    return SectionIndex({path: parse_page(path, text) for path, text in pages.items()})


@pytest.fixture
def index():
    return build(PAGES)


def paths(index, ids):
    return [index.sections[i][0].path for i in ids]


def test_sections_are_the_index_units(index):
    assert [(p.path, s.heading) for p, s in index.sections] == [
        ("kitchen/weizensauerteig.md", "Zutaten:"),
        ("kitchen/weizensauerteig.md", "Zubereitung:"),
        ("garden/apfelbaum-goldparmäne.md", "Facts"),
        ("garden/lavendel.md", "Facts"),
        ("homelab/ports.md", ""),
        ("homelab/ports.md", "Assigned Ports"),
    ]


def test_trigrams_find_parts_of_words(index):
    assert set(paths(index, index.search("teig", 10))) == {"kitchen/weizensauerteig.md"}


def test_diacritics_are_folded(index):
    assert paths(index, index.search("parmane", 10)) == ["garden/apfelbaum-goldparmäne.md"]


def test_title_outranks_body():
    index = build({**PAGES, "homelab/other.md": "# Other\n\n## Notes\nports ports ports ports\n"})
    assert paths(index, index.search("ports", 10))[0] == "homelab/ports.md"
    assert paths(index, index.search("staude", 10)) == ["garden/lavendel.md"]  # tags are indexed


@pytest.mark.parametrize(
    ("query", "found"),
    [
        ('AND OR NOT ( "', set()),  # a syntax error as FTS; as words, no page has them
        ('teig") OR body:*', {"kitchen/weizensauerteig.md"}),  # no column filter: "body:*" is a word of its own
        # NOT excludes nothing: the sonnig pages come too
        ("ports NOT sonnig", {"homelab/ports.md", "garden/apfelbaum-goldparmäne.md", "garden/lavendel.md"}),
        ("NEAR(a b)", set()),
        ("a b", set()),
        ("", set()),
    ],
)
def test_fts_syntax_is_neutralized(index, query, found):
    assert {*paths(index, index.search(query, 10))} == found  # never raises: operators are plain words


def test_fts_query_quotes_words():
    assert fts_query('Sauer"teig NOT ab') == '"Sauer""teig" OR "NOT"'
    assert fts_query("a b") == ""


def test_fts_query_caps_and_dedupes_words():
    words = [f"word{i:02d}" for i in range(40)]
    assert fts_query(" ".join(words)).split(" OR ") == [f'"{w}"' for w in words[:32]]
    assert fts_query("ports ports teig ports") == '"ports" OR "teig"'


def test_fts_query_cuts_long_words():
    long = "erv" * 10_000  # every trigram of it occurs in "server": uncut, one such word took seconds and 300 MB
    assert fts_query(long) == f'"{long[:64]}"'
    assert fts_query(f"{long}a {long}b") == f'"{long[:64]}"'  # the same after cutting: one term


def test_a_word_longer_than_the_cut_still_finds_its_page():
    token = "".join(f"n{i:02d}" for i in range(30))  # one word of 90 characters
    index = build({**PAGES, "homelab/token.md": f"# Token\n\n## Value\n{token}\n"})
    assert paths(index, index.search(f"{token}-tail", 10)) == ["homelab/token.md"]  # found by its first 64


@pytest.mark.parametrize("query", ["por\x00ts ports", "ab\ud800cd ports"])
def test_unencodable_input_does_not_raise(index, query):
    assert {*paths(index, index.search(query, 5))} == {"homelab/ports.md"}


@pytest.mark.parametrize("query", ["ports?", "(ports)", "ports,", '"ports"'])
def test_punctuation_around_words_is_ignored(index, query):
    assert {*paths(index, index.search(query, 10))} == {"homelab/ports.md"}


def test_dotted_tokens_stay_whole():
    index = build({"homelab/hosts.md": "# Hosts\n\n## TEI\nreachable at 192.0.2.10\n"})
    assert fts_query("(192.0.2.10)?") == '"192.0.2.10"'
    assert paths(index, index.search("192.0.2.10.", 5)) == ["homelab/hosts.md"]


def test_a_dropped_index_closes_its_database():
    gc.collect()  # warnings for connections dropped by earlier tests must not count here
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        build(PAGES)  # dropped at once; a dropped in-memory connection is not freed otherwise
        gc.collect()
    assert not [w for w in caught if "unclosed database" in str(w.message)]


def test_limit(index):
    assert len(index.search("sonnig", 1)) == 1
