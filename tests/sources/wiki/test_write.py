import asyncio
import logging
import re
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

import pytest
from fastmcp.exceptions import ToolError
from fastmcp.utilities.tests import asgi_client
from pydantic import ValidationError

from fakes import FakeForge, app, serve
from thalamus.core.access import CLIENT
from thalamus.core.privacy import set_log_queries
from thalamus.core.source import SourceError
from thalamus.sources.wiki import build
from thalamus.sources.wiki import write as write_module
from thalamus.sources.wiki.config import WikiConfig
from thalamus.sources.wiki.repo import RENAME_LOG_ARGS, Git, GitError, WikiMirror, parse_renames
from thalamus.sources.wiki.schema import MAX_REPORT, Issue, validate_repo
from thalamus.sources.wiki.write import IDENTITY, Change, WikiWriter, apply_changes


def page(title: str, body: str = "") -> str:
    return f"---\ntype: fact\nupdated: 2026-10-01\n---\n# {title}\n\n{body}"


NOTES = page("Notes", "## Facts\n- **Disk**: 2 TB\n")
HOST_LINE = "- [Host](homelab/host.md)\n"


def put(path, content):
    return Change(op="put", path=path, content=content)


def edit(path, old, new):
    return Change(op="edit", path=path, old=old, new=new)


def move(path, to):
    return Change(op="move", path=path, to=to)


def delete(path):
    return Change(op="delete", path=path)


@pytest.fixture
def tree(v2_remote, tmp_path):
    """The files of the fixture wiki without git, for apply_changes."""
    root = tmp_path / "tree"
    shutil.copytree(v2_remote.work, root, symlinks=True, ignore=shutil.ignore_patterns(".git"))
    return root


def test_the_fixture_wiki_is_valid(v2_remote):
    assert validate_repo(v2_remote.work) == []


def test_edit_changes_nothing_but_the_replaced_text(tree):
    (tree / "homelab" / "crlf.md").write_bytes(b"# Crlf\r\n\r\n- **A**: 1\r\n- **B**: 1")
    apply_changes(tree, [edit("homelab/crlf.md", "**A**: 1", "**A**: 2")], [], max_kb=1)
    assert (tree / "homelab" / "crlf.md").read_bytes() == b"# Crlf\r\n\r\n- **A**: 2\r\n- **B**: 1"


DAY = date(2026, 10, 14)


def test_changed_pages_get_updated_today(tree):
    host = (tree / "homelab" / "host.md").read_text(encoding="utf-8")
    changes = [
        put("homelab/notes.md", NOTES),
        edit("homelab/ports.md", "TEI embed", "TEI rerank"),
        edit("homelab/ports.md", "updated: 2026-10-01\n", "updated: 2026-10-01\nstatus: draft\n"),  # as read
        move("homelab/host.md", "homelab/server.md"),  # a move alone is no review
        edit("README.md", "[Host]", "[Server]"),
        put("homelab/disk.md", NOTES),
        move("homelab/disk.md", "homelab/disks.md"),  # the date follows the page
        put("homelab/gone.md", NOTES),
        delete("homelab/gone.md"),
    ]
    apply_changes(tree, changes, [], max_kb=1, today=DAY)
    for path in ("homelab/notes.md", "homelab/ports.md", "homelab/disks.md"):
        assert "\nupdated: 2026-10-14\n" in (tree / path).read_text(), path
    assert "status: draft" in (tree / "homelab" / "ports.md").read_text(encoding="utf-8")
    assert (tree / "homelab" / "server.md").read_text(encoding="utf-8") == host
    assert "[Server]" in (tree / "README.md").read_text(encoding="utf-8")  # no front matter: left as it is, the validator decides


def test_pages_the_changes_leave_as_they_were_keep_their_date(tree):
    host = (tree / "homelab" / "host.md").read_text(encoding="utf-8")
    apply_changes(tree, [put("homelab/host.md", host), edit("homelab/host.md", "M4", "M4")], [], max_kb=1, today=DAY)
    assert (tree / "homelab" / "host.md").read_text(encoding="utf-8") == host


