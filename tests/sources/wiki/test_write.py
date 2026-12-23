import asyncio
import logging
import os
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

import pytest
from fastmcp.exceptions import ToolError
from fastmcp.utilities.tests import asgi_client
from pydantic import ValidationError

from fakes import app, serve
from thalamus.core.access import CLIENT
from thalamus.core.privacy import set_log_queries
from thalamus.core.source import SourceError
from thalamus.sources.wiki import build
from thalamus.sources.wiki import write as write_module
from thalamus.sources.wiki.config import WikiConfig
from thalamus.sources.wiki.repo import RENAME_LOG_ARGS, Git, GitError, WikiMirror, parse_renames
from thalamus.sources.wiki.schema import ValidateError, validate_repo
from thalamus.sources.wiki.write import IDENTITY, Change, WikiWriter, apply_changes


def page(title: str, body: str = "", author: str = "agent:seed") -> str:
    return f"---\nauthor: {author}\nupdated: 2026-10-01\n---\n# {title}\n\n{body}"


NOTES = page("Notes", "## Facts\n- **Disk**: 2 TB\n")
HOST_LINE = "- [Host](homelab/host.md)\n"
# A page without its H1: a TITLE error of the validator.
INVALID = "---\nupdated: 2026-10-01\n---\nNo title.\n"


def put(path, content):
    return Change(op="put", path=path, content=content)


def edit(path, old, new):
    return Change(op="edit", path=path, old=old, new=new)


def move(path, to):
    return Change(op="move", path=path, to=to)


def delete(path):
    return Change(op="delete", path=path)


@pytest.fixture
def tree(agent_remote, tmp_path):
    """The files of the fixture agent wiki without git, for apply_changes."""
    root = tmp_path / "tree"
    shutil.copytree(agent_remote.work, root, symlinks=True, ignore=shutil.ignore_patterns(".git"))
    return root


def snapshot(root: Path) -> dict[str, bytes]:
    """Every file below root by its path, symlinks not followed."""
    found = {}
    for folder, _, names in os.walk(root):
        for name in names:
            file = Path(folder) / name
            if not file.is_symlink():
                found[file.relative_to(root).as_posix()] = file.read_bytes()
    return found


def test_the_fixture_wiki_is_valid(v2_remote):
    assert validate_repo(v2_remote.work) == []


def test_the_agent_fixture_wiki_is_valid(agent_remote):
    assert validate_repo(agent_remote.work) == []


DAY = date(2026, 10, 14)


def test_edit_changes_nothing_but_the_replaced_text(tree):
    head = b"---\r\nauthor: agent:laptop\r\nupdated: 2026-10-14\r\n---\r\n"
    (tree / "homelab" / "crlf.md").write_bytes(head + b"# Crlf\r\n\r\n- **A**: 1\r\n- **B**: 1")
    apply_changes(tree, [edit("homelab/crlf.md", "**A**: 1", "**A**: 2")], [], max_kb=1, today=DAY, client="laptop")
    assert (tree / "homelab" / "crlf.md").read_bytes() == head + b"# Crlf\r\n\r\n- **A**: 2\r\n- **B**: 1"


def test_changed_pages_get_updated_today_and_the_client_as_author(tree):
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
    apply_changes(tree, changes, [], max_kb=1, today=DAY, client="laptop")
    for path in ("homelab/notes.md", "homelab/ports.md", "homelab/disks.md", "README.md"):
        text = (tree / path).read_text(encoding="utf-8")
        assert "\nupdated: 2026-10-14\n" in text and "\nauthor: agent:laptop\n" in text, path
    assert "status: draft" in (tree / "homelab" / "ports.md").read_text(encoding="utf-8")
    assert (tree / "homelab" / "server.md").read_text(encoding="utf-8") == host  # moved, not written: still by agent:seed


def test_new_pages_are_signed_by_the_client(tree):
    changes = [put("homelab/plain.md", "# Plain\n"), put("homelab/signed.md", page("Signed", author="tc"))]
    apply_changes(tree, changes, [], max_kb=1, today=DAY, client="laptop")
    assert (tree / "homelab" / "plain.md").read_text(encoding="utf-8") == "---\nauthor: agent:laptop\nupdated: 2026-10-14\n---\n# Plain\n"
    signed = (tree / "homelab" / "signed.md").read_text(encoding="utf-8")  # an agent cannot sign as a human
    assert signed.startswith("---\nauthor: agent:laptop\nupdated: 2026-10-14\n---\n# Signed")


