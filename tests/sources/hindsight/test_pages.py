import pytest
from fake_hindsight import DEFAULT_PAGES, DEFAULT_TREE, default_page_hits

from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.hindsight.pages import hit_items, page_item, tree_items


def test_tree_items_flatten_pages_with_folder_path():
    items = tree_items({"roots": DEFAULT_TREE})  # Homelab/Network/Ports (stale), empty folder, Stack on top
    assert [i.ref for i in items] == ["kp-ports", "kp-stack"]
    ports, stack = items
    assert (ports.title, ports.content) == ("Ports", "Which ports do the services use?")
    assert ports.meta == {"path": "Homelab / Network", "tags": "homelab", "updated": "2026-10-18", "stale": True}
    assert stack.meta == {"updated": "2026-10-17"}  # top level, no tags, is_stale false: nothing else
    assert not ports.synthesized


def test_tree_items_skip_unknown_kinds_and_non_dicts():
    roots = [{"id": "x", "kind": "link", "name": "X"}, "junk", {"id": "kp-a", "kind": "page", "name": "A"}]
    assert [i.ref for i in tree_items({"roots": roots})] == ["kp-a"]


def test_tree_items_tolerate_a_page_without_refresh():
    page = {"id": "kp-new", "kind": "page", "name": "New", "description": None, "tags": None, "timestamp": None}
    [item] = tree_items({"roots": [page]})
    assert (item.content, item.meta) == ("", {})


def test_tree_items_of_an_empty_base():
    assert tree_items({"roots": []}) == []


@pytest.mark.parametrize("data", [{}, {"roots": None}, {"roots": "x"}])
def test_tree_items_reject_a_missing_tree(data):
    with pytest.raises(SourceError, match="hindsight get_knowledge_base_tree returned no tree"):
        tree_items(data)


def test_hit_items_map_snippet_question_and_date():
    [item] = hit_items({"results": default_page_hits("q"), "total": 1})
    assert (item.ref, item.title, item.content) == ("kp-ports", "Ports", "Ports about q")
    assert item.synthesized
    assert item.meta == {"question": "Which ports do the services use?", "updated": "2026-10-18"}  # no score


@pytest.mark.parametrize("data", [{}, {"results": None}])
def test_hit_items_reject_a_missing_list(data):
    with pytest.raises(SourceError, match="hindsight search_knowledge_base returned no result list"):
        hit_items(data)


def test_page_item_keeps_the_markdown():
    item = page_item(DEFAULT_PAGES["kp-ports"])
    assert (item.ref, item.title) == ("kp-ports", "Ports")
    assert item.content.startswith("---\nid: kp-ports")
    assert item.synthesized
    assert item.meta == {"updated": "2026-10-18"}


@pytest.mark.parametrize("data", [{}, {"id": "kp-a", "markdown": None}, {"markdown": "x"}])
def test_page_item_rejects_a_result_without_page(data):
    with pytest.raises(SourceError, match="hindsight get_knowledge_page returned no page"):
        page_item(data)
