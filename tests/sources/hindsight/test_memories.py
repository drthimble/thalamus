import pytest

from knowledge_proxy.sources.hindsight.memories import memory_item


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