def test_agents_change_the_pages_of_other_agents(tree):
    (tree / "homelab" / "theirs.md").write_text(page("Theirs", "- **Key**: value\n", author="agent:other"))
    apply_changes(tree, [edit("homelab/theirs.md", "value", "new value")], [], max_kb=1, today=DAY, client="laptop")
    text = (tree / "homelab" / "theirs.md").read_text(encoding="utf-8")
    assert text == page("Theirs", "- **Key**: new value\n", author="agent:laptop").replace("2026-10-01", "2026-10-14")


def test_pages_the_changes_leave_as_they_were_keep_their_date_and_author(tree):
    host = (tree / "homelab" / "host.md").read_text(encoding="utf-8")
    changes = [put("homelab/host.md", host), edit("homelab/host.md", "M4", "M4")]
    apply_changes(tree, changes, [], max_kb=1, today=DAY, client="laptop")
    assert (tree / "homelab" / "host.md").read_text(encoding="utf-8") == host


FOREIGN = {
    "human": page("Theirs", "- **Key**: value\n", author="tc"),
    "topic": page("Theirs", "- **Key**: value\n", author="spine"),
    "chat": page("Theirs", "- **Key**: value\n", author="spine:tc"),
    "no-author": "---\nupdated: 2026-10-01\n---\n# Theirs\n\n- **Key**: value\n",
    "no-front-matter": "# Theirs\n\n- **Key**: value\n",
    "broken-front-matter": "---\nauthor: [agent:x\n---\n# Theirs\n\n- **Key**: value\n",
    "not-utf8": b"---\nauthor: agent:x\n---\n# \xff\n",
}
TOUCH = {
    "put": put("homelab/theirs.md", NOTES),
    "edit": edit("homelab/theirs.md", "value", "other value"),
    "delete": delete("homelab/theirs.md"),
    "move-from": move("homelab/theirs.md", "homelab/mine.md"),
    "move-onto": move("homelab/host.md", "homelab/theirs.md"),
}


@pytest.mark.parametrize("text", FOREIGN.values(), ids=FOREIGN.keys())
@pytest.mark.parametrize("change", TOUCH.values(), ids=TOUCH.keys())
def test_agents_never_touch_a_page_no_agent_wrote(tree, text, change):
    file = tree / "homelab" / "theirs.md"
    file.write_bytes(text if isinstance(text, bytes) else text.encode())
    before = snapshot(tree)
    with pytest.raises(SourceError) as exc:
        apply_changes(tree, [put("homelab/notes.md", NOTES), change], [], max_kb=1, client="laptop")
    assert f"changes[1] ({change.op} {change.path})" in str(exc.value)
    assert "homelab/theirs.md is not an agent page" in str(exc.value)
    assert snapshot(tree) == before  # the whole change set is refused: not even notes.md is written


FIXED = {
    "put-new-index": put("INDEX.md", NOTES),
    "put-new-year": put("chats/2027/README.md", NOTES),
    "edit-readme": edit("README.md", "Wiki", "Notes"),
    "delete-readme": delete("README.md"),
    "move-onto-schema": move("homelab/host.md", "SCHEMA.md"),
}


@pytest.mark.parametrize("change", FIXED.values(), ids=FIXED.keys())
def test_spines_fixed_files_are_closed_in_a_wiki_with_topic_pages(tree, change):
    """With `pages = true` the sink rewrites INDEX.md, README.md, SCHEMA.md and chats/<year>/README.md: agents may not
    write them, also where they do not exist yet or carry an agent's author."""
    (tree / "_meta" / "wiki.toml").write_text('maintainer = "tc"\nagents = true\n')  # pages defaults to true
    before = snapshot(tree)
    with pytest.raises(SourceError) as exc:
        apply_changes(tree, [put("homelab/notes.md", NOTES), change], [], max_kb=1, client="laptop")
    rel = change.to or change.path
    assert str(exc.value) == (
        f"changes[1] ({change.op} {change.path}): {rel} is one of Spine's fixed files in this wiki (pages = true): "
        "Spine rewrites it on every run, agents never write it; nothing was written"
    )
    assert snapshot(tree) == before