needs_symlinks = pytest.mark.skipif(sys.platform == "win32", reason="the fixture wiki has no symlinks there")


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (edit("homelab/host.md", "nowhere", "x"), "occurs 0 times"),
        (edit("README.md", "homelab/", "lab/"), "more than once"),
        (edit("homelab/missing.md", "a", "b"), "no such page"),
        (move("homelab/host.md", "homelab/ports.md"), "exists already"),
        (move("homelab/missing.md", "homelab/x.md"), "no such page"),
        (delete("homelab/missing.md"), "no such page"),
        (put("homelab/big.md", page("Big", "x" * 2000)), "larger than 1 KB"),
        (edit("homelab/host.md", "M4", "M4 " + "x" * 2000), "larger than 1 KB"),
        (put("skill/new.md", NOTES), "ignore globs"),
        (move("homelab/host.md", "skill/host.md"), "ignore globs"),
        pytest.param(put("linked/new.md", NOTES), "symlink", marks=needs_symlinks),
        pytest.param(edit("linked/host.md", "M4", "M5"), "symlink", marks=needs_symlinks),
        pytest.param(put("escape.md", NOTES), "symlink", marks=needs_symlinks),  # the page itself is a symlink leaving the repo
        pytest.param(edit("escape.md", "Secret", "x"), "symlink", marks=needs_symlinks),
        (edit("homelab/host.md/x.md", "a", "b"), "no such page"),  # below a file
        (put("../x.md", NOTES), "invalid page path"),  # apply_changes guards the root itself
        (put("..\\..\\x.md", NOTES), "invalid page path"),  # on Windows a backslash is a separator
        (put("/ a.md", NOTES), "invalid page path"),  # not in normalized form: page_path would turn it into "a.md"
        (put("homelab/" + "x" * 300 + ".md", NOTES), "cannot apply"),  # a name over 255 bytes: OSError, not SourceError
    ],
)
def test_bad_changes_are_named(tree, change, expected):
    with pytest.raises(SourceError) as exc:
        apply_changes(tree, [put("homelab/notes.md", NOTES), change], ["skill/**"], max_kb=1)
    assert f"changes[1] ({change.op} {change.path[:200]})" in str(exc.value)
    assert expected in str(exc.value)


def test_overlapping_occurrences_of_old_are_ambiguous(tree):
    (tree / "homelab" / "table.md").write_text("| a |---|---|---|\n", encoding="utf-8")  # `---|---` twice, overlapping
    with pytest.raises(SourceError, match="more than once"):
        apply_changes(tree, [edit("homelab/table.md", "---|---", "x")], [], max_kb=1)


def test_a_long_path_is_shortened_in_messages(tree):
    with pytest.raises(SourceError) as exc:
        apply_changes(tree, [put("x" * 5000 + ".md", NOTES)], [], max_kb=1)
    assert len(str(exc.value)) < 1000


@pytest.mark.parametrize(
    "fields",
    [
        {"op": "put", "path": "a.md"},
        {"op": "edit", "path": "a.md", "old": "", "new": "x"},
        {"op": "move", "path": "a.md", "to": "b.md", "content": "x"},
        {"op": "delete", "path": "a.md", "extra": 1},
    ],
)
def test_malformed_changes_are_refused(fields):
    with pytest.raises(ValidationError):
        Change(**fields)


WEB = "https://git.example/tc/wiki/src/branch/main/"
FORGE = {"type": "forgejo", "api_url": "https://git.example/api/v1/repos/tc/wiki"}


def _case_insensitive() -> bool:
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "probe").touch()
        return (Path(folder) / "PROBE").exists()


CASE_INSENSITIVE = _case_insensitive()


def make_writer(remote, tmp_path, mode="pr_only", forge=None, **extra) -> WikiWriter:
    settings = {"purpose": "Wiki.", "repo_url": remote.url, "page_url": WEB, "forge": FORGE}
    settings |= {"mode": mode, "token_env": "KP_UNUSED_TOKEN"} | ({} if mode == "pr_only" else {"trust": "unverified"})
    config = WikiConfig(**settings | extra)
    mirror = WikiMirror("wiki", remote.url, "main", tmp_path / "mirror", Git(tmp_path / "home"), config.pull_ttl)
    git = Git(tmp_path / "home", identity=IDENTITY)
    clone = WikiMirror("wiki (write)", remote.url, "main", tmp_path / "wiki.write", git, 0.0)
    return WikiWriter("wiki", config, clone, mirror, forge if forge is not None else FakeForge())


