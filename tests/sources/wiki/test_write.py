import shutil

import pytest

from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.wiki.schema import validate_repo
from knowledge_proxy.sources.wiki.write import Change, apply_changes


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


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (edit("homelab/host.md", "nowhere", "x"), "occurs 0 times"),
        (edit("README.md", "homelab/", "lab/"), "occurs 2 times"),
        (edit("homelab/missing.md", "a", "b"), "no such page"),
        (move("homelab/host.md", "homelab/ports.md"), "exists already"),
        (move("homelab/missing.md", "homelab/x.md"), "no such page"),
        (delete("homelab/missing.md"), "no such page"),
        (put("homelab/big.md", page("Big", "x" * 2000)), "larger than 1 KB"),
        (edit("homelab/host.md", "M4", "M4 " + "x" * 2000), "larger than 1 KB"),
        (put("skill/new.md", NOTES), "ignore globs"),
        (move("homelab/host.md", "skill/host.md"), "ignore globs"),
        (put("linked/new.md", NOTES), "symlink"),
        (edit("linked/host.md", "M4", "M5"), "symlink"),
        (put("escape.md", NOTES), "symlink"),  # the page itself is a symlink leaving the repo
        (edit("escape.md", "Secret", "x"), "symlink"),
    ],
)
def test_bad_changes_are_named(tree, change, expected):
    with pytest.raises(SourceError) as exc:
        apply_changes(tree, [put("homelab/notes.md", NOTES), change], ["skill/**"], max_kb=1)
    assert f"changes[1] ({change.op} {change.path})" in str(exc.value)
    assert expected in str(exc.value)
