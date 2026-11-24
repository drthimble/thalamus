import sys

import pytest

from knowledge_proxy.sources.wiki.pages import is_ignored, load_pages

DEFAULT_IGNORE = ["_*.md", "**/_*.md"]


@pytest.mark.parametrize(
    "path,patterns,ignored",
    [
        ("_template.md", ["**/_*.md"], True),
        ("kitchen/_recipe_template.md", ["**/_*.md"], True),
        ("kitchen/_recipe_template.md", ["_*.md"], False),
        ("skill/SKILL.md", ["skill/**"], True),
        ("garden/lavendel.md", DEFAULT_IGNORE, False),
    ],
)
def test_is_ignored(path, patterns, ignored):
    assert is_ignored(path, patterns) is ignored


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need extra rights on Windows")
def test_load_pages_skips_git_symlinks_ignored_and_undecodable(remote):
    (remote.work / "broken.md").write_bytes(b"# Broken \xff\n")
    (remote.work / "notes.txt").write_text("not markdown")
    (remote.work / ".git" / "note.md").write_text("# in git\n")
    elsewhere = remote.work.parent / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "x.md").write_text("# x\n")
    (remote.work / "linked").symlink_to(elsewhere, target_is_directory=True)
    pages = load_pages(remote.work, DEFAULT_IGNORE)
    assert sorted(pages) == [
        "README.md",
        "drafts/idea.md",
        "garden/apfelbaum-goldparmäne.md",
        "garden/lavendel.md",
        "homelab/network.md",
        "homelab/ports.md",
        "kitchen/new-name.md",
        "kitchen/weizensauerteig.md",
    ]
    assert pages["garden/lavendel.md"].title == "Lavendel"
    assert "escape.md" not in pages and "_template.md" not in pages