def test_without_topic_pages_the_fixed_names_are_ordinary_pages(tree):
    apply_changes(tree, [put("INDEX.md", NOTES), edit("README.md", "Wiki", "Notes")], [], max_kb=1, client="laptop")
    assert "agent:laptop" in (tree / "INDEX.md").read_text(encoding="utf-8") and "# Notes" in (tree / "README.md").read_text(encoding="utf-8")


SIGNED_AS = {
    "second-author-line": "---\nauthor: agent:laptop\nauthor: Tom\nupdated: 2026-10-01\n---\n# Mine\n",
    "broken-yaml": "---\nupdated: 2026-10-01\ntags: [unclosed\n---\n# Mine\n",  # reads as a human's page
    # YAML reads agent:laptop, Spine (every `key: value` line, the last wins) reads its own topic page
    "indented-author-line": "---\nauthor: x\nnote: |\n  author: spine\nupdated: 2026-10-01\n---\n# Mine\n",
}


@pytest.mark.parametrize("text", SIGNED_AS.values(), ids=SIGNED_AS.keys())
@pytest.mark.parametrize("path", ["homelab/new.md", "homelab/host.md"], ids=["new", "existing"])
def test_agents_cannot_sign_a_page_as_someone_else(tree, text, path):
    host = (tree / "homelab" / "host.md").read_text(encoding="utf-8")
    with pytest.raises(SourceError, match=f"^{path}: the page would not read as an agent page"):
        apply_changes(tree, [put("homelab/notes.md", NOTES), put(path, text)], [], max_kb=1, client="laptop")
    assert "agent:laptop" not in (tree / "homelab" / "notes.md").read_text(encoding="utf-8")  # no page got stamped
    assert path == "homelab/new.md" or (tree / "homelab" / "host.md").read_text(encoding="utf-8") != host  # put, then refused


def test_an_edit_cannot_add_a_second_author(tree):
    second = edit("homelab/host.md", "updated: 2026-10-01\n", "updated: 2026-10-01\nauthor: Tom\n")
    with pytest.raises(SourceError, match="^homelab/host.md: the page would not read as an agent page"):
        apply_changes(tree, [second], [], max_kb=1, client="laptop")


def test_an_edit_cannot_add_an_indented_author(tree):
    second = edit("homelab/host.md", "updated: 2026-10-01\n", "updated: 2026-10-01\nnote: |\n  author: spine\n")
    with pytest.raises(SourceError, match="^homelab/host.md: the page would not read as an agent page"):
        apply_changes(tree, [put("homelab/notes.md", NOTES), second], [], max_kb=1, client="laptop")
    assert "agent:laptop" not in (tree / "homelab" / "notes.md").read_text(encoding="utf-8")  # no page got stamped


def test_a_page_created_in_the_change_set_is_the_agents_own(tree):
    changes = [put("homelab/new.md", NOTES), edit("homelab/new.md", "2 TB", "4 TB"), move("homelab/new.md", "x.md")]
    apply_changes(tree, changes, [], max_kb=1, today=DAY, client="laptop")
    assert "4 TB" in (tree / "x.md").read_text(encoding="utf-8")


needs_symlinks = pytest.mark.skipif(sys.platform == "win32", reason="the fixture wiki has no symlinks there")


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (edit("homelab/host.md", "nowhere", "x"), "occurs 0 times"),
        (edit("README.md", "homelab/", "lab/"), "more than once"),
        (edit("homelab/missing.md", "a", "b"), "no such page"),
        (move("homelab/host.md", "homelab/ports.md"), "exists already"),  # an agent page: still no overwrite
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
        apply_changes(tree, [put("homelab/notes.md", NOTES), change], ["skill/**"], max_kb=1, client="laptop")
    assert f"changes[1] ({change.op} {change.path[:200]})" in str(exc.value)
    assert expected in str(exc.value)


def test_overlapping_occurrences_of_old_are_ambiguous(tree):
    (tree / "homelab" / "table.md").write_text(page("Table", "| a |---|---|---|\n"), encoding="utf-8")
    with pytest.raises(SourceError, match="more than once"):  # `---|---` twice, overlapping
        apply_changes(tree, [edit("homelab/table.md", "---|---", "x")], [], max_kb=1, client="laptop")


def test_a_long_path_is_shortened_in_messages(tree):
    with pytest.raises(SourceError) as exc:
        apply_changes(tree, [put("x" * 5000 + ".md", NOTES)], [], max_kb=1, client="laptop")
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


