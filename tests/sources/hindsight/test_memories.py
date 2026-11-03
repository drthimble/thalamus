import pytest

from knowledge_proxy.sources.hindsight.memories import evidence_items, linked_items, memory_item


def test_memory_item_maps_fields():
    item = memory_item(
        {
            "id": "abc",
            "text": "Thimo picked option A.",
            "fact_type": "world",
            "occurred_start": None,
            "mentioned_at": "2026-06-06T20:29:29+00:00",
            "document_id": "claude-code:x",
            "tags": ["a", "b"],
        }
    )
    assert item.ref == "abc"
    assert item.content == "Thimo picked option A."
    assert item.meta == {"type": "world", "date": "2026-06-06", "tags": "a, b", "document": "claude-code:x"}


@pytest.mark.parametrize(
    ("start", "meta"),
    [
        ("2026-05-17T00:00:00+00:00", {"type": "observation", "date": "2026-05-17", "updated": "2026-07-06"}),
        (None, {"type": "observation", "date": "2026-07-06", "updated": "2026-07-06"}),
    ],
)
def test_memory_item_shows_when_an_observation_was_last_updated(start, meta):
    # Hindsight dates an observation by the period it covers and stamps mentioned_at when it refines it
    memory = {"id": "o", "text": "t", "fact_type": "observation", "occurred_start": start}
    assert memory_item({**memory, "mentioned_at": "2026-07-06T21:04:32+00:00"}).meta == meta


def test_memory_item_tolerates_odd_values():
    item = memory_item({"id": None, "text": None, "tags": ["a", None, 3], "occurred_start": 20260101, "fact_type": None})
    assert item.ref == ""
    assert item.content == ""
    assert item.meta == {"date": "20260101", "tags": "a, 3"}
    assert memory_item({"id": "x", "text": "t", "tags": "abc"}).meta == {}


def test_memory_item_prefers_occurred_start():
    item = memory_item(
        {"id": "x", "text": "t", "occurred_start": "2025-01-02T00:00:00Z", "mentioned_at": "2026-06-06T00:00:00Z"}
    )
    assert item.meta["date"] == "2025-01-02"


def test_memory_item_adds_until_mentioned_and_context():
    item = memory_item(
        {
            "id": "f",
            "text": "t",
            "fact_type": "world",
            "occurred_start": "2026-07-01T00:00:00+00:00",
            "occurred_end": "2026-10-14T00:00:00+00:00",
            "mentioned_at": "2026-07-09T12:00:00+00:00",
            "context": "  LiteLLM test  ",
            "document_id": "claude-chat:abc",
        }
    )
    assert item.meta == {
        "type": "world",
        "date": "2026-07-01",
        "until": "2026-10-14",
        "mentioned": "2026-07-09",
        "document": "claude-chat:abc",
        "context": "LiteLLM test",
    }


@pytest.mark.parametrize(
    ("memory", "absent"),
    [
        ({"fact_type": "world", "mentioned_at": "2026-07-09T00:00:00Z"}, "mentioned"),  # date is the mention already
        (
            {"fact_type": "world", "occurred_start": "2026-07-09T08:00:00Z", "mentioned_at": "2026-07-09T20:00:00Z"},
            "mentioned",
        ),
        (
            {"fact_type": "observation", "occurred_start": "2026-05-17T00:00:00Z", "mentioned_at": "2026-07-06T00:00:00Z"},
            "mentioned",
        ),
        ({"fact_type": "world", "context": "   "}, "context"),
        ({"fact_type": "world", "occurred_end": None}, "until"),
    ],
    ids=["no-event-date", "same-day", "observation-has-updated", "blank-context", "no-end"],
)
def test_memory_item_leaves_out_what_says_nothing(memory, absent):
    assert absent not in memory_item({"id": "x", "text": "t", **memory}).meta


