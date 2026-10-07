import pytest

from knowledge_proxy.sources.wiki.index import SectionIndex, fts_query
from knowledge_proxy.sources.wiki.page import parse_page

PAGES = {
    "kitchen/weizensauerteig.md": "# Weizensauerteig\n\n## Zutaten:\n- Mehl\n\n## Zubereitung:\nSauerteig ansetzen.\n",
    "garden/apfelbaum-goldparmäne.md": "# Apfelbaum Goldparmäne\n\n## Facts\n- **Lage**: sonnig\n",
    "garden/lavendel.md": "---\ntags: [staude]\n---\n# Lavendel\n\n## Facts\n- **Lage**: sonnig\n",
    "homelab/ports.md": "# Ports\n\nIntro text.\n\n## Assigned Ports\n- **30008**: TEI\n",
}


@pytest.fixture
def index():
    return SectionIndex({path: parse_page(path, text) for path, text in PAGES.items()})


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


def test_title_outranks_body(index):
    assert paths(index, index.search("ports", 10))[0] == "homelab/ports.md"
    assert paths(index, index.search("staude", 10)) == ["garden/lavendel.md"]  # tags are indexed


@pytest.mark.parametrize("query", ['AND OR NOT ( "', 'teig") OR body:*', "NEAR(a b)", "a b", ""])
def test_fts_syntax_is_neutralized(index, query):
    index.search(query, 10)  # never raises


def test_fts_query_quotes_words():
    assert fts_query('Sauer"teig NOT ab') == '"Sauer""teig" OR "NOT"'
    assert fts_query("a b") == ""


def test_limit(index):
    assert len(index.search("sonnig", 1)) == 1