def make_writer(remote, tmp_path, **extra) -> WikiWriter:
    settings = {"purpose": "Wiki.", "repo_url": remote.url, "page_url": WEB, "forge": FORGE}
    config = WikiConfig(**settings | {"token_env": "KP_UNUSED_TOKEN"} | extra)
    mirror = WikiMirror("wiki", remote.url, "main", tmp_path / "mirror", Git(tmp_path / "home"), config.pull_ttl)
    git = Git(tmp_path / "home", identity=IDENTITY)
    clone = WikiMirror("wiki (write)", remote.url, "main", tmp_path / "wiki.write", git, 0.0)
    return WikiWriter("wiki", config, clone, mirror)


@pytest.fixture
def writer(agent_remote, tmp_path) -> WikiWriter:
    return make_writer(agent_remote, tmp_path)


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


async def test_write_commits_to_main_and_the_read_mirror_follows(writer, agent_remote):
    await writer.mirror.ensure()
    env = await write(writer, edit("homelab/host.md", "M4", "M4 Pro"), message="Host CPU")
    head = refs(agent_remote)["refs/heads/main"]
    host = at(agent_remote, "main", "homelab/host.md")
    assert "- **CPU**: M4 Pro" in host and "\nauthor: agent:laptop\n" in host
    assert new_branches(agent_remote) == []
    assert env.items[0].ref == env.items[0].meta["commit"] == head[:10]
    assert env.items[0].meta["issues"] == []
    await writer.mirror.ensure()  # within its TTL, but the write made it due
    assert writer.mirror.head == head


@pytest.mark.parametrize("settings", [None, "agents = false\n", "agents = [true\n"], ids=["none", "false", "broken"])
async def test_a_wiki_that_does_not_allow_agents_refuses_writes(agent_remote, tmp_path, settings):
    if settings is None:
        agent_remote.commit("no settings", delete=["_meta/wiki.toml"])
    else:
        agent_remote.commit("agents out", {"_meta/wiki.toml": settings})
    before = refs(agent_remote)
    with pytest.raises(SourceError, match=r"^wiki does not allow agents to write \(_meta/wiki.toml: ") as exc:
        await write(make_writer(agent_remote, tmp_path), put("homelab/notes.md", NOTES))
    assert refs(agent_remote) == before
    if settings is None:
        assert "missing; every wiki needs one with a maintainer" in str(exc.value)


async def test_a_refusal_for_odd_settings_is_complete(agent_remote, tmp_path):
    agent_remote.commit("odd", {"_meta/wiki.toml": 'maintainer = "tc"\nagents = true\naccepts = [[1]]\n'})
    with pytest.raises(SourceError) as exc:
        await write(make_writer(agent_remote, tmp_path), put("homelab/notes.md", NOTES))
    assert str(exc.value) == (
        "wiki does not allow agents to write (_meta/wiki.toml: accepts must be a list of 'chats' and 'facts'); "
        "nothing was written"
    )


async def test_a_human_wiki_refuses_writes(v2_remote, tmp_path):
    before = refs(v2_remote)
    with pytest.raises(SourceError, match=r"^wiki does not allow agents to write \(_meta/wiki.toml: agents is not true\)"):
        await write(make_writer(v2_remote, tmp_path), put("homelab/notes.md", NOTES))
    assert refs(v2_remote) == before


@pytest.mark.parametrize("change", TOUCH.values(), ids=TOUCH.keys())
async def test_foreign_pages_refuse_the_whole_change_set(writer, agent_remote, change):
    agent_remote.commit("a human page", {"homelab/theirs.md": FOREIGN["human"]})
    before = refs(agent_remote)
    with pytest.raises(SourceError, match="homelab/theirs.md is not an agent page"):
        await write(writer, put("homelab/notes.md", NOTES), change)
    assert refs(agent_remote) == before
    assert at(agent_remote, "main", "homelab/theirs.md") == FOREIGN["human"]


@pytest.mark.parametrize("how", ["put", "edit", "put-indented", "edit-indented"])
async def test_a_second_author_line_writes_nothing(writer, agent_remote, how):
    before = refs(agent_remote)
    second = "note: |\n  author: spine\n" if how.endswith("-indented") else "author: Tom\n"
    if how.startswith("put"):
        change = put("homelab/notes.md", f"---\nauthor: agent:x\nupdated: 2026-10-01\n{second}---\n# Notes\n")
    else:
        change = edit("homelab/host.md", "updated: 2026-10-01\n", f"updated: 2026-10-01\n{second}")
    with pytest.raises(SourceError, match="would not read as an agent page"):
        await write(writer, change)
    assert refs(agent_remote) == before