OBS_A = {"id": "o-a", "text": "A", "fact_type": "observation", "source_fact_ids": ["f-1", "f-2"]}
OBS_B = {"id": "o-b", "text": "B", "fact_type": "observation", "source_fact_ids": ["f-2", "w-1", "f-gone"]}
WORLD = {"id": "w-1", "text": "W", "fact_type": "world"}
FACTS = {
    "f-1": {"id": "f-1", "text": "one", "fact_type": "world", "document_id": "claude-code:x"},
    "f-2": {"id": "f-2", "text": "two", "fact_type": "experience"},
    "w-1": {"id": "w-1", "text": "W", "fact_type": "world"},
}


def test_linked_items_link_observations_and_their_facts():
    items = linked_items([OBS_A, OBS_B, WORLD], FACTS)
    assert [i.ref for i in items] == ["o-a", "o-b", "w-1", "f-1", "f-2"]
    meta = {i.ref: i.meta for i in items}
    assert meta["o-a"]["sources"] == "f-1, f-2"
    assert meta["o-b"]["sources"] == "f-2, w-1, f-gone"  # every id Hindsight names, also one it did not return
    assert (meta["f-1"]["source_of"], meta["f-2"]["source_of"]) == ("o-a", "o-a, o-b")
    assert meta["w-1"]["source_of"] == "o-b"  # also a result: shown once, as the result
    assert meta["f-1"]["document"] == "claude-code:x"


@pytest.mark.parametrize("facts", [None, {}, "odd", {"f-1": "not a dict"}])
def test_linked_items_without_returned_facts_keep_the_ids(facts):
    items = linked_items([OBS_A], facts)
    assert [(i.ref, i.meta["sources"]) for i in items] == [("o-a", "f-1, f-2")]


def test_linked_items_ignore_odd_source_lists():
    items = linked_items([{**OBS_A, "source_fact_ids": None}, {**OBS_B, "source_fact_ids": "f-1"}, "junk"], FACTS)
    assert [i.ref for i in items] == ["o-a", "o-b"]
    assert not any("sources" in i.meta for i in items)


BASED_ON = {
    "world": [{"id": "w-1", "text": "world fact", "fact_type": "world", "document_id": "claude-chat:abc"}],
    "experience": [],
    "observation": [
        {"id": "o-1", "text": "obs", "fact_type": "observation"},
        {"id": "w-1", "text": "same id again", "fact_type": "world"},
    ],
    "mental-models": [{"id": "homelab-arch", "text": "Homelab Architecture: ## Host", "fact_type": "mental-models"}],
    "directives": [{"id": "d-1", "name": "Currency over staleness", "content": "Prefer recent facts."}],
    "future-kind": [{"id": "x-1", "text": "a later group", "fact_type": "future"}],
}


def test_evidence_items_map_every_memory_but_directives():
    items = evidence_items(BASED_ON)
    assert [(i.ref, i.synthesized) for i in items] == [
        ("w-1", False),
        ("o-1", False),
        ("homelab-arch", True),
        ("x-1", False),
    ]
    assert items[0].meta["document"] == "claude-chat:abc"
    assert items[2].meta["type"] == "mental-models"


@pytest.mark.parametrize("based_on", [None, "odd", {"world": None}, {"world": ["junk", {"text": "no id"}]}])
def test_evidence_items_tolerate_odd_shapes(based_on):
    assert evidence_items(based_on) == []


@pytest.mark.parametrize("fact", [{"text": "no id", "fact_type": "world"}, {"id": "other", "text": "t"}])
def test_linked_items_name_a_fact_by_the_id_the_observation_lists(fact):
    items = linked_items([OBS_A], {"f-1": fact})
    assert [i.ref for i in items] == ["o-a", "f-1"]  # the ref an agent follows from sources


def test_linked_items_link_no_observation_without_an_id():
    items = linked_items([{**OBS_A, "id": None}, OBS_B], FACTS)
    meta = {i.ref: i.meta for i in items}
    assert meta["f-2"]["source_of"] == "o-b"  # no empty ref in the list
    assert "source_of" not in meta["f-1"]  # cited only by the observation without an id


def test_evidence_items_skip_entries_without_text():
    assert evidence_items({"rules": [{"id": "r-1", "name": "n", "content": "c"}], "world": [{"id": "w", "text": " "}]}) == []
