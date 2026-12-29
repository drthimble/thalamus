import os
import stat
import tomllib
from pathlib import Path

import pytest
import tomlkit

from thalamus.core.config import ConfigError, load_config
from thalamus.core.config_edit import ConfigEditor, add_include, probe_config, remove_table, set_table, write_secret

HINDSIGHT = '[hindsight.mini]\nurl = "http://h:1"\n'


def write(tmp_path, text, name="t.toml"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def probe(path):
    probe_config(path, (), env={})


def test_update_keeps_comments(tmp_path):
    p = write(tmp_path, "# top\n[server]\nport = 8700  # fixed\n")
    ConfigEditor(p, probe).update(lambda d: set_table(d, ("hindsight", "mini"), {"url": "http://h:1"}))
    text = p.read_text()
    assert (
        "# top" in text
        and "port = 8700  # fixed" in text
        and load_config(p, clients=False).connections["hindsight"]["mini"]
    )


def test_set_table_touches_only_changed_keys(tmp_path):
    p = write(
        tmp_path,
        HINDSIGHT + '\n[sources.hs]\nhindsight = "mini"\nbank = "b"\ntrust = "selected"  # why\npurpose = "old"\n'
        "old_key = 1\n",
    )
    values = {"hindsight": "mini", "bank": "b", "trust": "selected", "purpose": "new"}
    ConfigEditor(p, probe).update(lambda d: set_table(d, ("sources", "hs"), values))
    text = p.read_text()
    assert 'trust = "selected"  # why' in text and 'purpose = "new"' in text and "old_key" not in text
    assert load_config(p, clients=False).sources["hs"] == values


def test_set_table_writes_a_changed_type():
    doc = tomlkit.parse("[t]\nflag = 1\n")
    set_table(doc, ("t",), {"flag": True})
    assert tomlkit.dumps(doc) == "[t]\nflag = true\n"


def test_set_table_nested_dicts_become_subtables(tmp_path):
    p = write(tmp_path, HINDSIGHT)
    values = {"hindsight": "mini", "bank": "b", "purpose": "p", "explore": {"timeout": "5s"}}
    ConfigEditor(p, probe).update(lambda d: set_table(d, ("sources", "hs"), values))
    assert "[sources.hs.explore]" in p.read_text()
    assert load_config(p, clients=False).sources["hs"]["explore"] == {"timeout": "5s"}


def test_set_table_refuses_a_value_where_a_table_belongs():
    doc = tomlkit.parse("hindsight = 3\n")
    with pytest.raises(ConfigError, match=r"\[hindsight\] must be a table"):
        set_table(doc, ("hindsight", "mini"), {"url": "http://h:1"})


def test_remove_table(tmp_path):
    p = write(tmp_path, "# top\n" + HINDSIGHT + '\n[lightrag.x]\nurl = "http://l:1"\n')
    editor = ConfigEditor(p, probe)
    editor.update(lambda d: remove_table(d, ("hindsight", "mini")))
    editor.update(lambda d: remove_table(d, ("hindsight", "gone")))  # missing: nothing to do
    config = load_config(p, clients=False)
    assert config.connections["hindsight"] == {} and "x" in config.connections["lightrag"]
    assert "# top" in p.read_text()


EXAMPLE = (Path(__file__).parents[2] / "thalamus.toml.example").read_text(encoding="utf-8")
HEADERS = [line.strip("[]\n") for line in EXAMPLE.splitlines(keepends=True) if line.startswith("[")]


@pytest.mark.parametrize("name", HEADERS)
def test_removing_a_table_leaves_the_comments_of_the_next_one(name):
    doc = tomlkit.parse(EXAMPLE)
    remove_table(doc, name.split("."))
    text = tomlkit.dumps(doc)
    # Every whole-line comment is still there, but those between the table's own keys and of tables below it.
    start = EXAMPLE.index(f"\n[{name}]\n") + 1
    follow = [EXAMPLE.index(f"\n[{n}]\n") + 1 for n in HEADERS if not f"{n}.".startswith(f"{name}.")]
    end = min((at for at in follow if at > start), default=len(EXAMPLE))
    section = EXAMPLE[start:end].splitlines()
    last_key = max(at for at, line in enumerate(section) if line and line[0] not in "# ")
    kept = EXAMPLE[:start].splitlines() + section[last_key + 1 :] + EXAMPLE[end:].splitlines()
    comments = [line for line in kept if line.startswith("#")]
    assert [line for line in text.splitlines() if line.startswith("#")] == comments
    left = tomllib.loads(EXAMPLE)
    where = left
    *parents, last = name.split(".")
    for parent in parents:
        where = where[parent]
    del where[last]
    found = tomllib.loads(text)
    assert {k: v for k, v in found.items() if v} == {k: v for k, v in left.items() if v}


@pytest.mark.parametrize(
    ("before", "after"),
    [
        # the first table: its comment goes above the next one
        ("top = 1\n[wikis.a]\nx = 1\n\n# b\n[wikis.b]\ny = 2\n", "top = 1\n\n# b\n[wikis.b]\ny = 2\n"),
        # the only one, with a table commented out behind it
        ("top = 1\n[wikis.a]\nx = 1\n\n# [wikis.b]\n# y = 2\n", "top = 1\n\n# [wikis.b]\n# y = 2\n"),
        # nothing but a blank line behind it: no second one is left
        ("[wikis.z]\nz = 0\n\n[wikis.a]\nx = 1\n\n[wikis.b]\ny = 2\n", "[wikis.z]\nz = 0\n\n[wikis.b]\ny = 2\n"),
    ],
)
def test_removing_a_table_where_little_stands_around_it(before, after):
    doc = tomlkit.parse(before)
    remove_table(doc, ("wikis", "a"))
    assert tomlkit.dumps(doc) == after


def test_probe_failure_writes_nothing(tmp_path):
    p = write(tmp_path, HINDSIGHT)
    editor = ConfigEditor(p, probe)
    before = p.read_bytes()
    with pytest.raises(ConfigError, match="timeout"):
        editor.update(
            lambda d: set_table(
                d, ("sources", "hs"), {"hindsight": "mini", "bank": "b", "purpose": "p", "timeout": "abc"}
            )
        )
    assert p.read_bytes() == before and list(tmp_path.glob(".*.tmp")) == []


def test_value_the_model_accepts_is_written(tmp_path):
    p = write(tmp_path, HINDSIGHT)
    values = {"hindsight": "mini", "bank": "b", "purpose": "p", "timeout": "1s"}
    ConfigEditor(p, probe).update(lambda d: set_table(d, ("sources", "hs"), values))
    assert load_config(p, clients=False).sources["hs"]["timeout"] == "1s"
    assert list(tmp_path.glob(".*.tmp")) == []


def test_probe_reads_no_token(tmp_path):
    p = write(tmp_path, HINDSIGHT.replace("\n", '\ntoken_file = "secrets/missing"\n', 1))
    p.write_text(p.read_text() + '[sources.hs]\nhindsight = "mini"\nbank = "b"\npurpose = "p"\n')
    probe_config(p, (), env={})  # the token file does not exist: not read


def test_probe_skips_clients(tmp_path):
    p = write(tmp_path, '[clients.c]\ntoken_sha256 = "not a hash"\n')
    probe_config(p, (), env={})


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_update_keeps_the_file_mode(tmp_path):
    p = write(tmp_path, "[server]\nport = 8700\n")
    p.chmod(0o640)
    ConfigEditor(p, probe).update(lambda d: set_table(d, ("server",), {"port": 8701}))
    assert stat.S_IMODE(p.stat().st_mode) == 0o640


def test_add_include_once_before_tables(tmp_path):
    p = write(tmp_path, "[server]\nport = 8700\n")
    assert add_include(p, tmp_path / "spine.toml") is True and add_include(p, tmp_path / "spine.toml") is False
    assert load_config(p, clients=False).include == ((tmp_path / "spine.toml").resolve(),)


def test_add_include_matches_a_relative_entry(tmp_path):
    p = write(tmp_path, 'include = ["spine.toml"]  # Spine\n[server]\nport = 8700\n')
    assert add_include(p, tmp_path / "spine.toml") is False
    assert add_include(p, tmp_path / "other.toml") is True
    assert "# Spine" in p.read_text()
    assert load_config(p, clients=False).include == (
        (tmp_path / "spine.toml").resolve(),
        (tmp_path / "other.toml").resolve(),
    )


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_write_secret_private_and_stripped(tmp_path):
    assert write_secret(tmp_path / "t.toml", "x-token", "tok\n") == "secrets/x-token"
    path = tmp_path / "secrets" / "x-token"
    assert path.read_text() == "tok"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 and stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert write_secret(tmp_path / "t.toml", "x-token", "new") == "secrets/x-token" and path.read_text() == "new"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert [f.name for f in path.parent.iterdir()] == ["x-token"]


def test_write_secret_refuses_control_characters(tmp_path):
    with pytest.raises(ValueError) as exc:
        write_secret(tmp_path / "t.toml", "x-token", "to\u200bk")
    assert "to" not in str(exc.value)


def test_write_secret_refuses_empty(tmp_path):
    with pytest.raises(ValueError):
        write_secret(tmp_path / "t.toml", "x-token", " \n")
    assert not (tmp_path / "secrets" / "x-token").exists()


@pytest.mark.parametrize("name", ["", ".", "..", "../x", "a/b"])
def test_write_secret_refuses_a_path_as_name(tmp_path, name):
    with pytest.raises(ValueError):
        write_secret(tmp_path / "t.toml", name, "tok")


SEMANTIC = '[semantic]\nembed_url = "http://e:1/v1/embeddings"\nrerank_url = "http://r:1/v1/rerank"\n'


def test_probe_rejects_invalid_semantic(tmp_path):
    probe(write(tmp_path, SEMANTIC))
    with pytest.raises(ConfigError, match=r"\[semantic\]"):
        probe(write(tmp_path, SEMANTIC.replace("http://e:1/v1/embeddings", "ftp://x")))


def test_probe_rejects_search_all_without_semantic(tmp_path):
    search_all = '[search_all]\npurpose = "All."\n'
    probe(write(tmp_path, SEMANTIC + search_all))
    with pytest.raises(ConfigError, match=r"\[search_all\] needs \[semantic\]"):
        probe(write(tmp_path, search_all))
    with pytest.raises(ConfigError, match=r"\[search_all\]"):
        probe(write(tmp_path, SEMANTIC + '[search_all]\npurpose = ""\n'))


LONG = (
    "Authoritative, human-curated current facts: ports, configs, paths, host setups, recipes, plant care. Check here "
    "first before stating any hard current fact; on conflict with Hindsight the wiki wins for current facts."
)


@pytest.mark.parametrize(
    "text",
    [
        LONG,
        LONG.replace(". ", ".   "),  # runs of spaces at the cuts
        LONG + '\n\nSecond paragraph with "quotes", a \\backslash, a\ttab and a quote at the end: "',
        "x" * 150 + " " + "y" * 30,  # a word longer than a line
        "  leading spaces " * 12,
        'ends in a quote """' + " word" * 30 + '"',
    ],
)
def test_a_long_purpose_is_a_triple_quoted_block_that_reads_back_unchanged(text):
    doc = tomlkit.parse("[sources.x]\nwiki = \"w\"\n")
    set_table(doc, ["sources", "x"], {"wiki": "w", "purpose": text})
    written = tomlkit.dumps(doc)
    assert 'purpose = """\n' in written and max(map(len, written.splitlines())) <= 160
    assert tomllib.loads(written)["sources"]["x"]["purpose"] == text
    assert tomlkit.parse(written)["sources"]["x"]["purpose"] == text  # tomlkit reads it back too


def test_a_short_purpose_stays_one_line():
    doc = tomlkit.parse("[sources.x]\n")
    set_table(doc, ["sources", "x"], {"purpose": "Facts."})
    assert 'purpose = "Facts."' in tomlkit.dumps(doc)


SECTIONS = '[server]\nport = 8700\n\n# my wikis\n[wikis.a]\nurl = "u"\n\n# my servers\n[hindsight.h]\nurl = "h"\n'


def test_a_new_key_stands_above_the_comment_of_the_next_table():
    doc = tomlkit.parse(SECTIONS)
    set_table(doc, ("server",), {"port": 8700, "host": "0.0.0.0"})
    assert tomlkit.dumps(doc) == SECTIONS.replace("port = 8700\n", 'port = 8700\nhost = "0.0.0.0"\n')


def test_a_new_table_stands_above_the_comment_of_the_next_section():
    doc = tomlkit.parse(SECTIONS)
    set_table(doc, ("wikis", "b"), {"url": "v"})
    assert tomlkit.dumps(doc) == SECTIONS.replace('url = "u"\n', 'url = "u"\n\n[wikis.b]\nurl = "v"\n')


def test_a_new_table_behind_one_with_subtables():
    doc = tomlkit.parse('[sources.a]\nbank = "b"\n[sources.a.explore]\ntimeout = "5s"\n\n# end\n[semantic]\nx = 1\n')
    set_table(doc, ("sources", "b"), {"bank": "c", "recall": {"timeout": "1s"}})
    text = tomlkit.dumps(doc)
    assert '[sources.a.explore]\ntimeout = "5s"\n\n[sources.b]\nbank = "c"\n' in text and "# end\n[semantic]\n" in text
    assert tomlkit.parse(text).unwrap()["sources"]["b"] == {"bank": "c", "recall": {"timeout": "1s"}}


@pytest.mark.skipif(os.name == "nt", reason="symlinks need a right there")
def test_a_linked_file_stays_linked(tmp_path):
    (tmp_path / "dotfiles").mkdir()
    real = tmp_path / "dotfiles" / "t.toml"
    real.write_bytes(b"[server]\r\nport = 8700\r\n")
    link = tmp_path / "t.toml"
    link.symlink_to(real)
    ConfigEditor(link, probe).update(lambda d: set_table(d, ("server",), {"port": 8701}))
    assert link.is_symlink() and real.read_bytes() == b"[server]\r\nport = 8701\r\n"