@pytest.fixture
def writer(v2_remote, tmp_path) -> WikiWriter:
    return make_writer(v2_remote, tmp_path)


@pytest.fixture
def direct(v2_remote, tmp_path) -> WikiWriter:
    return make_writer(v2_remote, tmp_path, mode="direct_write")


async def propose(writer, *changes, title="Add notes", client="laptop", **kwargs):
    CLIENT.set(client)
    return await writer.propose(title, list(changes), **kwargs)


async def write(writer, *changes, message="Update notes", client="laptop", **kwargs):
    CLIENT.set(client)
    return await writer.write(message, list(changes), **kwargs)


def at(remote, ref, path) -> str:
    return remote.git("show", f"{ref}:{path}", cwd=remote.bare)


def files(remote, ref="main") -> list[str]:
    return remote.git("ls-tree", "-r", "--name-only", ref, cwd=remote.bare).split()


def refs(remote) -> dict[str, str]:
    lines = remote.git("for-each-ref", "--format=%(refname) %(objectname)", cwd=remote.bare).splitlines()
    return dict(line.split() for line in lines)


def new_branches(remote) -> list[str]:
    return [ref.removeprefix("refs/heads/") for ref in refs(remote) if ref != "refs/heads/main"]


async def test_write_commits_to_main_and_the_read_mirror_follows(direct, v2_remote):
    await direct.mirror.ensure()
    env = await write(direct, edit("homelab/host.md", "M4", "M4 Pro"), message="Host CPU")
    head = refs(v2_remote)["refs/heads/main"]
    assert "- **CPU**: M4 Pro" in at(v2_remote, "main", "homelab/host.md")
    assert new_branches(v2_remote) == []
    assert env.items[0].ref == env.items[0].meta["commit"] == head[:10]
    assert env.items[0].meta["issues"] == []
    await direct.mirror.ensure()  # within its TTL, but the write made it due
    assert direct.mirror.head == head


async def test_move_edit_and_delete_in_one_change_set(direct, v2_remote):
    await write(
        direct,
        move("homelab/host.md", "homelab/server.md"),
        edit("README.md", "- [Ports](homelab/ports.md)\n" + HOST_LINE, "- [Server](homelab/server.md)\n"),
        delete("homelab/ports.md"),
    )
    tree = files(v2_remote)
    assert "homelab/server.md" in tree and "homelab/host.md" not in tree and "homelab/ports.md" not in tree
    renames = parse_renames(v2_remote.git(*RENAME_LOG_ARGS, cwd=v2_remote.bare).encode())
    assert renames == {"homelab/host.md": "homelab/server.md"}  # a read of the old path finds the page (§9.5)


async def test_excluded_paths_write_nothing(v2_remote, tmp_path):
    writer = make_writer(v2_remote, tmp_path, ignore=["drafts/**"])
    before = refs(v2_remote)
    excluded = {"drafts/idea.md": "ignore globs", "SCHEMA.md": "ignore globs", "private/x.md": "gitignore"}
    for path, reason in excluded.items():  # by the source config, by wiki-schema.toml, by the repo's .gitignore
        with pytest.raises(SourceError, match=reason):
            await propose(writer, put("homelab/notes.md", NOTES), put(path, NOTES))
    assert refs(v2_remote) == before and writer.forge.prs == []


@pytest.mark.skipif(not CASE_INSENSITIVE, reason="needs a case-insensitive file system (macOS)")
async def test_excluded_paths_stay_closed_in_another_spelling(direct, v2_remote):
    for path in ("schema.md", "Skill/SKILL.md"):  # the files SCHEMA.md and skill/SKILL.md
        with pytest.raises(SourceError, match="ignore globs"):
            await write(direct, put(path, NOTES))
    assert at(v2_remote, "main", "SCHEMA.md").startswith("# Schema")


