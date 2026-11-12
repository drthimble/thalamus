import re
import time
from datetime import UTC, date, datetime

import pytest

from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.wiki.history import (
    BODY_LINES,
    ENTRY_LINES,
    MAX_MERGED,
    MAX_PAGES,
    UNAVAILABLE,
    Entry,
    Version,
    WikiHistory,
    cap_pages,
    cut,
    day_end,
    day_start,
    local_time,
    parse_when,
    pickaxe_args,
    spend,
)
from knowledge_proxy.sources.wiki.repo import Git, GitError, WikiMirror

pytestmark = pytest.mark.usefixtures("utc_tz")


async def fresh_history(remote, tmp_path) -> tuple[WikiHistory, str]:
    """A new mirror of `remote`, synced, and a WikiHistory over it plus the commit it serves."""
    mirror = WikiMirror("facts_wiki", remote.url, "main", tmp_path / "mirror", Git(tmp_path / "home"), 60.0)
    await mirror.ensure()
    return WikiHistory(mirror, ["_*.md", "**/_*.md"]), mirror.head


def host(name: str, ram: str, extra: str = "") -> str:
    """Host pages alike enough for git to see a copy of one in another."""
    front = "---\ntype: fact\nupdated: 2026-10-01\n---\n"
    return f"{front}# Host {name}\n\n## Facts\n- **CPU**: M4\n- **RAM**: {ram}\n{extra}"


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
    assert day_start(date(2026, 11, 2)) == datetime(2026, 11, 2, 0, 0, 0, tzinfo=UTC)
    assert day_end(date(2026, 11, 2)) == datetime(2026, 11, 2, 23, 59, 59, tzinfo=UTC)


def test_day_bounds_follow_the_time_zone_of_the_process():
    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("TZ", "Europe/Berlin")
            time.tzset()
            winter = day_start(date(2026, 11, 1)), day_end(date(2026, 11, 1))  # CET, UTC+1
            summer = day_start(date(2026, 7, 1)), day_end(date(2026, 7, 1))  # CEST, UTC+2
    finally:
        time.tzset()  # back to the zone of `utc_tz`
    assert winter == (datetime(2026, 10, 31, 23, tzinfo=UTC), datetime(2026, 11, 1, 22, 59, 59, tzinfo=UTC))
    assert summer == (datetime(2026, 6, 30, 22, tzinfo=UTC), datetime(2026, 7, 1, 21, 59, 59, tzinfo=UTC))
    assert day_end(date(2026, 11, 1)) == datetime(2026, 11, 1, 23, 59, 59, tzinfo=UTC)  # UTC again


def test_day_bounds_stay_in_the_years_git_reads():
    for day, inside in [(date(1, 1, 1), date(1970, 1, 2)), (date(9999, 12, 31), date(2099, 12, 31))]:
        assert day_start(day) == datetime(inside.year, inside.month, inside.day, tzinfo=UTC)
        assert day_end(day) == datetime(inside.year, inside.month, inside.day, 23, 59, 59, tzinfo=UTC)


async def test_resolve_dates(hist, head, ids):
    assert head == ids["H8"]
    assert (await hist.resolve(head, date(2026, 11, 2))).commit == ids["H3"]  # two commits that day: the later
    assert (await hist.resolve(head, date(2026, 11, 3))).commit == ids["H3"]  # H4/H5 are not on the first-parent line
    assert (await hist.resolve(head, date(2026, 11, 5))).commit == ids["H7"]
    v = await hist.resolve(head, date(2030, 1, 1))
    assert v.commit == head and local_time(v.date) == "2026-11-06 12:00"
    for late in (date(2100, 1, 1), date(9999, 12, 31)):  # git reads no date from 2100 on
        assert (await hist.resolve(head, late)).commit == head
    for early in ("2026-10-31", "0001-01-01"):
        too_early = rf"^no version on or before {early}: the wiki's first commit is of 2026-11-01$"
        with pytest.raises(SourceError, match=too_early):
            await hist.resolve(head, date.fromisoformat(early))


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


