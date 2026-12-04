import pytest

from thalamus.sources.wiki.settings import (
    SettingsError,
    WikiSettings,
    agents_allowed,
    read_settings,
    settings_issue,
)


def settings(root, text):
    (root / "_meta").mkdir(parents=True, exist_ok=True)
    (root / "_meta" / "wiki.toml").write_text(text, encoding="utf-8")


def test_valid_settings_are_read(tmp_path):
    settings(tmp_path, 'maintainer = "tc"\naccepts = ["facts"]\npages = false\nagents = true\n')
    assert read_settings(tmp_path) == WikiSettings("tc", ("facts",), False, True)
    assert settings_issue(tmp_path) is None


def test_defaults_are_spines(tmp_path):
    settings(tmp_path, 'maintainer = "tc"\n')
    assert read_settings(tmp_path) == WikiSettings("tc", ("chats",), True, False)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "maintainer is missing"),
        ('maintainer = "a:b"\n', "must not contain ':'"),
        ('maintainer = "spine"\n', "must not be 'spine'"),
        ('maintainer = " x"\n', "surrounding whitespace"),
        ('maintainer = ""\n', "non-empty"),
        ('maintainer = "a\\u0007"\n', "control characters"),
        ("maintainer = 3\n", "non-empty"),
        ('maintainer = "tc"\npages = "ja"\n', "pages must be true or false"),
        ('maintainer = "tc"\nagents = 1\n', "agents must be true or false"),
        ('maintainer = "tc"\naccepts = ["wiki"]\n', "accepts must be"),
        ('maintainer = "tc"\naccepts = [[1]]\n', "accepts must be"),
        ('maintainer = "tc"\naccepts = [{x = 1}]\n', "accepts must be"),
        ('maintainer = "tc"\naccepts = "chats"\n', "accepts must be"),
        ('maintainer = "tc"\nunknown = "x"\n', "unknown key unknown"),
        ("maintainer = [\n", "not valid TOML"),
    ],
)
def test_invalid_settings_are_refused(tmp_path, text, message):
    settings(tmp_path, text)
    with pytest.raises(SettingsError, match=message) as exc:
        read_settings(tmp_path)
    assert str(exc.value).startswith("_meta/wiki.toml:")
    assert not agents_allowed(tmp_path)
    issue = settings_issue(tmp_path)
    assert (issue.code, issue.severity, issue.path, issue.line) == ("SETTINGS", "error", "_meta/wiki.toml", 1)
    assert issue.message == str(exc.value)
    assert issue.fix == (
        "the maintainer adds it (Spine: spine wiki init/settings; a wiki without a Spine sink: by hand)"
    )


def test_a_missing_file_is_an_error(tmp_path):
    with pytest.raises(SettingsError, match="missing; every wiki needs one with a maintainer"):
        read_settings(tmp_path)
    assert not agents_allowed(tmp_path)


def test_agents_may_write_when_the_wiki_says_so(tmp_path):
    settings(tmp_path, 'maintainer = "tc"\naccepts = ["chats"]\npages = true\nagents = true\n')
    assert agents_allowed(tmp_path)


def test_agents_true_without_a_maintainer_keeps_agents_out(tmp_path):
    settings(tmp_path, "agents = true\n")
    assert not agents_allowed(tmp_path)


@pytest.mark.parametrize("text", ['maintainer = "tc"\nagents = false\n', 'maintainer = "tc"\n'])
def test_anything_but_agents_true_keeps_agents_out(tmp_path, text):
    settings(tmp_path, text)
    assert not agents_allowed(tmp_path)


def test_not_utf8_is_refused(tmp_path):
    (tmp_path / "_meta").mkdir()
    (tmp_path / "_meta" / "wiki.toml").write_bytes(b'maintainer = "tc"\n# \xff\n')
    with pytest.raises(SettingsError, match="not UTF-8"):
        read_settings(tmp_path)


@pytest.mark.parametrize("linked", ["file", "folder"])
def test_a_symlink_is_refused(tmp_path, linked):
    elsewhere = tmp_path / "elsewhere"
    settings(elsewhere, 'maintainer = "tc"\nagents = true\n')
    root = tmp_path / "wiki"
    root.mkdir()
    if linked == "file":
        (root / "_meta").mkdir()
        (root / "_meta" / "wiki.toml").symlink_to(elsewhere / "_meta" / "wiki.toml")
    else:
        (root / "_meta").symlink_to(elsewhere / "_meta")
    with pytest.raises(SettingsError, match="symlink"):
        read_settings(root)
    assert not agents_allowed(root)


def test_a_folder_in_place_of_the_file_is_refused(tmp_path):
    (tmp_path / "_meta" / "wiki.toml").mkdir(parents=True)
    with pytest.raises(SettingsError):
        read_settings(tmp_path)