async def test_a_page_a_human_adopted_is_closed_to_agents(agent_remote, tmp_path, monkeypatch):
    """A person takes over an agent page by setting `author: tc`: the agent's edit is refused from then on, and the
    page reads with the wiki's trust."""
    adopted = at(agent_remote, "main", "homelab/host.md").replace("author: agent:seed", "author: tc")
    agent_remote.commit("adopt the host page", {"homelab/host.md": adopted})
    source, _ = wiki_server(agent_remote, tmp_path, monkeypatch)
    before = refs(agent_remote)
    with pytest.raises(SourceError, match=r"homelab/host.md is not an agent page \(a human page\)"):
        await write(source.writer, edit("homelab/host.md", "M4", "M4 Pro"))
    assert refs(agent_remote) == before
    read = next(cap.handler for cap in source.capabilities() if cap.name == "wiki_read")
    env = await read("homelab/host.md")
    item = env.items[0]
    assert (item.meta["author"], env.trust, env.effective(item)) == ("tc", None, (source.trust, None))


async def test_move_edit_and_delete_in_one_change_set(writer, agent_remote):
    await write(
        writer,
        move("homelab/host.md", "homelab/server.md"),
        edit("README.md", "- [Ports](homelab/ports.md)\n" + HOST_LINE, "- [Server](homelab/server.md)\n"),
        delete("homelab/ports.md"),
    )
    tree = files(agent_remote)
    assert "homelab/server.md" in tree and "homelab/host.md" not in tree and "homelab/ports.md" not in tree
    renames = parse_renames(agent_remote.git(*RENAME_LOG_ARGS, cwd=agent_remote.bare).encode())
    assert renames == {"homelab/host.md": "homelab/server.md"}  # a read of the old path finds the page (§9.5)


async def test_excluded_paths_write_nothing(agent_remote, tmp_path):
    writer = make_writer(agent_remote, tmp_path, ignore=["drafts/**"])
    before = refs(agent_remote)
    excluded = {"drafts/idea.md": "ignore globs", "SCHEMA.md": "ignore globs", "private/x.md": "gitignore"}
    for path, reason in excluded.items():  # by the source config, by wiki-schema.toml, by the repo's .gitignore
        with pytest.raises(SourceError, match=reason):
            await write(writer, put("homelab/notes.md", NOTES), put(path, NOTES))
    assert refs(agent_remote) == before


@pytest.mark.skipif(not CASE_INSENSITIVE, reason="needs a case-insensitive file system (macOS)")
async def test_excluded_paths_stay_closed_in_another_spelling(writer, agent_remote):
    agent_remote.commit("agent infrastructure", {"SCHEMA.md": page("Schema"), "skill/SKILL.md": page("Skill")})
    for path in ("schema.md", "Skill/SKILL.md"):  # the files SCHEMA.md and skill/SKILL.md
        with pytest.raises(SourceError, match="ignore globs"):
            await write(writer, put(path, NOTES))
    assert at(agent_remote, "main", "SCHEMA.md") == page("Schema")


@pytest.mark.parametrize(
    ("call", "expected"),
    [
        ({"client": None}, "authenticated client"),
        ({"changes": [put("../outside.md", NOTES)]}, "invalid page path"),
        ({"changes": [put("homelab/notes.md", NOTES), put("notes.txt", NOTES)]}, "changes[1]: invalid page path"),
        ({"changes": [move("homelab/host.md", ".git/hooks.md")]}, "changes[0]: invalid page path"),  # `to` as well
        ({"changes": [put("homelab/notes.md", "a\0b")]}, "NUL"),
        ({"changes": [put(f"p{i}.md", NOTES) for i in range(21)]}, "between 1 and 20"),
        ({"message": "two\nlines"}, "one non-empty line"),
        ({"message": "nul\0byte"}, "one non-empty line"),
        ({"message": "x" * 201}, "one non-empty line"),
        ({"message": "evil‮txt.md"}, "one non-empty line"),  # noqa: PLE2502 -- a bidi override spoofs a message
        ({"base": "HEAD~1"}, "base must be a commit id"),
    ],
)
async def test_bad_calls_are_refused_before_any_git_work(writer, call, expected):
    call = {"client": "laptop", "message": "m", "changes": [put("homelab/notes.md", NOTES)], **call}
    CLIENT.set(call["client"])
    with pytest.raises(SourceError) as exc:
        await writer.write(call["message"], call["changes"], call.get("base", ""))
    assert expected in str(exc.value)
    assert not writer.clone.directory.exists()


