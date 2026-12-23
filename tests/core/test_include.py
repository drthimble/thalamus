import re
import sys
from pathlib import Path

import pytest

from thalamus.core.include import Bank, IncludeError, read_included

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "spine-contract.toml"


def write(tmp_path, text, name="spine.toml"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_reads_only_contract_blocks(tmp_path):
    p = write(tmp_path, '[[sources]]\npath="/c"\n[app]\nx=1\n[hindsight.server]\nurl="http://h:1"\nnew_key=1\n'
                        '[sinks.main]\nprovider="hindsight"\nhindsight="server"\nbank="knowledge"\n'
                        '[sinks.again]\nprovider="hindsight"\nhindsight="server"\nbank="knowledge"\n'
                        '[sinks.radar]\nprovider="radar"\nbank="radar"\n')
    inc = read_included(p)
    assert list(inc.connections["hindsight"]) == ["server"] and inc.warnings == ()
    assert inc.banks == (Bank("main", "server", "knowledge"),)


def test_invalid_block_drops_alone(tmp_path):
    p = write(tmp_path, '[wikis.bad]\nweb_url="https://g.x/a/b"\n'
                        '[wikis.good]\nweb_url="https://g.x/a/c"\nforge="forgejo"\n')
    inc = read_included(p)
    assert list(inc.connections["wikis"]) == ["good"]
    assert any("bad" in w and "forge" in w for w in inc.warnings)


def test_included_wiki_with_repo_url_still_a_source(tmp_path):
    p = write(tmp_path, '[wikis.team]\nweb_url="https://g.x/a/team"\nrepo_url="git@g.x:a/team.git"\nforge="forgejo"\n')
    inc = read_included(p)
    assert "team" in inc.connections["wikis"] and not inc.warnings


def test_half_written_file_raises(tmp_path):
    with pytest.raises(IncludeError):
        read_included(write(tmp_path, '[wikis.w]\nweb_url="https://g'))


def test_contract_fixture():
    """Thalamus' side of the contract with spine.toml: its connections and Hindsight banks; Spine's other blocks
    (wiki and radar sinks, [[sources]], [enrich], …) and keys pass without a warning."""
    inc = read_included(FIXTURE)
    base = FIXTURE.parent
    assert inc.connections == {
        "wikis": {
            "wiki": {"web_url": "https://git.example/you/wiki", "forge": "forgejo", "branch": "main",
                     "token_env": "SPINE_WIKI_TOKEN", "description": "My notes, written from my chats"},
            "team_wiki": {"web_url": "https://git.example/team/wiki", "forge": "gitlab",
                          "token_file": str(base / ".team-wiki-token")},
            "gh_wiki": {"web_url": "https://github.com/you/wiki", "forge": "github"},
        },
        "hindsight": {"server": {"url": "http://hindsight.example:8989",
                                 "token_file": str(base / "secrets/hindsight.key")}},
    }
    assert inc.banks == (Bank("main", "server", "knowledge"), Bank("team", "server", "team"))
    assert inc.warnings == ()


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
                        '[wikis.w]\nweb_url="https://tok3n@g.x/a/b"\nforge="forgejo"\n'
                        '[wikis.v]\nweb_url="https://g.x/a/b"\nforge="fake"\n'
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
    for name in ("HOME", "USERPROFILE"):  # the second is Windows' name for it
        monkeypatch.setenv(name, str(tmp_path / "home"))
    absolute = tmp_path / "abs" / "k"
    p = write(tmp_path, '[hindsight.a]\nurl="http://h:1"\ntoken_file="k"\n'
                        '[hindsight.b]\nurl="http://h:1"\ntoken_file="~/k"\n'
                        f'[hindsight.c]\nurl="http://h:1"\ntoken_file="{absolute.as_posix()}"\n')
    tokens = {name: c["token_file"] for name, c in read_included(p).connections["hindsight"].items()}
    assert tokens == {"a": str(tmp_path / "k"), "b": str(tmp_path / "home" / "k"), "c": str(absolute)}


@pytest.mark.skipif(sys.platform == "win32", reason="Windows makes up a home folder for any ~name")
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