async def test_page_paths_are_no_pathspecs(history_remote, tmp_path):
    plain = history_remote.commit("plain name", {"ab.md": "# AB\n"})
    brackets = history_remote.commit("brackets", {"a[b].md": "# A[b]\n\n## Body\nBrackets in the name.\n"})
    history_remote.rename("a[b].md", "c[d].md")
    hist, head = await fresh_history(history_remote, tmp_path)
    assert (await hist.first_version(head, "a[b].md")).commit == brackets  # the glob a[b].md would match ab.md too
    assert (await hist.first_version(head, "ab.md")).commit == plain
    assert "Brackets in the name." in await hist.page_at(brackets, "a[b].md")
    assert await hist.name_at(head, brackets, "c[d].md") == "a[b].md"
    for magic in (":!nothere.md", "*.md", ":(glob)**/*.md"):
        assert await hist.first_version(head, magic) is None
        assert await hist.name_at(head, brackets, magic) is None


async def test_page_log_lists_landed_changes_with_merged_commits(hist, head, ids):
    entries, more, _ = await hist.page_log(head, "howto/guide.md", None, None, 10)
    assert [e.commit for e in entries] == [ids["H7"], ids["H3"], ids["H2"], ids["H1"]] and not more
    merge, drop, _, first = entries
    assert merge.subject == "Merge pull request 'move guide' (#1) from kp/desktop/move-guide into main"
    assert merge.pages == ["howto/guide.md (renamed from guide.md)"]
    assert merge.merged == [
        f"{ids['H5'][:10]} Test: edit guide",
        f"{ids['H4'][:10]} Test: move guide (Client: desktop)",
    ]
    assert "+- step 11: reload caddy" in merge.diff
    assert (drop.client, drop.body, drop.author) == ("pipeline", "Summarised from chat 42.", "Test")
    assert {"-Use nginx for TLS termination.", "+Use caddy for TLS."} <= set(drop.diff)
    assert drop.diff[0] == "=== guide.md (modified)" and first.pages == ["guide.md (created)"]
    assert local_time(drop.date) == "2026-11-02 16:00"


async def test_page_log_of_a_deleted_page(hist, head, ids):
    entries, _, _ = await hist.page_log(head, "notes/x.md", None, None, 10)
    assert [(e.commit, e.pages) for e in entries] == [
        (ids["H8"], ["notes/x.md (deleted)"]),
        (ids["H6"], ["notes/x.md (modified)"]),
        (ids["H1"], ["notes/x.md (created)"]),
    ]


async def test_page_log_filters_and_pages(hist, head, ids):
    since, _, _ = await hist.page_log(head, "howto/guide.md", date(2026, 11, 2), None, 10)
    assert [e.commit for e in since] == [ids["H7"], ids["H3"], ids["H2"]]
    until, _, _ = await hist.page_log(head, "howto/guide.md", None, date(2026, 11, 2), 10)
    assert [e.commit for e in until] == [ids["H3"], ids["H2"], ids["H1"]]
    first, more, _ = await hist.page_log(head, "howto/guide.md", None, None, 1)
    assert [e.commit for e in first] == [ids["H7"]] and more
    nxt, _, _ = await hist.page_log(head, "howto/guide.md", None, ids["H3"], 1)  # same-day neighbour of H3
    assert [e.commit for e in nxt] == [ids["H2"]]
    root, more, _ = await hist.page_log(head, "howto/guide.md", None, ids["H1"], 10)
    assert root == [] and not more


async def test_page_log_until_must_be_on_the_main_line(hist, head, ids):
    merged = await hist.page_log(head, "howto/guide.md", None, ids["H7"], 10)  # a merge is on the main line
    assert [e.commit for e in merged[0]] == [ids["H3"], ids["H2"], ids["H1"]]
    off = r"^until must be a commit on the wiki's main line \(the commit of an entry, not a merged one\)$"
    with pytest.raises(SourceError, match=off):
        await hist.page_log(head, "howto/guide.md", None, ids["H5"], 10)  # a commit of the merged pull request


