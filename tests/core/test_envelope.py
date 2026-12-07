from datetime import UTC, datetime

from thalamus.core.envelope import Envelope, Item, Notice, Trust, worst


def test_trust_ranks_follow_the_ladder():
    assert [t.rank for t in Trust] == [1, 2, 3, 4, 5]
    assert [t.value for t in Trust] == ["curated", "selected", "conversational", "unverified", "external"]
    assert f"{Trust.CURATED}" == "curated"
    assert Trust.CURATED.rank == 1
    assert Trust.EXTERNAL.rank == 5


def test_worst_picks_the_less_trustworthy_level():
    assert worst(Trust.CURATED, Trust.UNVERIFIED) is Trust.UNVERIFIED
    assert worst(Trust.EXTERNAL, Trust.CURATED) is Trust.EXTERNAL


def test_item_can_downgrade_but_never_upgrade():
    env = Envelope(
        source="facts_wiki",
        trust=Trust.CURATED,
        items=[Item(ref="a.md", content="x", trust=Trust.UNVERIFIED, trust_reason="draft")],
    )
    item = env.to_dict()["items"][0]
    assert item["trust"] == {"level": "unverified", "rank": 4}
    assert item["trust_reason"] == "draft"

    env = Envelope(
        source="agent_wiki",
        trust=Trust.UNVERIFIED,
        items=[Item(ref="b.md", content="y", trust=Trust.CURATED, trust_reason="claims curated")],
    )
    item = env.to_dict()["items"][0]
    assert "trust" not in item  # the source's trust applies; the item's claim is ignored
    assert "trust_reason" not in item


def test_to_dict_shape():
    ts = datetime(2026, 10, 5, 10, 12, tzinfo=UTC)
    env = Envelope(
        source="hindsight",
        trust=Trust.CONVERSATIONAL,
        stale=True,
        as_of=ts,
        warnings=[Notice("upstream_drift", "update due"), Notice("source_failed", "beta: failed", "beta")],
        items=[
            Item(ref="m1", content="c", title="T", url="https://x", synthesized=True, meta={"k": 1}),
            Item(ref="", content="", title="", url=""),
        ],
    )
    d = env.to_dict()
    assert d["source"] == "hindsight"
    assert d["trust"] == {"level": "conversational", "rank": 3}
    assert d["freshness"] == {"as_of": "2026-10-05T10:12:00+00:00", "stale": True}
    assert d["warnings"] == [  # `source` only where a notice names one
        {"code": "upstream_drift", "message": "update due"},
        {"code": "source_failed", "message": "beta: failed", "source": "beta"},
    ]
    assert d["items"] == [
        {"ref": "m1", "title": "T", "content": "c", "url": "https://x", "synthesized": True, "meta": {"k": 1}},
        {"ref": "", "content": ""},  # like the text form: empty fields and the source's own trust are left out
    ]


def test_effective_trust_of_an_item():
    env = Envelope(source="facts_wiki", trust=Trust.CURATED)
    assert env.effective(Item(ref="a", content="x")) == (Trust.CURATED, None)
    assert env.effective(Item(ref="a", content="x", trust=Trust.UNVERIFIED, trust_reason="draft")) == (
        Trust.UNVERIFIED,
        "draft",
    )
    low = Envelope(source="agent_wiki", trust=Trust.UNVERIFIED)
    assert low.effective(Item(ref="b", content="y", trust=Trust.CURATED, trust_reason="claims curated")) == (
        Trust.UNVERIFIED,
        None,
    )


def test_mixed_envelope_keeps_the_trust_of_each_item():
    env = Envelope(
        source="memory_search_all",
        trust=None,
        items=[
            Item(ref="a.md", content="x", trust=Trust.CURATED),
            Item(ref="b.md", content="y", trust=Trust.UNVERIFIED, trust_reason="draft"),
        ],
    )
    d = env.to_dict()
    assert d["trust"] is None
    levels = [(i["trust"]["level"], i.get("trust_reason")) for i in d["items"]]
    assert levels == [("curated", None), ("unverified", "draft")]
    assert "trust_reason" not in d["items"][0]


def test_an_item_without_trust_in_an_envelope_without_one_carries_none():
    """A tool's own report (a wiki check, a commit) is no statement of the source: it has no trust."""
    env = Envelope(source="facts_wiki", trust=None, items=[Item(ref="c", content="z")])
    assert env.effective(env.items[0]) == (None, None)
    assert env.to_dict()["items"] == [{"ref": "c", "content": "z"}]
