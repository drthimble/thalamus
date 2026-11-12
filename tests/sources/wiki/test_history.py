from datetime import date, datetime, timezone

import pytest

from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.wiki.history import WikiHistory, day_end, day_start, local_time, parse_when
from knowledge_proxy.sources.wiki.repo import Git, WikiMirror

pytestmark = pytest.mark.usefixtures("utc_tz")


async def fresh_history(remote, tmp_path) -> tuple[WikiHistory, str]:
    """A new mirror of `remote`, synced, and a WikiHistory over it plus the commit it serves."""
    mirror = WikiMirror("facts_wiki", remote.url, "main", tmp_path / "mirror", Git(tmp_path / "home"), 60.0)
    await mirror.ensure()
    return WikiHistory(mirror, ["_*.md", "**/_*.md"]), mirror.head


@pytest.fixture
async def served(history_remote, tmp_path):
    return await fresh_history(history_remote, tmp_path)


@pytest.fixture
def hist(served) -> WikiHistory:
    return served[0]


@pytest.fixture
def head(served) -> str:
    return served[1]


@pytest.fixture
def ids(history_remote) -> dict[str, str]:
    return history_remote.ids


def test_parse_when():
    assert parse_when("2026-11-02", "at") == date(2026, 11, 2)
    assert parse_when("ABCDEF1", "at") == "abcdef1"
    for bad in ["2026-13-01", "howto", "abc", "2026-11-2", "g" * 7]:
        with pytest.raises(SourceError, match=r"^at must be a date \(YYYY-MM-DD\) or a commit id"):
            parse_when(bad, "at")
    with pytest.raises(SourceError, match=r"^since must be a date \(YYYY-MM-DD\)$"):
        parse_when("abcdef1", "since", commits=False)


def test_day_bounds_are_local():
    assert day_start(date(2026, 11, 2)) == datetime(2026, 11, 2, 0, 0, 0, tzinfo=timezone.utc)
    assert day_end(date(2026, 11, 2)) == datetime(2026, 11, 2, 23, 59, 59, tzinfo=timezone.utc)


async def test_resolve_dates(hist, head, ids):
    assert head == ids["H8"]
    assert (await hist.resolve(head, date(2026, 11, 2))).commit == ids["H3"]  # two commits that day: the later
    assert (await hist.resolve(head, date(2026, 11, 3))).commit == ids["H3"]  # H4/H5 are not on the first-parent line
    assert (await hist.resolve(head, date(2026, 11, 5))).commit == ids["H7"]
    v = await hist.resolve(head, date(2030, 1, 1))
    assert v.commit == head and local_time(v.date) == "2026-11-06 12:00"
    too_early = r"^no version on or before 2026-10-31: the wiki's first commit is of 2026-11-01$"
    with pytest.raises(SourceError, match=too_early):
        await hist.resolve(head, date(2026, 10, 31))


async def test_resolve_commit_ids(hist, head, ids):
    short = parse_when(ids["H5"][:7].upper(), "at")  # upper case is fine
    assert (await hist.resolve(head, short)).commit == ids["H5"]  # a merged PR commit counts
    assert (await hist.resolve(head, ids["H3"])).commit == ids["H3"]
    with pytest.raises(SourceError, match="^commit not found in the history of this wiki: deadbeef$"):
        await hist.resolve(head, "deadbeef")
    with pytest.raises(SourceError, match="^commit not found in the history of this wiki: "):
        await hist.resolve(ids["H3"], ids["H8"])  # not in the history of the given head


async def test_page_at_and_names(hist, head, ids):
    assert "Use caddy for TLS." in await hist.page_at(ids["H3"], "guide.md")
    assert await hist.page_at(ids["H3"], "howto/guide.md") is None
    assert await hist.page_at(ids["H1"], "link.md") is None  # a symlink is no page
    assert await hist.name_at(head, ids["H3"], "howto/guide.md") == "guide.md"
    assert await hist.name_at(head, ids["H1"], "howto/guide.md") == "guide.md"
    assert await hist.name_at(head, ids["H1"], "howto/never.md") is None
    assert await hist.blob_id(ids["H3"], "guide.md") != await hist.blob_id(head, "howto/guide.md")
    assert local_time((await hist.first_version(head, "howto/later.md")).date) == "2026-11-04 12:00"