async def test_page_log_ends_where_the_page_begins(history_remote, tmp_path):
    r = history_remote
    r.commit("add a", {"homelab/a.md": host("A", "16 GB")}, when="2026-11-07T10:00:00+00:00")
    r.commit("edit a", {"homelab/a.md": host("A", "32 GB")}, when="2026-11-07T11:00:00+00:00")
    b1 = r.commit("add b", {"homelab/b.md": host("B", "24 GB")}, when="2026-11-07T12:00:00+00:00")
    b2 = r.commit("edit b", {"homelab/b.md": host("B", "64 GB")}, when="2026-11-07T13:00:00+00:00")
    r.commit("add x", {"x.md": "# X\n\n## Body\nThe first page of this name.\n"}, when="2026-11-08T10:00:00+00:00")
    r.rename("x.md", "y.md", when="2026-11-08T11:00:00+00:00")
    x3 = r.commit("new x", {"x.md": "# Another X\n\nNothing alike.\n"}, when="2026-11-08T12:00:00+00:00")
    hist, head = await fresh_history(r, tmp_path)
    entries, more, again = await hist.page_log(head, "homelab/b.md", None, None, 10)  # without a.md's commits
    copied = "homelab/b.md (copied from homelab/a.md)"
    assert [(e.commit, e.pages) for e in entries] == [(b2, ["homelab/b.md (modified)"]), (b1, [copied])] and not more
    assert again is None  # a copy is no earlier page of this name
    assert entries[1].diff[:3] == [f"=== {copied}", "@@ -0,0 +1,9 @@", "+---"]
    first, more, _ = await hist.page_log(head, "homelab/b.md", None, None, 1)
    assert [e.commit for e in first] == [b2] and more
    rest, more, _ = await hist.page_log(head, "homelab/b.md", None, b2, 1)
    assert [e.commit for e in rest] == [b1] and not more
    reused, more, again = await hist.page_log(head, "x.md", None, None, 10)  # the earlier page of this name is y.md
    assert [(e.commit, e.pages) for e in reused] == [(x3, ["x.md (created)"])] and not more and again.commit == x3


async def test_logs_name_the_creation_that_ends_a_reused_name(reused_name_remote, tmp_path):
    add, edit, drop, restore = (reused_name_remote.ids[k] for k in ("add", "edit", "drop", "restore"))
    hist, head = await fresh_history(reused_name_remote, tmp_path)
    again = Version(restore, datetime(2026, 11, 4, 12, tzinfo=UTC))
    page = await hist.page_log(head, "x.md", None, None, 10)
    assert ([e.commit for e in page.entries], page.more, page.created_again) == ([restore], False, again)
    text = await hist.text_log(head, "edited", "x.md", None, None, 10)
    assert ([e.commit for e in text.entries], text.more, text.created_again) == ([restore], False, again)
    earlier = await hist.page_log(head, "x.md", None, restore, 10)  # the earlier page's own life
    assert ([e.commit for e in earlier.entries], earlier.created_again) == ([drop, edit, add], None)
    earlier = await hist.text_log(head, "edited", "x.md", None, restore, 10)
    assert ([e.commit for e in earlier.entries], earlier.created_again) == ([drop, edit], None)
    assert (await hist.text_log(head, "edited", None, None, None, 10)).created_again is None  # no page, no life


async def test_logs_name_no_earlier_page_that_had_another_name(empty_remote, tmp_path):
    r = empty_remote
    r.commit("add y", {"y.md": "# Y\n\n## Body\nfirst life\n"}, when="2026-11-01T12:00:00+00:00")
    r.commit("drop y", delete=["y.md"], when="2026-11-02T12:00:00+00:00")
    again = r.commit("new y", {"y.md": "# Y\n\n## Body\nsecond life\n"}, when="2026-11-03T12:00:00+00:00")
    moved = r.rename("y.md", "x.md", when="2026-11-04T12:00:00+00:00")
    hist, head = await fresh_history(r, tmp_path)
    # the earlier page was y.md, never x.md: "x.md was created again … until=" would lead to nothing
    page = await hist.page_log(head, "x.md", None, None, 10)
    assert ([e.commit for e in page.entries], page.more, page.created_again) == ([moved, again], False, None)
    text = await hist.text_log(head, "life", "x.md", None, None, 10)
    assert ([e.commit for e in text.entries], text.created_again) == ([again], None)