@pytest.mark.parametrize(
    ("call", "expected"),
    [
        ({"client": None}, "authenticated client"),
        ({"changes": [put("../outside.md", NOTES)]}, "invalid page path"),
        ({"changes": [put("homelab/notes.md", NOTES), put("notes.txt", NOTES)]}, "changes[1]: invalid page path"),
        ({"changes": [move("homelab/host.md", ".git/hooks.md")]}, "changes[0]: invalid page path"),  # `to` as well
        ({"changes": [put("homelab/notes.md", "a\0b")]}, "NUL"),
        ({"changes": [put(f"p{i}.md", NOTES) for i in range(21)]}, "between 1 and 20"),
        ({"title": "two\nlines"}, "one non-empty line"),
        ({"title": "nul\0byte"}, "one non-empty line"),
        ({"title": "x" * 201}, "one non-empty line"),
        ({"title": "evil‮txt.md"}, "one non-empty line"),  # noqa: PLE2502 -- a bidi override spoofs what a title says
        ({"description": "x" * 10_001}, "description"),
        ({"description": "a\0b"}, "description must not contain NUL"),  # a Forgejo on PostgreSQL rejects it late
        ({"base": "HEAD~1"}, "base must be a commit id"),
    ],
)
async def test_bad_calls_are_refused_before_any_git_work(writer, call, expected):
    call = {"client": "laptop", "title": "t", "changes": [put("homelab/notes.md", NOTES)], **call}
    CLIENT.set(call["client"])
    with pytest.raises(SourceError) as exc:
        await writer.propose(call["title"], call["changes"], call.get("description", ""), call.get("base", ""))
    assert expected in str(exc.value)
    assert not writer.clone.directory.exists()


def test_titles_may_hold_other_spaces():
    title = "Add disk notes　now"  # narrow no-break (as LLMs emit it), no-break, ideographic space
    assert write_module._one_line(title, "title") == title


async def test_unchanged_pages_are_refused(writer, v2_remote):
    with pytest.raises(SourceError, match="nothing to change"):
        await propose(writer, put("homelab/host.md", at(v2_remote, "main", "homelab/host.md")))


async def test_base_guards_against_changes_since_the_read(direct, v2_remote):
    read_at = refs(v2_remote)["refs/heads/main"][:10]
    v2_remote.commit("someone edits the host page", {"homelab/host.md": page("Host", "## Facts\n- **CPU**: M4 Max\n")})
    v2_remote.git("rm", "--quiet", "homelab/ports.md")
    v2_remote.commit("someone deletes the ports page")
    for change, path in ((edit("homelab/host.md", "M4 Max", "M4 Ultra"), "homelab/host.md"),
                         (move("README.md", "homelab/ports.md"), "homelab/ports.md")):  # `to` counts too
        with pytest.raises(SourceError) as exc:
            await write(direct, change, base=read_at)
        assert f"changed since base {read_at}: {path}" in str(exc.value)
    await write(direct, put("homelab/notes.md", NOTES), base=read_at)  # untouched since: fine
    with pytest.raises(SourceError, match="unknown base"):
        await write(direct, put("homelab/other.md", NOTES), base="0" * 40)


async def test_a_refused_base_is_followed_by_reads_of_the_head_the_write_saw(direct, v2_remote):
    await direct.mirror.ensure()  # reads now serve this commit for pull_ttl
    read_at = direct.mirror.head
    new = v2_remote.commit("someone edits the host page", {"homelab/host.md": page("Host", "- **CPU**: M4 Max\n")})
    with pytest.raises(SourceError, match="changed since base"):
        await write(direct, edit("homelab/host.md", "M4", "M4 Pro"), base=read_at[:10])
    await direct.mirror.ensure()  # "read them again" must not return the commit the agent already has
    assert direct.mirror.head == new


@pytest.mark.skipif(not CASE_INSENSITIVE, reason="needs a case-insensitive file system (macOS)")
async def test_base_guard_holds_in_another_spelling(direct, v2_remote):
    read_at = refs(v2_remote)["refs/heads/main"][:10]
    v2_remote.commit("someone edits the host page", {"homelab/host.md": page("Host", "## Facts\n- **CPU**: M4 Max\n")})
    with pytest.raises(SourceError, match=f"changed since base {read_at}: homelab/host.md"):  # git's spelling
        await write(direct, put("homelab/HOST.md", NOTES), base=read_at)
    assert "M4 Max" in at(v2_remote, "main", "homelab/host.md")