def test_messages_may_hold_other_spaces():
    message = "Add disk notes　now"  # narrow no-break (as LLMs emit it), no-break, ideographic space
    assert write_module._one_line(message, "message") == message


async def test_unchanged_pages_are_refused(writer, agent_remote):
    with pytest.raises(SourceError, match="nothing to change"):
        await write(writer, put("homelab/host.md", at(agent_remote, "main", "homelab/host.md")))


async def test_base_guards_against_changes_since_the_read(writer, agent_remote):
    read_at = refs(agent_remote)["refs/heads/main"][:10]
    agent_remote.commit("someone edits the host page", {"homelab/host.md": page("Host", "## Facts\n- **CPU**: M4 Max\n")})
    agent_remote.git("rm", "--quiet", "homelab/ports.md")
    agent_remote.commit("someone deletes the ports page")
    for change, path in ((edit("homelab/host.md", "M4 Max", "M4 Ultra"), "homelab/host.md"),
                         (move("README.md", "homelab/ports.md"), "homelab/ports.md")):  # `to` counts too
        with pytest.raises(SourceError) as exc:
            await write(writer, change, base=read_at)
        assert f"changed since base {read_at}: {path}" in str(exc.value)
    await write(writer, put("homelab/notes.md", NOTES), base=read_at)  # untouched since: fine
    with pytest.raises(SourceError, match="unknown base"):
        await write(writer, put("homelab/other.md", NOTES), base="0" * 40)


async def test_a_refused_base_is_followed_by_reads_of_the_head_the_write_saw(writer, agent_remote):
    await writer.mirror.ensure()  # reads now serve this commit for pull_ttl
    read_at = writer.mirror.head
    new = agent_remote.commit("someone edits the host page", {"homelab/host.md": page("Host", "- **CPU**: M4 Max\n")})
    with pytest.raises(SourceError, match="changed since base"):
        await write(writer, edit("homelab/host.md", "M4", "M4 Pro"), base=read_at[:10])
    await writer.mirror.ensure()  # "read them again" must not return the commit the agent already has
    assert writer.mirror.head == new


@pytest.mark.skipif(not CASE_INSENSITIVE, reason="needs a case-insensitive file system (macOS)")
async def test_base_guard_holds_in_another_spelling(writer, agent_remote):
    read_at = refs(agent_remote)["refs/heads/main"][:10]
    agent_remote.commit("someone edits the host page", {"homelab/host.md": page("Host", "## Facts\n- **CPU**: M4 Max\n")})
    with pytest.raises(SourceError, match=f"changed since base {read_at}: homelab/host.md"):  # git's spelling
        await write(writer, put("homelab/HOST.md", NOTES), base=read_at)
    assert "M4 Max" in at(agent_remote, "main", "homelab/host.md")


async def test_validator_errors_block_and_come_back_all_at_once(writer, agent_remote):
    before = refs(agent_remote)
    with pytest.raises(SourceError) as exc:
        await write(writer, put("homelab/notes.md", INVALID), delete("homelab/host.md"))
    text = str(exc.value)
    assert text.startswith("validation failed with")
    assert "error TITLE homelab/notes.md" in text
    assert "error LINK README.md" in text and "(not in your change)" in text  # README links the deleted page
    assert "warning INDEX homelab/notes.md" in text  # warnings come along, so one round fixes everything
    assert refs(agent_remote) == before


async def test_a_validator_that_cannot_run_writes_nothing(writer, agent_remote, monkeypatch):
    def failing(root, origin):
        raise ValidateError(f"git failed in {root}/homelab")

    monkeypatch.setattr(write_module, "validate_repo", failing)
    before = refs(agent_remote)
    with pytest.raises(SourceError) as exc:
        await write(writer, put("homelab/notes.md", NOTES))
    assert str(exc.value) == "wiki: validation could not run: git failed in homelab"  # no host path
    assert refs(agent_remote) == before