async def test_page_log_keeps_umlaut_paths(hist, head, ids):
    entries, _, _ = await hist.page_log(head, "notes/größe.md", None, None, 10)
    assert entries[0].pages == ["notes/größe.md (created)"] and entries[0].diff[0] == "=== notes/größe.md (created)"


async def test_page_log_stops_at_the_given_head(hist, ids):
    entries, _, _ = await hist.page_log(ids["H3"], "guide.md", None, None, 10)
    assert [e.commit for e in entries] == [ids["H3"], ids["H2"], ids["H1"]]


async def test_page_log_until_a_day_after_a_deletion(history_remote, tmp_path):
    ids = history_remote.ids
    later = {"howto/later.md": "# Later\n\n## Body\nChanged.\n"}
    history_remote.commit("later", later, when="2026-11-07T12:00:00+00:00")
    hist, head = await fresh_history(history_remote, tmp_path)
    entries = (await hist.page_log(head, "notes/x.md", None, date(2026, 11, 6), 10)).entries  # gone on that day
    assert [e.commit for e in entries] == [ids["H8"], ids["H6"], ids["H1"]]


async def test_page_log_cuts_long_entries(history_remote, tmp_path):
    history_remote.git("checkout", "--quiet", "-b", "bulk")
    for i in range(MAX_MERGED + 1):
        page = {"long.md": "# Long\n\n" + f"line {i}\n" * 70}
        history_remote.commit(f"step {i}", page, when=f"2026-11-07T1{i}:00:00+00:00")
    reasons = "\n".join(f"reason {i}" for i in range(30))
    merge = history_remote.merge("bulk", f"merge bulk\n\n{reasons}\n\nClient: pipeline", "2026-11-08T12:00:00+00:00")
    hist, head = await fresh_history(history_remote, tmp_path)
    (entry,), more, _ = await hist.page_log(head, "long.md", None, None, 10)
    assert (entry.commit, entry.client, more) == (merge, "pipeline", False)
    assert len(entry.merged) == MAX_MERGED + 1 and entry.merged[-1] == "… and 1 more"
    assert entry.merged[0].endswith(" Test: step 5")
    body = entry.body.split("\n")
    assert len(body) == BODY_LINES and body[-2] == "reason 18" and body[-1] == "… 11 more lines"
    assert entry.diff[:2] == ["=== long.md (created)", "@@ -0,0 +1,72 @@"] and len(entry.diff) == ENTRY_LINES + 1
    assert entry.diff[-1] == f"… 14 more lines; read the version with at={merge[:10]}"


def test_cut():
    assert cut(["a", "b"], 2, "0123456789abc") == ["a", "b"]
    rest = "… 1 more lines; read the version with at=0123456789"
    assert cut(["a", "b", "c"], 2, "0123456789abc") == ["a", "b", rest]


def test_cap_pages():
    labels = [f"p{i:02}.md (text added)" for i in range(MAX_PAGES)]
    assert cap_pages(labels) == labels
    assert cap_pages([*labels, "x.md (text removed)", "y.md (text changed)"]) == [*labels, "… and 2 more pages"]


async def test_text_log_finds_added_and_removed_text(hist, head, ids):
    entries, more, _ = await hist.text_log(head, "NGINX", None, None, None, 10)
    assert [(e.commit, e.pages) for e in entries] == [
        (ids["H8"], ["notes/x.md (text removed)"]),
        (ids["H3"], ["guide.md (text removed)"]),
        (ids["H1"], ["guide.md (text added)", "notes/x.md (text added)"]),  # _template.md is ignored
    ] and not more
    assert "-Use nginx for TLS termination." in entries[1].diff
    assert all("step 5" not in line for line in entries[1].diff)  # only hunks with the text