async def test_validator_errors_block_and_come_back_all_at_once(writer, v2_remote):
    before = refs(v2_remote)
    with pytest.raises(SourceError) as exc:
        await propose(writer, put("homelab/notes.md", "# Notes\n\nNo front matter.\n"), delete("homelab/host.md"))
    text = str(exc.value)
    assert text.startswith("validation failed with")
    assert "error FM homelab/notes.md" in text
    assert "error LINK README.md" in text and "(not in your change)" in text  # README links the deleted page
    assert "warning INDEX homelab/notes.md" in text  # warnings come along, so one round fixes everything
    assert refs(v2_remote) == before and writer.forge.prs == []


@pytest.mark.parametrize("broken", [None, "not = [valid"], ids=["missing", "unparsable"])
async def test_no_writes_without_a_valid_schema(writer, v2_remote, broken):
    if broken is None:
        v2_remote.git("rm", "--quiet", "wiki-schema.toml")
        v2_remote.commit("drop the schema")
    else:
        v2_remote.commit("break the schema", {"wiki-schema.toml": broken})
    with pytest.raises(SourceError, match="wiki-schema.toml") as exc:
        await propose(writer, put("homelab/notes.md", NOTES))
    assert str(writer.clone.directory) not in str(exc.value)  # the host's paths stay out of the answer
    assert new_branches(v2_remote) == []


MANAGED = "wiki is managed by spine; Thalamus does not write to it"


def mark_managed(remote) -> None:
    """Spine marks the wiki as its own (a top-level key: before the first table of wiki-schema.toml)."""
    schema = 'managed_by = "spine"\n' + at(remote, "main", "wiki-schema.toml")
    remote.commit("spine manages it", {"wiki-schema.toml": schema})


async def test_write_refused_on_a_managed_wiki(v2_remote, tmp_path):
    mark_managed(v2_remote)
    writer = make_writer(v2_remote, tmp_path / "pr", forge=FakeForge())
    direct = make_writer(v2_remote, tmp_path / "direct", mode="direct_write")
    before = refs(v2_remote)
    with pytest.raises(SourceError, match=MANAGED):
        await propose(writer, put("homelab/notes.md", NOTES))
    with pytest.raises(SourceError, match=MANAGED):
        await write(direct, put("homelab/notes.md", NOTES))
    assert refs(v2_remote) == before and writer.forge.prs == []
    for clone in (writer.clone, direct.clone):  # refused before any change: the clone stays as fetched
        assert v2_remote.git("status", "--porcelain", "--ignored", cwd=clone.directory) == ""


async def test_marker_after_pull_refuses_next_write(direct, v2_remote):
    await write(direct, put("homelab/notes.md", NOTES))
    v2_remote.git("pull", "--quiet", "--ff-only", "origin", "main")
    mark_managed(v2_remote)  # a pull makes the wiki Spine's: the writer loads the schema per write
    before = refs(v2_remote)
    with pytest.raises(SourceError, match=MANAGED):
        await write(direct, edit("homelab/notes.md", "2 TB", "4 TB"))
    assert refs(v2_remote) == before
    assert "2 TB" in at(v2_remote, "main", "homelab/notes.md")


async def test_an_existing_branch_is_never_reused(writer, v2_remote, monkeypatch):
    monkeypatch.setattr(write_module.secrets, "token_hex", lambda n: "beef")
    await propose(writer, put("homelab/notes.md", NOTES), title="Notes")
    with pytest.raises(SourceError, match="exists already"):
        await propose(writer, put("homelab/notes.md", NOTES + "More.\n"), title="Notes")
    assert len(writer.forge.prs) == 1 and len(new_branches(v2_remote)) == 1


async def test_a_failed_pull_request_names_the_pushed_branch(v2_remote, tmp_path):
    writer = make_writer(v2_remote, tmp_path, forge=FakeForge(fail=True))
    with pytest.raises(SourceError) as exc:
        await propose(writer, put("homelab/notes.md", NOTES))
    [branch] = new_branches(v2_remote)
    assert branch in str(exc.value) and "by hand" in str(exc.value)


