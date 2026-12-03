import pytest

from thalamus.sources.wiki.settings import agents_allowed


def settings(root, text):
    (root / "_meta").mkdir(parents=True, exist_ok=True)
    (root / "_meta" / "wiki.toml").write_text(text, encoding="utf-8")


def test_agents_may_write_when_the_wiki_says_so(tmp_path):
    settings(tmp_path, 'maintainer = "tc"\naccepts = ["chats"]\npages = true\nagents = true\n')
    assert agents_allowed(tmp_path)


def test_without_settings_agents_may_not_write(tmp_path):
    assert not agents_allowed(tmp_path)


@pytest.mark.parametrize(
    "text",
    [
        'maintainer = "tc"\nagents = false\n',
        'maintainer = "tc"\n',  # no `agents`
        'agents = "true"\n',  # a text, not true
        "agents = 1\n",
        "agents = [true\n",  # no TOML
        "[agents]\nwrite = true\n",
    ],
)
def test_anything_but_agents_true_keeps_agents_out(tmp_path, text):
    settings(tmp_path, text)
    assert not agents_allowed(tmp_path)


def test_other_keys_are_not_checked(tmp_path):
    settings(tmp_path, 'agents = true\nmaintainer = 3\nunknown = "x"\n')  # Spine owns the format
    assert agents_allowed(tmp_path)


def test_not_utf8_keeps_agents_out(tmp_path):
    (tmp_path / "_meta").mkdir()
    (tmp_path / "_meta" / "wiki.toml").write_bytes(b"agents = true\n# \xff\n")
    assert not agents_allowed(tmp_path)


@pytest.mark.parametrize("linked", ["file", "folder"])
def test_a_symlink_keeps_agents_out(tmp_path, linked):
    elsewhere = tmp_path / "elsewhere"
    settings(elsewhere, "agents = true\n")
    root = tmp_path / "wiki"
    root.mkdir()
    if linked == "file":
        (root / "_meta").mkdir()
        (root / "_meta" / "wiki.toml").symlink_to(elsewhere / "_meta" / "wiki.toml")
    else:
        (root / "_meta").symlink_to(elsewhere / "_meta")
    assert not agents_allowed(root)


def test_a_folder_in_place_of_the_file_keeps_agents_out(tmp_path):
    (tmp_path / "_meta" / "wiki.toml").mkdir(parents=True)
    assert not agents_allowed(tmp_path)