async def test_text_log_through_merges_renames_and_deletions(hist, head, ids):
    merged, _, _ = await hist.text_log(head, "caddy", None, None, None, 10)  # the merge renames guide.md, adds a caddy
    assert [(e.commit, e.pages) for e in merged] == [
        (ids["H7"], ["howto/guide.md (text added)"]),
        (ids["H3"], ["guide.md (text added)"]),
    ]
    assert merged[0].merged[0].endswith("Test: edit guide") and "+- step 11: reload caddy" in merged[0].diff
    moved, more, _ = await hist.text_log(head, "keep the config", None, None, None, 1)  # a rename alone is no entry
    assert [(e.commit, e.pages) for e in moved] == [(ids["H1"], ["guide.md (text added)"])] and not more
    deleted, _, _ = await hist.text_log(head, "nginx", "notes/x.md", None, None, 10)
    assert [(e.commit, e.pages) for e in deleted] == [
        (ids["H8"], ["notes/x.md (text removed)"]),
        (ids["H1"], ["notes/x.md (text added)"]),
    ]


async def test_text_log_on_one_page_follows_its_old_name(hist, head, ids):
    entries, _, _ = await hist.text_log(head, "nginx", "howto/guide.md", None, None, 10)
    assert [e.commit for e in entries] == [ids["H3"], ids["H1"]]


async def test_text_log_searches_an_ignored_page_named_by_path(hist, head, ids):
    listed = await hist.page_log(head, "_template.md", None, None, 10)
    assert [(e.commit, e.pages) for e in listed.entries] == [(ids["H1"], ["_template.md (created)"])]
    found = await hist.text_log(head, "nginx", "_template.md", None, None, 10)  # ignored only in the wiki-wide search
    assert [(e.commit, e.pages) for e in found.entries] == [(ids["H1"], ["_template.md (text added)"])]


async def test_text_log_treats_text_literally(hist, head):
    for text in ["--all", "ngi.x", "n*x"]:
        assert await hist.text_log(head, text, None, None, None, 10) == ([], False, None)


def test_pickaxe_args_spell_out_the_case_of_non_ascii_letters():
    assert pickaxe_args("nginx") == ("-i", "-Snginx")  # ASCII only: a plain fixed text, git folds the case itself
    assert pickaxe_args("goldparmÄne") == ("-i", "--pickaxe-regex", "-Sgoldparm(ä|Ä)ne")
    # regex characters stay literal (`]` and `}` are plain in an extended regex); ß and the capital ẞ find each other
    assert pickaxe_args("Größe (cm). a|b") == ("-i", "--pickaxe-regex", r"-SGr(ö|Ö)(ß|ẞ)e \(cm\)\. a\|b")
    assert pickaxe_args("ä\\[x]{2}^$*+?") == ("-i", "--pickaxe-regex", r"-S(ä|Ä)\\\[x]\{2}\^\$\*\+\?")
    # a titlecase letter keeps its own form; a letter whose other case is ASCII (dotless ı) stays as it is
    assert pickaxe_args("ǅı") == ("-i", "--pickaxe-regex", "-S(ǆ|Ǆ|ǅ)ı")


async def test_text_log_matches_umlaut_text_as_written(history_remote, tmp_path):
    r = history_remote
    lines = [f"- line {i}" for i in range(20)]
    lines[15] = "Masse: 3 kg"
    r.commit("add", {"lager.md": "# Lager\n\n" + "\n".join(lines) + "\n"}, when="2026-11-07T12:00:00+00:00")
    lines[2], lines[15] = "MAẞE (Ä) in cm", "Masse: 4 kg"  # two hunks apart: only the first holds the text
    changed = r.commit("edit", {"lager.md": "# Lager\n\n" + "\n".join(lines) + "\n"}, when="2026-11-08T12:00:00+00:00")
    hist, head = await fresh_history(r, tmp_path)
    for text in ("Maße", "maße (ä)"):  # casefold would also match "Masse", git does not
        (entry,), more, _ = await hist.text_log(head, text, None, None, None, 10)
        assert (entry.commit, entry.pages, more) == (changed, ["lager.md (text added)"], False)
        assert "+MAẞE (Ä) in cm" in entry.diff and not any("Masse" in line for line in entry.diff)
    for text in ("maße [ä]", "maße .ä)"):  # regex characters next to umlauts match only themselves
        assert await hist.text_log(head, text, None, None, None, 10) == ([], False, None)