def test_the_pull_request_body_counts_the_findings_it_leaves_out():
    unlinked = "not linked from any README.md or INDEX.md"
    issues = [Issue("INDEX", "warning", f"p{i}.md", 1, unlinked) for i in range(MAX_REPORT + 3)]
    body = write_module._pr_body("", "laptop", ["p0.md"], issues)
    assert f"p{MAX_REPORT - 1}.md" in body and f"p{MAX_REPORT}.md" not in body
    assert "… and 3 more" in body


async def test_direct_write_reports_a_branch_that_moved_meanwhile(direct, v2_remote, monkeypatch):
    run = direct.clone.git.run

    async def racing(*args, **kwargs):
        if args[0] == "push":
            v2_remote.commit("someone else", {"homelab/other.md": page("Other")})
        return await run(*args, **kwargs)

    monkeypatch.setattr(direct.clone.git, "run", racing)
    with pytest.raises(SourceError, match="moved while writing"):
        await write(direct, edit("homelab/host.md", "M4", "M4 Pro"))
    assert "M4 Pro" not in at(v2_remote, "main", "homelab/host.md")


@pytest.mark.parametrize("on_top", [False, True], ids=["tip", "someone-pushed-on-top"])
async def test_a_push_that_landed_counts_although_git_failed(direct, v2_remote, monkeypatch, on_top):
    run = direct.clone.git.run
    landed = []

    async def late(*args, **kwargs):  # the remote took the push, then git timed out
        out = await run(*args, **kwargs)
        if args[0] == "push":
            landed.append(refs(v2_remote)["refs/heads/main"][:10])
            if on_top:  # and the branch moved on before the follow-up fetch
                v2_remote.git("pull", "--quiet", "--ff-only", "origin", "main")
                v2_remote.commit("someone else", {"homelab/other.md": page("Other")})
            raise GitError("git push timed out")
        return out

    monkeypatch.setattr(direct.clone.git, "run", late)
    env = await write(direct, edit("homelab/host.md", "M4", "M4 Pro"))
    assert env.items[0].ref == landed[0]


async def test_direct_write_does_not_claim_nothing_was_written_when_it_cannot_check(
    direct, v2_remote, monkeypatch, caplog
):
    run = direct.clone.git.run
    pushed = []

    async def dark(*args, **kwargs):  # the push lands, git fails, and the follow-up fetch fails too
        if pushed and args[0] == "fetch":
            raise GitError("git fetch timed out")
        out = await run(*args, **kwargs)
        if args[0] == "push":
            pushed.append(True)
            raise GitError("git push timed out")
        return out

    monkeypatch.setattr(direct.clone.git, "run", dark)
    with pytest.raises(SourceError) as exc:
        await write(direct, edit("homelab/host.md", "M4", "M4 Pro"))
    assert "nothing was written" not in str(exc.value)  # it was: the agent must look before it writes again
    assert "M4 Pro" in at(v2_remote, "main", "homelab/host.md")
    assert "not confirmed" in caplog.text  # the only trace on the server


async def test_a_branch_that_landed_gets_its_pull_request_although_git_failed(writer, v2_remote, monkeypatch):
    run = writer.clone.git.run

    async def late(*args, **kwargs):  # the remote took the branch, then git timed out
        out = await run(*args, **kwargs)
        if args[0] == "push":
            raise GitError("git push timed out")
        return out

    monkeypatch.setattr(writer.clone.git, "run", late)
    env = await propose(writer, put("homelab/notes.md", NOTES))
    [branch] = new_branches(v2_remote)
    assert [pr["branch"] for pr in writer.forge.prs] == [branch]
    assert env.items[0].meta["branch"] == branch


@pytest.mark.parametrize("on", [False, True], ids=["off", "on"])
async def test_push_logs_sha_only_without_switch(writer, v2_remote, caplog, on):
    caplog.set_level(logging.INFO, logger="thalamus.sources.wiki.write")
    set_log_queries(on)
    await propose(writer, put("homelab/notes.md", NOTES))
    [branch] = new_branches(v2_remote)
    assert refs(v2_remote)[f"refs/heads/{branch}"][:10] in caplog.text
    assert branch.startswith("thalamus/laptop/")
    assert ("thalamus/laptop/" in caplog.text) is on  # the branch names client and title