@pytest.mark.parametrize("broken", [None, "not = [valid"], ids=["missing", "unparsable"])
async def test_no_writes_without_a_valid_schema(writer, agent_remote, broken):
    if broken is None:
        agent_remote.commit("drop the schema", delete=["wiki-schema.toml"])
    else:
        agent_remote.commit("break the schema", {"wiki-schema.toml": broken})
    before = refs(agent_remote)
    with pytest.raises(SourceError, match="wiki-schema.toml") as exc:
        await write(writer, put("homelab/notes.md", NOTES))
    assert str(writer.clone.directory) not in str(exc.value)  # the host's paths stay out of the answer
    assert refs(agent_remote) == before


async def test_a_schema_changed_by_a_pull_counts_for_the_next_write(writer, agent_remote):
    await write(writer, put("homelab/notes.md", NOTES))
    agent_remote.git("pull", "--quiet", "--ff-only", "origin", "main")
    schema = at(agent_remote, "main", "wiki-schema.toml") + "bogus = 1\n"
    agent_remote.commit("break the schema", {"wiki-schema.toml": schema})  # the writer loads the schema per write
    before = refs(agent_remote)
    with pytest.raises(SourceError, match="bogus"):
        await write(writer, edit("homelab/notes.md", "2 TB", "4 TB"))
    assert refs(agent_remote) == before
    assert "2 TB" in at(agent_remote, "main", "homelab/notes.md")


async def test_write_reports_a_branch_that_moved_meanwhile(writer, agent_remote, monkeypatch):
    run = writer.clone.git.run

    async def racing(*args, **kwargs):
        if args[0] == "push":
            agent_remote.commit("someone else", {"homelab/other.md": page("Other")})
        return await run(*args, **kwargs)

    monkeypatch.setattr(writer.clone.git, "run", racing)
    with pytest.raises(SourceError, match="moved while writing"):
        await write(writer, edit("homelab/host.md", "M4", "M4 Pro"))
    assert "M4 Pro" not in at(agent_remote, "main", "homelab/host.md")


@pytest.mark.parametrize("on_top", [False, True], ids=["tip", "someone-pushed-on-top"])
async def test_a_push_that_landed_counts_although_git_failed(writer, agent_remote, monkeypatch, on_top):
    run = writer.clone.git.run
    landed = []

    async def late(*args, **kwargs):  # the remote took the push, then git timed out
        out = await run(*args, **kwargs)
        if args[0] == "push":
            landed.append(refs(agent_remote)["refs/heads/main"][:10])
            if on_top:  # and the branch moved on before the follow-up fetch
                agent_remote.git("pull", "--quiet", "--ff-only", "origin", "main")
                agent_remote.commit("someone else", {"homelab/other.md": page("Other")})
            raise GitError("git push timed out")
        return out

    monkeypatch.setattr(writer.clone.git, "run", late)
    env = await write(writer, edit("homelab/host.md", "M4", "M4 Pro"))
    assert env.items[0].ref == landed[0]


async def test_write_does_not_claim_nothing_was_written_when_it_cannot_check(writer, agent_remote, monkeypatch, caplog):
    run = writer.clone.git.run
    pushed = []

    async def dark(*args, **kwargs):  # the push lands, git fails, and the follow-up fetch fails too
        if pushed and args[0] == "fetch":
            raise GitError("git fetch timed out")
        out = await run(*args, **kwargs)
        if args[0] == "push":
            pushed.append(True)
            raise GitError("git push timed out")
        return out

    monkeypatch.setattr(writer.clone.git, "run", dark)
    with pytest.raises(SourceError) as exc:
        await write(writer, edit("homelab/host.md", "M4", "M4 Pro"))
    assert "nothing was written" not in str(exc.value)  # it was: the agent must look before it writes again
    assert "M4 Pro" in at(agent_remote, "main", "homelab/host.md")
    assert "not confirmed" in caplog.text  # the only trace on the server


@pytest.mark.parametrize("on", [False, True], ids=["off", "on"])
async def test_push_logs_sha_only_without_switch(writer, agent_remote, caplog, on):
    caplog.set_level(logging.INFO, logger="thalamus.sources.wiki.write")
    set_log_queries(on)
    await write(writer, put("homelab/notes.md", NOTES))
    assert f"pushed {refs(agent_remote)['refs/heads/main'][:10]} to " in caplog.text
    assert ("to main" in caplog.text) is on


def reject_pushes(remote):
    hook = remote.bare / "hooks" / "pre-receive"  # stands in for branch protection
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)