async def test_text_log_folds_the_case_of_umlauts(history_remote, tmp_path):
    # git runs with LC_ALL=C, where `-i` folds ASCII letters only (in the Alpine container a UTF-8 locale does not help)
    r = history_remote
    page = {"obst.md": "# Obst\n\n## Body\nÄpfel überwintern im Keller.\n"}
    added = r.commit("add", page, when="2026-11-07T12:00:00+00:00")
    removed = r.commit("drop", {"obst.md": "# Obst\n\n## Body\nBirnen.\n"}, when="2026-11-08T12:00:00+00:00")
    hist, head = await fresh_history(r, tmp_path)
    for text in ("äpfel", "ÜBERWINTERN"):
        for path in (None, "obst.md"):
            entries, more, _ = await hist.text_log(head, text, path, None, None, 10)
            assert [(e.commit, e.pages) for e in entries] == [
                (removed, ["obst.md (text removed)"]),
                (added, ["obst.md (text added)"]),
            ] and not more


async def test_text_log_caps_pages_and_lines(history_remote, tmp_path):
    files = {f"bulk/p{i:02}.md": f"# P{i}\n\n## Body\n" + "kiwi line\n" * 5 for i in range(25)}
    history_remote.commit("bulk import", files, when="2026-11-07T12:00:00+00:00")
    hist, head = await fresh_history(history_remote, tmp_path)
    (entry,), _, _ = await hist.text_log(head, "kiwi", None, None, None, 10)
    assert len(entry.pages) == 21 and entry.pages[-1] == "… and 5 more pages"
    assert len(entry.diff) == 61 and entry.diff[-1].startswith("… ") and "read the version with at=" in entry.diff[-1]


async def test_text_log_shows_only_hunks_with_the_text(history_remote, tmp_path):
    def page(first: str, five: str, last: str) -> str:
        steps = "".join(f"- step {i}: {five if i == 5 else 'keep it'}\n" for i in range(1, 11))
        return f"# Long\n\n## Body\n{first}\n{steps}{last}\n"

    r = history_remote
    r.commit("long", {"long.md": page("first", "keep it", "last")}, when="2026-11-07T10:00:00+00:00")
    added = r.commit("add", {"long.md": page("first Kiwi", "reload", "last kiwi")}, when="2026-11-07T11:00:00+00:00")
    twice = {"long.md": page("first Kiwi", "reload", "last kiwi kiwi")}
    changed = r.commit("more", twice, when="2026-11-07T12:00:00+00:00")
    r.commit("template", {"_template.md": "# T\n\nkiwi\n"}, when="2026-11-07T13:00:00+00:00")  # ignored: no entry
    hist, head = await fresh_history(r, tmp_path)
    entries, more, _ = await hist.text_log(head, "kiwi", None, None, None, 2)
    assert [(e.commit, e.pages) for e in entries] == [
        (changed, ["long.md (text changed)"]),  # as many lines with the text added as removed
        (added, ["long.md (text added)"]),
    ] and not more
    diff = entries[1].diff
    assert diff[0] == "=== long.md (text added)" and sum(line.startswith("@@") for line in diff) == 2
    assert {"+first Kiwi", "+last kiwi"} <= set(diff) and "+- step 5: reload" not in diff  # its hunk lacks the text


async def test_text_log_has_more_only_if_another_entry_follows(empty_remote, tmp_path):
    r = empty_remote
    r.commit("template", {"_template.md": "# T\n\nkiwi\n"}, when="2026-11-07T10:00:00+00:00")  # ignored: no entry
    added = r.commit("add", {"fruit.md": "# Fruit\n\n## Body\nkiwi\n"}, when="2026-11-07T11:00:00+00:00")
    hist, head = await fresh_history(r, tmp_path)
    entries, more, _ = await hist.text_log(head, "kiwi", None, None, None, 1)
    assert [e.commit for e in entries] == [added] and not more


