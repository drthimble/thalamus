import asyncio
import threading

from thalamus.sources.wiki import check as check_module
from thalamus.sources.wiki.check import WikiCheck
from thalamus.sources.wiki.repo import Git, WikiMirror
from thalamus.sources.wiki.schema import validate_repo


def page(title: str, body: str = "") -> str:
    return f"---\nupdated: 2026-10-01\n---\n# {title}\n\n{body}"


BROKEN = page("Broken", "See [nothing](nope.md).\n")  # LINK error; in no README.md or INDEX.md: INDEX warning


def make_check(remote, tmp_path) -> WikiCheck:
    mirror = WikiMirror("facts_wiki", remote.url, "main", tmp_path / "mirror", Git(tmp_path / "home"), 0.0)
    return WikiCheck("facts_wiki", mirror)


def hold_validator(monkeypatch) -> tuple[threading.Event, threading.Event]:
    """Every validator run waits for `release`, like on a large wiki; `inside` tells that one is waiting."""
    inside, release = threading.Event(), threading.Event()

    def held(root):
        inside.set()
        release.wait(10)
        return validate_repo(root)

    monkeypatch.setattr(check_module, "validate_repo", held)
    return inside, release


async def test_errors_give_a_notice_for_their_head_only(v2_remote, tmp_path):
    v2_remote.commit("break", {"broken.md": BROKEN})
    check = make_check(v2_remote, tmp_path)
    await check.mirror.ensure()
    result = await check.current()
    assert (result.head, result.count("error"), result.count("warning")) == (check.mirror.head, 1, 1)
    [notice] = check.notices(check.mirror.head)
    assert notice.code == "wiki_issues"
    assert notice.message.startswith("1 errors and 1 warnings in this wiki")
    assert "not caused by this call" in notice.message
    assert "facts_wiki_check" in notice.message
    assert "fix them with facts_wiki_write if you have it (agent pages only), otherwise tell the user" in notice.message
    assert check.notices("0" * 40) == [] and check.notices(None) == []  # an answer built from another HEAD


async def test_warnings_alone_give_no_notice(v2_remote, tmp_path):
    v2_remote.commit("unindexed page", {"homelab/dns.md": page("DNS")})  # INDEX warning only
    check = make_check(v2_remote, tmp_path)
    await check.mirror.ensure()
    assert (await check.current()).count("warning") == 1
    assert check.notices(check.mirror.head) == []


async def test_a_run_holds_the_mirror_lock(v2_remote, tmp_path, monkeypatch):
    check = make_check(v2_remote, tmp_path)
    await check.mirror.ensure()
    old_head = check.mirror.head
    inside, release = hold_validator(monkeypatch)
    run = check.kick()
    assert await asyncio.to_thread(inside.wait, 10)
    assert check.mirror._lock.locked()  # no sync can reset the working tree under the validator
    new_head = v2_remote.commit("break", {"broken.md": BROKEN})
    sync = asyncio.create_task(check.mirror.ensure())  # due at once (TTL 0): it waits for the lock
    release.set()
    await run
    await sync
    assert (check.result.head, check.result.issues) == (old_head, [])  # the tree of the HEAD it names
    assert check.mirror.head == new_head
    assert check.notices(new_head) == []  # the result belongs to the old HEAD
    await check.kick()
    assert check.result.head == new_head and [n.code for n in check.notices(new_head)] == ["wiki_issues"]


async def test_a_run_waiting_for_a_sync_checks_the_head_after_it(v2_remote, tmp_path):
    check = make_check(v2_remote, tmp_path)
    await check.mirror.ensure()
    new_head = v2_remote.commit("break", {"broken.md": BROKEN})
    async with check.mirror._lock:  # a sync in flight
        run = check.kick()
        await check.mirror._sync()  # git awaits: the run starts and waits for the lock
    await run
    assert (check.result.head, check.result.count("error")) == (new_head, 1)


async def test_a_caller_giving_up_does_not_stop_the_run(v2_remote, tmp_path, monkeypatch):
    check = make_check(v2_remote, tmp_path)
    await check.mirror.ensure()
    inside, release = hold_validator(monkeypatch)
    caller = asyncio.create_task(check.current())
    assert await asyncio.to_thread(inside.wait, 10)
    caller.cancel()  # e.g. the tool timeout of facts_wiki_check
    release.set()
    await check._task
    assert check.result.head == check.mirror.head


async def test_an_invalid_schema_gives_a_notice_without_server_paths(v2_remote, tmp_path):
    v2_remote.commit("break the schema", {"wiki-schema.toml": "base = 3\n"})
    check = make_check(v2_remote, tmp_path)
    await check.mirror.ensure()
    assert (await check.current()).problem
    [notice] = check.notices(check.mirror.head)
    assert notice.code == "wiki_issues"
    assert notice.message.startswith("the wiki check could not run: wiki-schema.toml: ")
    assert "only a human may change wiki-schema.toml" in notice.message
    assert str(tmp_path) not in notice.message


async def test_a_wiki_without_schema_is_not_checked(remote, tmp_path):
    check = make_check(remote, tmp_path)
    await check.mirror.ensure()
    result = await check.current()
    assert (result.schema, result.issues, result.problem) == (False, [], None)
    assert check.notices(check.mirror.head) == []


async def test_an_unexpected_failure_is_logged_once_per_head(v2_remote, tmp_path, monkeypatch, caplog):
    def crash(root):
        raise RuntimeError("boom")

    monkeypatch.setattr(check_module, "validate_repo", crash)
    check = make_check(v2_remote, tmp_path)
    await check.mirror.ensure()
    await check.current()
    [notice] = check.notices(check.mirror.head)
    assert "unexpected error, see the server log" in notice.message and "boom" not in notice.message
    assert "facts_wiki: wiki check failed: RuntimeError" in caplog.text and "boom" not in caplog.text
    assert check.kick() is None  # no new run until the next HEAD


async def test_a_wiki_without_settings_lists_a_settings_error(v2_remote, tmp_path):
    v2_remote.commit("no settings", delete=["_meta/wiki.toml"])
    check = make_check(v2_remote, tmp_path)
    await check.mirror.ensure()
    result = await check.current()
    assert [i.code for i in result.issues if i.severity == "error"] == ["SETTINGS"]
    [notice] = check.notices(check.mirror.head)
    assert notice.message.startswith("1 errors and")
    assert notice.message.endswith("list them with facts_wiki_check; tell the user")  # no agent writes without it
    assert "facts_wiki_write" not in notice.message


async def test_an_invalid_schema_keeps_the_settings_error(v2_remote, tmp_path):
    v2_remote.commit("break both", {"wiki-schema.toml": "base = 3\n"}, delete=["_meta/wiki.toml"])
    check = make_check(v2_remote, tmp_path)
    await check.mirror.ensure()
    result = await check.current()
    assert result.problem and [i.code for i in result.issues] == ["SETTINGS"]
    [notice] = check.notices(check.mirror.head)
    assert notice.message.startswith("the wiki check could not run: wiki-schema.toml: ")
    assert "; also 1 errors: list them with facts_wiki_check, tell the user; not caused by this call" in notice.message


async def test_a_wiki_without_schema_and_settings_still_lists_the_error(v2_remote, tmp_path):
    v2_remote.commit("bare", delete=["_meta/wiki.toml", "wiki-schema.toml"])
    check = make_check(v2_remote, tmp_path)
    await check.mirror.ensure()
    result = await check.current()
    assert not result.schema
    assert [i.code for i in result.issues] == ["SETTINGS"]
