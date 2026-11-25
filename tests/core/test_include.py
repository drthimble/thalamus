import re
from pathlib import Path

import pytest

from knowledge_proxy.core.include import Bank, IncludeError, read_included

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "spine.toml.example"


def write(tmp_path, text, name="spine.toml"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def uncommented_fixture(tmp_path):
    # Spine's own rule (tests/test_config.py, test_example_config_loads_with_every_commented_key_enabled): only
    # `# key = value` lines and `# [table]` headers; indented `#   key = …` alternatives stay commented.
    value = r'("[^"]*"|\[[^\]]*\]|\{.*\}|[\d._]+|true|false)'
    text = re.sub(rf"(?m)^# (?=\w+\s*=\s*{value}\s*(#.*)?$|\[)", "", FIXTURE.read_text(encoding="utf-8"))
    return write(tmp_path, text)


def test_reads_only_contract_blocks(tmp_path):
    p = write(tmp_path, '[[sources]]\npath="/c"\n[app]\nx=1\n[hindsight.server]\nurl="http://h:1"\nnew_key=1\n'
                        '[sinks.main]\nprovider="hindsight"\nhindsight="server"\nbank="knowledge"\n'
                        '[sinks.again]\nprovider="hindsight"\nhindsight="server"\nbank="knowledge"\n'
                        '[sinks.radar]\nprovider="radar"\nbank="radar"\n')
    inc = read_included(p)
    assert list(inc.connections["hindsight"]) == ["server"] and inc.warnings == ()
    assert inc.banks == (Bank("main", "server", "knowledge"),)


def test_invalid_block_drops_alone(tmp_path):
    p = write(tmp_path, '[wikis.bad]\nweb_url="https://g.x/a/b"\nforge="forgejo"\n'
                        '[wikis.good]\nweb_url="https://g.x/a/c"\nrepo_url="https://g.x/a/c.git"\nforge="forgejo"\n')
    inc = read_included(p)
    assert list(inc.connections["wikis"]) == ["good"]
    assert any("bad" in w and "repo_url" in w for w in inc.warnings)


def test_ssh_repo_url_is_a_warning(tmp_path):
    p = write(tmp_path, '[wikis.w]\nweb_url="https://g.x/a/b"\nrepo_url="git@g.x:a/b.git"\nforge="forgejo"\n')
    inc = read_included(p)
    assert inc.connections["wikis"] == {} and "http" in inc.warnings[0]


def test_half_written_file_raises(tmp_path):
    with pytest.raises(IncludeError):
        read_included(write(tmp_path, '[wikis.w]\nweb_url="https://g'))


def test_contract_fixture_with_every_key_enabled(tmp_path):
    # Wie Spines test_example_config_loads_with_every_commented_key_enabled: jede kommentierte `# key = value`-
    # Zeile und `# [table]` wird einkommentiert.
    inc = read_included(uncommented_fixture(tmp_path))
    assert list(inc.connections["wikis"]) == ["wiki", "team_wiki"]
    assert list(inc.connections["hindsight"]) == ["server"]
    assert [b.sink for b in inc.banks] == ["main", "med", "team"]
    assert inc.connections["wikis"]["team_wiki"]["token_file"] == str(tmp_path / ".team-wiki-token")
    assert inc.warnings == ()


def test_contract_fixture_as_shipped():
    inc = read_included(FIXTURE)
    server = {"url": "http://hindsight.example:8989", "token_file": str(FIXTURE.parent / "secrets/hindsight.key")}
    assert inc.connections == {"wikis": {}, "hindsight": {"server": server}}
    assert inc.banks == (Bank("main", "server", "knowledge"),) and inc.warnings == ()


def test_unknown_keys_inside_a_block_drop_silently(tmp_path):
    inc = read_included(write(tmp_path, '[hindsight.server]\nurl="http://h:1"\nnew_key=1\n'))
    assert inc.connections["hindsight"]["server"] == {"url": "http://h:1"} and inc.warnings == ()


def test_invalid_name_is_a_warning_for_that_block(tmp_path):
    p = write(tmp_path, '[hindsight.Bad-Name]\nurl="http://h:1"\n[hindsight.ok]\nurl="http://h:2"\n'
                        '[sinks.Main]\nhindsight="ok"\nbank="b"\n[sinks.fine]\nhindsight="ok"\nbank="c"\n')
    inc = read_included(p)
    assert list(inc.connections["hindsight"]) == ["ok"]
    assert inc.banks == (Bank("fine", "ok", "c"),)
    assert len(inc.warnings) == 2
    assert any("[hindsight]" in w and "Bad-Name" in w for w in inc.warnings)
    assert any("[sinks]" in w and "Main" in w for w in inc.warnings)


def test_half_bank_pair_is_a_warning(tmp_path):
    p = write(tmp_path, '[sinks.a]\nhindsight="s"\n[sinks.b]\nhindsight="s"\nbank=3\n'
                        '[sinks.c]\nhindsight="s"\nbank="k"\n')
    inc = read_included(p)
    assert inc.banks == (Bank("c", "s", "k"),)
    assert len(inc.warnings) == 2 and "[sinks.a]" in inc.warnings[0] and "[sinks.b]" in inc.warnings[1]


def test_warnings_never_repeat_values(tmp_path):
    p = write(tmp_path, '[hindsight.h]\nurl="https://user:s3cret@h.x"\n'
                        '[wikis.w]\nweb_url="https://g.x/a/b"\nrepo_url="https://tok3n@g.x/a/b.git"\nforge="forgejo"\n'
                        '[wikis.v]\nweb_url="https://g.x/a/b"\nrepo_url="https://g.x/a/b.git"\nforge="fake"\n'
                        'token_env="pa55word"\n')
    inc = read_included(p)
    assert inc.connections == {"wikis": {}, "hindsight": {}} and len(inc.warnings) == 3
    for secret in ("s3cret", "tok3n", "pa55word", "fake"):
        assert not any(secret in w for w in inc.warnings)


def test_include_and_non_table_blocks(tmp_path):
    p = write(tmp_path, 'include=["other.toml"]\nwikis=1\n[hindsight]\nh="x"\n')
    inc = read_included(p)
    assert inc.connections == {"wikis": {}, "hindsight": {}} and inc.banks == ()
    assert len(inc.warnings) == 2 and not any("include" in w.replace(str(p), "") for w in inc.warnings)


def test_token_file_absolute_and_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    p = write(tmp_path, '[hindsight.a]\nurl="http://h:1"\ntoken_file="k"\n'
                        '[hindsight.b]\nurl="http://h:1"\ntoken_file="~/k"\n'
                        '[hindsight.c]\nurl="http://h:1"\ntoken_file="/abs/k"\n')
    tokens = {name: c["token_file"] for name, c in read_included(p).connections["hindsight"].items()}
    assert tokens == {"a": str(tmp_path / "k"), "b": str(tmp_path / "home" / "k"), "c": "/abs/k"}


def test_unexpandable_token_file_drops_the_block(tmp_path):
    p = write(tmp_path, '[hindsight.h]\nurl="http://h:1"\ntoken_file="~nosuchuser_kp/k"\n'
                        '[hindsight.ok]\nurl="http://h:1"\n')
    inc = read_included(p)
    assert list(inc.connections["hindsight"]) == ["ok"]
    assert len(inc.warnings) == 1 and "[hindsight.h]" in inc.warnings[0] and "token_file" in inc.warnings[0]
    assert "nosuchuser_kp" not in inc.warnings[0]


def test_relative_include_path_gives_absolute_token_file(tmp_path, monkeypatch):
    (tmp_path / "sub").mkdir()
    write(tmp_path / "sub", '[hindsight.h]\nurl="http://h:1"\ntoken_file="k"\n')
    monkeypatch.chdir(tmp_path)
    token_file = read_included(Path("sub/spine.toml")).connections["hindsight"]["h"]["token_file"]
    assert token_file == str(tmp_path / "sub" / "k")


@pytest.mark.parametrize("content", [None, b"\xff\xfe\x00", b"a = "])
def test_unreadable_files_raise_with_path(tmp_path, content):
    p = tmp_path / "spine.toml"
    if content is not None:
        p.write_bytes(content)
    with pytest.raises(IncludeError, match=re.escape(str(p))):
        read_included(p)