def reject_pushes(remote):
    hook = remote.bare / "hooks" / "pre-receive"  # stands in for branch protection
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)


async def test_direct_write_reports_a_rejected_push(direct, v2_remote):
    reject_pushes(v2_remote)
    with pytest.raises(SourceError, match="branch protection"):
        await write(direct, edit("homelab/host.md", "M4", "M4 Pro"))


async def test_propose_reports_a_rejected_push(writer, v2_remote):
    reject_pushes(v2_remote)  # a token without write permission fails the same way
    with pytest.raises(SourceError, match="branch protection"):
        await propose(writer, put("homelab/notes.md", NOTES))
    assert new_branches(v2_remote) == [] and writer.forge.prs == []


async def test_each_write_starts_from_the_remote_branch(direct, v2_remote):
    with pytest.raises(SourceError):  # leaves a local commit behind
        await write(direct, put("homelab/broken.md", "no front matter\n"))
    (direct.clone.directory / "homelab" / "stray.md").write_text("# Stray\n")
    (direct.clone.directory / "homelab" / "ports.md").write_text("garbage\n")
    await write(direct, edit("homelab/host.md", "M4", "M4 Pro"))
    tree = files(v2_remote)
    assert "homelab/broken.md" not in tree and "homelab/stray.md" not in tree
    assert "garbage" not in at(v2_remote, "main", "homelab/ports.md")


async def test_concurrent_writes_take_turns(direct, v2_remote):
    CLIENT.set("laptop")
    await asyncio.gather(
        direct.write("first", [edit("homelab/host.md", "M4", "M4 Pro")]),
        direct.write("second", [edit("homelab/ports.md", "TEI embed", "TEI")]),
    )
    subjects = v2_remote.git("log", "-2", "--format=%s", "main", cwd=v2_remote.bare).split()
    assert sorted(subjects) == ["first", "second"]


async def test_a_write_finishes_after_its_caller_gave_up(direct, v2_remote, caplog):
    caplog.set_level(logging.INFO, logger="thalamus.sources.wiki.write")
    CLIENT.set("laptop")
    caller = asyncio.create_task(direct.write("late", [edit("homelab/host.md", "M4", "M4 Pro")]))
    await asyncio.sleep(0)  # the caller starts the write task
    caller.cancel()
    with pytest.raises(asyncio.CancelledError):
        await caller
    async with direct._lock:  # the write task took the lock first and holds it until it is done
        pass
    await asyncio.sleep(0)  # its done callback runs next
    assert "M4 Pro" in at(v2_remote, "main", "homelab/host.md")
    assert "finished after its caller gave up" in caplog.text


def wiki_server(remote, tmp_path, monkeypatch, **settings):
    """The source `wiki` built from config and its server (to enter): client laptop reads and writes, hermes only
    reads."""
    monkeypatch.setenv("KP_TEST_WIKI_TOKEN", "tok")
    raw = {"purpose": "Wiki.", "repo_url": remote.url, "page_url": WEB, "forge": FORGE}
    raw |= {"token_env": "KP_TEST_WIKI_TOKEN"} | settings
    source = build("wiki", raw, app(tmp_path / "data", {"wiki": raw}))
    reads, writes = {"hermes": ["wiki"], "laptop": []}, {"laptop": ["wiki"]}  # writing includes reading
    return source, serve([source], tmp_path / "calls.jsonl", reads, writes=writes)