async def test_write_reports_a_rejected_push(writer, agent_remote):
    reject_pushes(agent_remote)  # a token without write permission fails the same way
    with pytest.raises(SourceError, match="branch protection"):
        await write(writer, edit("homelab/host.md", "M4", "M4 Pro"))


async def test_each_write_starts_from_the_remote_branch(writer, agent_remote):
    with pytest.raises(SourceError):  # leaves a local commit behind
        await write(writer, put("homelab/broken.md", INVALID))
    (writer.clone.directory / "homelab" / "stray.md").write_text("# Stray\n")
    (writer.clone.directory / "homelab" / "ports.md").write_text("garbage\n")
    await write(writer, edit("homelab/host.md", "M4", "M4 Pro"))
    tree = files(agent_remote)
    assert "homelab/broken.md" not in tree and "homelab/stray.md" not in tree
    assert "garbage" not in at(agent_remote, "main", "homelab/ports.md")


async def test_concurrent_writes_take_turns(writer, agent_remote):
    CLIENT.set("laptop")
    await asyncio.gather(
        writer.write("first", [edit("homelab/host.md", "M4", "M4 Pro")]),
        writer.write("second", [edit("homelab/ports.md", "TEI embed", "TEI")]),
    )
    subjects = agent_remote.git("log", "-2", "--format=%s", "main", cwd=agent_remote.bare).split()
    assert sorted(subjects) == ["first", "second"]


async def test_a_write_finishes_after_its_caller_gave_up(writer, agent_remote, caplog):
    caplog.set_level(logging.INFO, logger="thalamus.sources.wiki.write")
    CLIENT.set("laptop")
    caller = asyncio.create_task(writer.write("late", [edit("homelab/host.md", "M4", "M4 Pro")]))
    await asyncio.sleep(0)  # the caller starts the write task
    caller.cancel()
    with pytest.raises(asyncio.CancelledError):
        await caller
    async with writer._lock:  # the write task took the lock first and holds it until it is done
        pass
    await asyncio.sleep(0)  # its done callback runs next
    assert "M4 Pro" in at(agent_remote, "main", "homelab/host.md")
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


async def test_write_through_the_mcp_server(agent_remote, tmp_path, monkeypatch):
    _, served = wiki_server(agent_remote, tmp_path, monkeypatch)
    main = refs(agent_remote)["refs/heads/main"]
    read_tools = {"wiki_search", "wiki_read", "wiki_list", "wiki_check", "wiki_history", "memory_guide"}
    async with served as mcp:
        async with asgi_client(mcp, auth="tok-hermes") as client:
            assert {tool.name for tool in await client.list_tools()} == read_tools
        async with asgi_client(mcp, auth="tok-laptop") as client:
            assert {tool.name for tool in await client.list_tools()} == read_tools | {"wiki_write"}  # write reads
            before = (await client.call_tool("wiki_read", {"path": "homelab/host.md"})).structured_content["items"][0]
            changes = [{"op": "edit", "path": "homelab/host.md", "old": "M4", "new": "M4 Pro"}]
            args = {"message": "Host CPU", "changes": changes, "base": before["meta"]["commit"]}
            result = await client.call_tool("wiki_write", args)
            read = await client.call_tool("wiki_read", {"path": "homelab/host.md"})  # the read mirror follows
            stale = {"op": "edit", "path": "homelab/host.md", "old": "M4 Pro", "new": "M4 Max"}
            with pytest.raises(ToolError, match="changed since base"):  # `base` names the commit before the write
                await client.call_tool("wiki_write", {**args, "changes": [stale]})
    new = refs(agent_remote)["refs/heads/main"]
    assert new != main and new_branches(agent_remote) == []
    log = agent_remote.git("log", "-1", "--format=%an|%B", "main", cwd=agent_remote.bare)
    assert log.startswith("Thalamus|Host CPU\n") and "Client: laptop" in log
    assert "- **CPU**: M4 Pro" in at(agent_remote, "main", "homelab/host.md")
    item = result.structured_content["items"][0]
    assert item["ref"] == item["meta"]["commit"] == new[:10]
    assert result.structured_content["trust"] is None and "trust" not in item  # a commit is no page
    item = read.structured_content["items"][0]
    assert "- **CPU**: M4 Pro" in item["content"] and item["meta"]["commit"] == new[:10]
    assert item["meta"]["author"] == "agent:laptop"
