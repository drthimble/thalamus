import sys

import pytest

from thalamus.sources.wiki.pages import is_ignored, load_pages, spine_files

DEFAULT_IGNORE = ["**/_*", "**/_*/**"]


@pytest.mark.parametrize(
    "path,patterns,ignored",
    [
        ("_template.md", ["**/_*.md"], True),
        ("kitchen/_recipe_template.md", ["**/_*.md"], True),
        ("kitchen/_recipe_template.md", ["_*.md"], False),
        ("skill/SKILL.md", ["skill/**"], True),
        ("garden/lavendel.md", DEFAULT_IGNORE, False),
        # the default: a path segment starting with "_" is infrastructure, at any depth
        ("_template.md", DEFAULT_IGNORE, True),
        ("_meta/review.md", DEFAULT_IGNORE, True),
        ("a/_Sidebar.md", DEFAULT_IGNORE, True),
        ("a/_meta/b/c.md", DEFAULT_IGNORE, True),
        ("notes/x.md", DEFAULT_IGNORE, False),
        ("SCHEMA.md", DEFAULT_IGNORE, False),
        ("a_b/x_y.md", DEFAULT_IGNORE, False),
    ],
)
def test_is_ignored(path, patterns, ignored):
    assert is_ignored(path, patterns) is ignored


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need extra rights on Windows")
def test_load_pages_skips_git_symlinks_ignored_and_undecodable(remote):
    (remote.work / "broken.md").write_bytes(b"# Broken \xff\n")
    (remote.work / "notes.txt").write_text("not markdown")
    (remote.work / ".git" / "note.md").write_text("# in git\n")
    (remote.work / "_meta").mkdir(exist_ok=True)
    (remote.work / "_meta" / "review.md").write_text("# Review\n")
    elsewhere = remote.work.parent / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "x.md").write_text("# x\n")
    (remote.work / "linked").symlink_to(elsewhere, target_is_directory=True)
    pages = load_pages(remote.work, DEFAULT_IGNORE, spine_files(remote.work))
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
    assert "escape.md" not in pages and "_template.md" not in pages and "_meta/review.md" not in pages


FIXED = {
    "README.md": "# Wiki\n",
    "INDEX.md": "# Index\n",
    "SCHEMA.md": "# Schema\n",
    "chats/2026/README.md": "# 2026\n",
    "chats/26/README.md": "# 26\n",
    "chats/2026/x/README.md": "# x\n",
    "kitchen/README.md": "# Kitchen\n",
    "kitchen/INDEX.md": "# Kitchen index\n",
    "notes.md": "# Notes\n",
}


def _wiki(root, settings, files=FIXED):
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8")
    if settings is not None:
        (root / "_meta").mkdir(exist_ok=True)
        (root / "_meta" / "wiki.toml").write_text(settings, encoding="utf-8")
    return {path: (page.author, page.kind) for path, page in load_pages(root, DEFAULT_IGNORE, spine_files(root)).items()}


def test_spine_files_count_as_spines_in_a_wiki_with_topic_pages(tmp_path):
    """README.md, INDEX.md, SCHEMA.md at the root and chats/<year>/README.md without an author are Spine's topic pages
    in a wiki with `pages = true` (the default); nowhere else."""
    found = _wiki(tmp_path, 'maintainer = "tc"\n')
    spines = {path for path, who in found.items() if who == ("spine", "topic")}
    assert spines == {"README.md", "INDEX.md", "SCHEMA.md", "chats/2026/README.md"}
    for path in ("chats/26/README.md", "chats/2026/x/README.md", "kitchen/README.md", "kitchen/INDEX.md", "notes.md"):
        assert found[path] == (None, "human")


def test_an_author_in_the_head_wins_over_the_assumption(tmp_path):
    readme = "---\nauthor: tcgoellnitz\nupdated: 2026-12-01\n---\n# Wiki\n"
    found = _wiki(tmp_path, 'maintainer = "tc"\npages = true\n', {**FIXED, "README.md": readme})
    assert found["README.md"] == ("tcgoellnitz", "human")
    assert found["INDEX.md"] == ("spine", "topic")


@pytest.mark.parametrize(
    "settings",
    ['maintainer = "tc"\npages = false\n', None, 'maintainer = "spine"\n', "pages = true\n"],
    ids=["pages-false", "missing", "invalid-maintainer", "no-maintainer"],
)
def test_spine_files_stay_human_without_topic_pages(tmp_path, settings):
    """Without valid settings that say `pages = true` no file is Spine's by its path."""
    found = _wiki(tmp_path, settings)
    assert all(who == (None, "human") for who in found.values())