async def test_text_log_filters_and_pages(hist, head, ids):
    since, _, _ = await hist.text_log(head, "nginx", None, date(2026, 11, 2), None, 10)
    assert [e.commit for e in since] == [ids["H8"], ids["H3"]]
    until, _, _ = await hist.text_log(head, "nginx", None, None, date(2026, 11, 2), 10)
    assert [e.commit for e in until] == [ids["H3"], ids["H1"]]
    first, more, _ = await hist.text_log(head, "nginx", None, None, None, 1)
    assert [e.commit for e in first] == [ids["H8"]] and more
    rest, more, _ = await hist.text_log(head, "nginx", None, None, ids["H8"], 10)
    assert [e.commit for e in rest] == [ids["H3"], ids["H1"]] and not more
    old_name, _, _ = await hist.text_log(head, "nginx", "howto/guide.md", None, date(2026, 11, 2), 10)
    assert [(e.commit, e.pages) for e in old_name] == [
        (ids["H3"], ["guide.md (text removed)"]),
        (ids["H1"], ["guide.md (text added)"]),
    ]
    with pytest.raises(SourceError, match="^until must be a commit on the wiki's main line"):
        await hist.text_log(head, "nginx", None, None, ids["H5"], 10)


async def test_text_log_on_one_page_stays_in_its_own_life(history_remote, tmp_path):
    r = history_remote
    r.commit("add a", {"homelab/a.md": host("A", "16 GB", "Zebra crossing\n")}, when="2026-11-07T10:00:00+00:00")
    b1 = r.commit("add b", {"homelab/b.md": host("B", "24 GB", "Zebra crossing\n")}, when="2026-11-07T12:00:00+00:00")
    both = {"homelab/a.md": host("A", "16 GB"), "homelab/b.md": host("B", "32 GB", "Zebra crossing\n")}
    r.commit("edit both", both, when="2026-11-07T13:00:00+00:00")  # a.md loses the text, b.md keeps it
    b3 = r.commit("edit b", {"homelab/b.md": host("B", "32 GB")}, when="2026-11-07T14:00:00+00:00")
    hist, head = await fresh_history(r, tmp_path)
    (*_, copy), _, _ = await hist.page_log(head, "homelab/b.md", None, None, 10)
    assert copy.pages == ["homelab/b.md (copied from homelab/a.md)"]  # git sees the copy
    entries, more, _ = await hist.text_log(head, "zebra", "homelab/b.md", None, None, 10)
    added, removed = ["homelab/b.md (text added)"], ["homelab/b.md (text removed)"]
    assert [(e.commit, e.pages) for e in entries] == [(b3, removed), (b1, added)] and not more  # no commit of a.md
    first, more, _ = await hist.text_log(head, "zebra", "homelab/b.md", None, None, 1)
    assert [e.commit for e in first] == [b3] and more
    rest, more, _ = await hist.text_log(head, "zebra", "homelab/b.md", None, b3, 1)
    assert [e.commit for e in rest] == [b1] and not more


async def test_text_log_names_since_when_git_times_out(hist, head, monkeypatch):
    run = hist.mirror.git.run

    async def slow(*args, **kwargs):
        if any(arg.startswith("-S") for arg in args):
            raise GitError(f"git {args[0]} timed out")
        return await run(*args, **kwargs)

    monkeypatch.setattr(hist.mirror.git, "run", slow)
    with pytest.raises(SourceError, match="^the history search took too long; narrow it with since$"):
        await hist.text_log(head, "nginx", None, None, None, 10)
    with pytest.raises(SourceError, match="^the history search took too long; narrow it with since$"):
        await hist.text_log(head, "nginx", "howto/guide.md", None, None, 10)

    async def broken(*args, **kwargs):
        raise GitError(f"git {args[0]} failed (exit 128)")

    monkeypatch.setattr(hist.mirror.git, "run", broken)
    with pytest.raises(SourceError, match=f"^{re.escape(UNAVAILABLE)}$"):
        await hist.text_log(head, "nginx", None, None, None, 10)


def test_spend_leaves_out_diffs_after_the_budget(monkeypatch):
    monkeypatch.setattr("knowledge_proxy.sources.wiki.history.ANSWER_LINES", 6)
    now = datetime(2026, 11, 12, tzinfo=UTC)
    entries = [Entry("c" * 40, now, "a", "s", "", "", [], [], ["x"] * 4) for _ in range(3)]
    spent = spend(entries)
    assert [len(e.diff) for e in spent] == [4, 4, 0] and [e.omitted for e in spent] == [False, False, True]