async def test_propose_through_the_mcp_server(v2_remote, tmp_path, monkeypatch):
    source, served = wiki_server(v2_remote, tmp_path, monkeypatch, mode="pr_only")
    source.writer.forge = forge = FakeForge()
    main = refs(v2_remote)["refs/heads/main"]
    async with served as mcp:
        async with asgi_client(mcp, auth="tok-hermes") as client:
            read_tools = {"wiki_search", "wiki_read", "wiki_list", "wiki_check", "wiki_history", "memory_guide"}
            assert {tool.name for tool in await client.list_tools()} == read_tools
        async with asgi_client(mcp, auth="tok-laptop") as client:
            assert {tool.name for tool in await client.list_tools()} == read_tools | {"wiki_propose"}  # write reads
            changes = [{"op": "put", "path": "homelab/notes.md", "content": NOTES}]
            args = {"title": "Add disk notes", "changes": changes, "description": "The Mini got a disk."}
            before = date.today()
            result = await client.call_tool("wiki_propose", args)
            days = {before.isoformat(), date.today().isoformat()}  # two if the write ran over midnight
    [branch] = new_branches(v2_remote)
    assert re.fullmatch(r"thalamus/laptop/\d{4}-\d{2}-\d{2}-add-disk-notes-[0-9a-f]{4}", branch)
    assert at(v2_remote, branch, "homelab/notes.md") in {NOTES.replace("2026-10-01", day) for day in days}
    assert refs(v2_remote)["refs/heads/main"] == main  # main is untouched
    log = v2_remote.git("log", "-1", "--format=%an <%ae>|%cn|%B", branch, cwd=v2_remote.bare)
    assert log.startswith("Thalamus <thalamus@localhost>|Thalamus|Add disk notes\n")
    assert "Client: laptop" in log
    [pr] = forge.prs
    assert (pr["branch"], pr["base"], pr["title"]) == (branch, "main", "Add disk notes")
    assert pr["body"].startswith("Proposed by user `laptop` through Thalamus.")  # the agent cannot fake it
    assert pr["body"].endswith("Description by the agent:\n\nThe Mini got a disk.")
    assert "Changed pages:\n```\nhomelab/notes.md\n```" in pr["body"]  # fenced: a path cannot add Markdown
    assert "```\nwarning INDEX homelab/notes.md" in pr["body"]  # linked from no README.md or INDEX.md
    item = result.structured_content["items"][0]
    assert item["ref"] == item["url"] == "https://git.example/tc/wiki/pulls/1"
    assert (item["meta"]["branch"], item["meta"]["changed"]) == (branch, ["homelab/notes.md"])
    assert [issue["code"] for issue in item["meta"]["issues"]] == ["INDEX"]
    assert "warning INDEX homelab/notes.md" in item["content"]


async def test_write_through_the_mcp_server(v2_remote, tmp_path, monkeypatch):
    _, served = wiki_server(v2_remote, tmp_path, monkeypatch, mode="direct_write", trust="unverified")
    main = refs(v2_remote)["refs/heads/main"]
    async with served as mcp, asgi_client(mcp, auth="tok-laptop") as client:
        assert "wiki_write" in {tool.name for tool in await client.list_tools()}
        before = (await client.call_tool("wiki_read", {"path": "homelab/host.md"})).structured_content["items"][0]
        changes = [{"op": "edit", "path": "homelab/host.md", "old": "M4", "new": "M4 Pro"}]
        args = {"message": "Host CPU", "changes": changes, "base": before["meta"]["commit"]}
        result = await client.call_tool("wiki_write", args)
        read = await client.call_tool("wiki_read", {"path": "homelab/host.md"})  # the read mirror follows
        stale = {"op": "edit", "path": "homelab/host.md", "old": "M4 Pro", "new": "M4 Max"}
        with pytest.raises(ToolError, match="changed since base"):  # `base` still names the commit before the write
            await client.call_tool("wiki_write", {**args, "changes": [stale]})
    new = refs(v2_remote)["refs/heads/main"]
    assert new != main and new_branches(v2_remote) == []
    log = v2_remote.git("log", "-1", "--format=%an|%B", "main", cwd=v2_remote.bare)
    assert log.startswith("Thalamus|Host CPU\n") and "Client: laptop" in log
    assert "- **CPU**: M4 Pro" in at(v2_remote, "main", "homelab/host.md")
    item = result.structured_content["items"][0]
    assert item["ref"] == item["meta"]["commit"] == new[:10]
    item = read.structured_content["items"][0]
    assert "- **CPU**: M4 Pro" in item["content"] and item["meta"]["commit"] == new[:10]
