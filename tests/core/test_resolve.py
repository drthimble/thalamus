from pathlib import Path

import pytest

from thalamus.core.config import ConfigError, load_config
from thalamus.core.include import Bank, Included
from thalamus.core.resolve import HINDSIGHT_PURPOSE, WIKI_PURPOSE, read_includes, resolve
from thalamus.core.routing import NEWER_WINS, PAGE_AUTHORS, STALE_AFTER

WIKI = 'web_url="https://g.x/a/{n}"\nforge="forgejo"\n'


def load(tmp_path, text):
    path = tmp_path / "kp.toml"
    path.write_text(text, encoding="utf-8")
    return load_config(path, env={})


def wiki(name, **extra):
    return {"web_url": f"https://g.x/a/{name}", "forge": "forgejo", **extra}


def included(path, wikis=None, hindsight=None, banks=(), warnings=()):
    return Included(Path(path), {"wikis": wikis or {}, "hindsight": hindsight or {}}, tuple(banks), tuple(warnings))


def spine(tmp_path, name="spine.toml", **kwargs):
    return included(tmp_path / name, **kwargs)


def by_name(resolved):
    return {spec.name: spec for spec in resolved.specs}


def test_purpose_templates_verbatim():
    assert WIKI_PURPOSE == (
        "Wiki {name}, kept with Spine: summaries of the user's AI chats, plus pages people and agents write there. "
        "{description} " + PAGE_AUTHORS + " " + STALE_AFTER + " " + NEWER_WINS
    )
    assert "a person's are reviewed and win on conflict" in PAGE_AUTHORS
    assert "person > chat > agent" in PAGE_AUTHORS and "`spine:<name>` chat files" in PAGE_AUTHORS
    assert "dated by their newest source" in PAGE_AUTHORS and "(drafts: never fill gaps)" in PAGE_AUTHORS
    assert "`stale_after`" in STALE_AFTER and "a year" not in WIKI_PURPOSE
    # It heads every tool description of every such wiki. 360, not 320 (ruling P20's escape): the rank must fit beside
    # chat files, the meaning of `updated` and "drafts:" that a 320 cut lost; the section names live in WIKI_PAGES.
    assert len(PAGE_AUTHORS + " " + STALE_AFTER) <= 360
    assert HINDSIGHT_PURPOSE == (
        "Hindsight memory bank {bank}, filled by Spine from the user's AI chats: past decisions, "
        "discussions, experience. Experience, not current truth: cross-check hard facts on a person's pages in a "
        "curated wiki. "
        "Start with {name}_explore; use {name}_recall for specifics and {name}_reflect for analysis. " + NEWER_WINS
    )


def test_derived_wiki(tmp_path):
    cfg = load(tmp_path, "")
    inc = spine(tmp_path, wikis={"team": wiki("team", description="Team notes.", token_file="/s/team")})
    resolved = resolve(cfg, [inc])
    spec, = resolved.specs
    assert (spec.name, spec.kind, spec.origin) == ("team", "wiki", tmp_path / "spine.toml")
    assert spec.section == {
        "trust": "curated",  # an upper bound: Spine's pages downgrade themselves by author
        "purpose": WIKI_PURPOSE.format(name="team", description="Team notes."),
        "repo_url": "https://g.x/a/team.git",
        "branch": "main",
        "page_url": "https://g.x/a/team/src/branch/main/",
        "forge": {"type": "forgejo", "api_url": "https://g.x/api/v1/repos/a/team"},
        "token_file": "/s/team",
    }
    assert resolved.specs[0].origin == inc.path and resolved.warnings == ()


def test_purpose_without_description(tmp_path):
    spec, = resolve(load(tmp_path, ""), [spine(tmp_path, wikis={"team": wiki("team")})]).specs
    assert "write there. Pages differ by `author`" in spec.section["purpose"]
    assert "{" not in spec.section["purpose"] and "Wiki team," in spec.section["purpose"]


def test_derived_bank_named_after_the_bank(tmp_path):
    cfg = load(tmp_path, "")
    inc = Included(tmp_path / "spine.toml", {"wikis": {}, "hindsight": {"server": {"url": "http://h:8888"}}},
                   (Bank("main", "server", "knowledge"),), ())
    spec, = resolve(cfg, [inc]).specs
    assert (spec.name, spec.kind, spec.origin) == ("knowledge", "hindsight", tmp_path / "spine.toml")
    assert spec.section["url"] == "http://h:8888/mcp/knowledge/" and spec.section["trust"] == "conversational"
    assert spec.section["purpose"].startswith("Hindsight memory bank knowledge, filled by Spine")
    assert "knowledge_explore" in spec.section["purpose"]
    assert "bank" not in spec.section and "hindsight" not in spec.section


def test_same_bank_in_two_files_is_one_source(tmp_path):
    server = {"server": {"url": "http://h:1"}}
    first = spine(tmp_path, hindsight=server, banks=[Bank("main", "server", "knowledge")])
    second = spine(tmp_path, "b.toml", hindsight=server, banks=[Bank("other", "server", "knowledge")])
    assert [s.name for s in resolve(load(tmp_path, ""), [first, second]).specs] == ["knowledge"]


def test_a_bank_whose_name_breaks_the_rule_is_named_after_its_sink(tmp_path):
    inc = spine(tmp_path, hindsight={"server": {"url": "http://h:1"}}, banks=[Bank("main", "server", "My-Bank")])
    spec, = resolve(load(tmp_path, ""), [inc]).specs
    assert (spec.name, spec.section["url"]) == ("main", "http://h:1/mcp/My-Bank/")


def test_bank_on_missing_connection_warns(tmp_path):
    resolved = resolve(load(tmp_path, ""), [spine(tmp_path, banks=[Bank("main", "gone", "knowledge")])])
    assert resolved.specs == () and any("main" in w and "gone" in w for w in resolved.warnings)


def test_derived_name_collision(tmp_path):
    inc = spine(tmp_path, wikis={"team": wiki("team")}, hindsight={"server": {"url": "http://h:1"}},
                banks=[Bank("team", "server", "team")])
    resolved = resolve(load(tmp_path, ""), [inc])
    spec, = resolved.specs
    assert spec.kind == "wiki"
    assert any("team" in w and "sinks" in w for w in resolved.warnings)


def test_own_connection_wins(tmp_path):
    cfg = load(tmp_path, "[wikis.team]\n" + WIKI.format(n="own"))
    resolved = resolve(cfg, [spine(tmp_path, wikis={"team": wiki("team")})])
    assert any("[wikis.team]" in w and "own file" in w for w in resolved.warnings)


def test_shadowed_wiki_uses_own_connection(tmp_path):
    cfg = load(tmp_path, '[wikis.team]\n' + WIKI.format(n="own") + 'description="Own."\n')
    spec, = resolve(cfg, [spine(tmp_path, wikis={"team": wiki("team")})]).specs
    assert (spec.name, spec.origin) == ("team", tmp_path / "spine.toml")
    assert spec.section["repo_url"] == "https://g.x/a/own.git"
    assert "Own." in spec.section["purpose"]


def test_first_included_connection_wins(tmp_path):
    first = spine(tmp_path, wikis={"team": wiki("first")})
    second = spine(tmp_path, "b.toml", wikis={"team": wiki("second")})
    resolved = resolve(load(tmp_path, ""), [first, second])
    spec, = resolved.specs
    assert spec.section["repo_url"] == "https://g.x/a/first.git" and spec.origin == tmp_path / "spine.toml"
    assert any(str(tmp_path / "b.toml") in w and "[wikis.team]" in w for w in resolved.warnings)


def test_own_source_wins(tmp_path):
    cfg = load(tmp_path, "[lightrag.books]\nurl=\"http://l:1\"\n"
                         "[sources.team]\nlightrag=\"books\"\npurpose=\"Mine.\"\n")
    resolved = resolve(cfg, [spine(tmp_path, wikis={"team": wiki("team")})])
    spec, = resolved.specs
    assert (spec.kind, spec.origin) == ("lightrag", None)
    assert any("team" in w and "own file" in w for w in resolved.warnings)


def test_override(tmp_path):
    cfg = load(tmp_path, '[sources.team]\ntrust="selected"\npurpose="Team."\ntoken_env="TEAM_TOKEN"\n')
    inc = spine(tmp_path, wikis={"team": wiki("team", token_file="/s/team")})
    spec, = resolve(cfg, [inc]).specs
    assert (spec.section["trust"], spec.section["purpose"]) == ("selected", "Team.")
    assert spec.section["token_env"] == "TEAM_TOKEN" and "token_file" not in spec.section
    assert spec.origin == tmp_path / "spine.toml"


def test_override_without_source_warns(tmp_path):
    resolved = resolve(load(tmp_path, '[sources.gone]\ntrust="selected"\n'), [])
    assert resolved.specs == () and any("gone" in w and "override without a source" in w for w in resolved.warnings)


def test_disabled(tmp_path):
    cfg = load(tmp_path, "[lightrag.books]\nurl=\"http://l:1\"\n"
                         "[sources.stories]\nlightrag=\"books\"\npurpose=\"P.\"\nenabled=false\n"
                         "[sources.team]\nenabled=false\n")
    resolved = resolve(cfg, [spine(tmp_path, wikis={"team": wiki("team")})])
    assert resolved.specs == ()


def test_enabled_is_never_in_the_section(tmp_path):
    cfg = load(tmp_path, "[lightrag.books]\nurl=\"http://l:1\"\n"
                         "[sources.stories]\nlightrag=\"books\"\npurpose=\"P.\"\nenabled=true\n"
                         "[sources.team]\nenabled=true\n")
    specs = resolve(cfg, [spine(tmp_path, wikis={"team": wiki("team")})]).specs
    assert all("enabled" not in spec.section for spec in specs) and len(specs) == 2


def test_dangling_connection_is_a_warning(tmp_path):
    cfg = load(tmp_path, '[sources.extra]\nhindsight="gone"\nbank="b"\npurpose="P."\n')
    resolved = resolve(cfg, [])
    assert resolved.specs == () and any("extra" in w and "gone" in w for w in resolved.warnings)


def test_own_source_on_included_connection(tmp_path):
    cfg = load(tmp_path, '[sources.extra]\nhindsight="server"\nbank="second"\npurpose="P."\ntimeout="30s"\n')
    inc = spine(tmp_path, hindsight={"server": {"url": "http://h:1/", "token_file": "/s/h"}})
    spec, = resolve(cfg, [inc]).specs
    assert (spec.name, spec.kind, spec.origin) == ("extra", "hindsight", None)
    assert spec.section == {"purpose": "P.", "timeout": "30s", "url": "http://h:1/mcp/second/", "token_file": "/s/h"}


def test_own_wiki_and_lightrag_sections(tmp_path):
    cfg = load(tmp_path, "[wikis.facts]\n" + WIKI.format(n="facts") + 'branch="dev"\ntoken_env="FACTS"\n'
                         "[lightrag.books]\nurl=\"http://l:1\"\ntoken_env=\"LR\"\n"
                         '[sources.facts_wiki]\nwiki="facts"\ntrust="curated"\npurpose="F."\n'
                         '[sources.stories]\nlightrag="books"\nworkspace="stories"\npurpose="S."\n')
    specs = by_name(resolve(cfg, []))
    assert specs["facts_wiki"].section == {
        "trust": "curated", "purpose": "F.", "repo_url": "https://g.x/a/facts.git",
        "branch": "dev", "page_url": "https://g.x/a/facts/src/branch/dev/",
        "forge": {"type": "forgejo", "api_url": "https://g.x/api/v1/repos/a/facts"}, "token_env": "FACTS",
    }
    assert specs["stories"].section == {"workspace": "stories", "purpose": "S.", "url": "http://l:1",
                                        "token_env": "LR"}


def test_source_key_the_connection_provides_is_an_error(tmp_path):
    cfg = load(tmp_path, '[lightrag.books]\nurl="http://l:1"\n'
                         '[sources.stories]\nlightrag="books"\nurl="http://other:1"\npurpose="S."\n')
    with pytest.raises(ConfigError, match=r"source 'stories': the connection \[lightrag\.books\] sets url"):
        resolve(cfg, [])


def test_source_token_pair_replaces_the_connections(tmp_path):
    cfg = load(tmp_path, '[hindsight.mini]\nurl="http://h:1"\ntoken_env="H"\n'
                         '[sources.mem]\nhindsight="mini"\nbank="b"\npurpose="P."\ntoken_file="secrets/mem"\n')
    spec, = resolve(cfg, []).specs
    assert spec.section["token_file"] == str(tmp_path / "secrets" / "mem") and "token_env" not in spec.section


def test_own_relative_token_files_are_absolute(tmp_path):
    cfg = load(tmp_path, '[hindsight.mini]\nurl="http://h:1"\ntoken_file="secrets/h"\n'
                         '[sources.mem]\nhindsight="mini"\nbank="b"\npurpose="P."\n'
                         '[sources.team]\ntoken_file="secrets/team"\n')
    specs = by_name(resolve(cfg, [spine(tmp_path, wikis={"team": wiki("team")})]))
    assert specs["mem"].section["token_file"] == str(tmp_path / "secrets" / "h")
    assert specs["team"].section["token_file"] == str(tmp_path / "secrets" / "team")


@pytest.mark.parametrize(
    "text,needle",
    [
        ('[hindsight.mini]\nurl="http://h:1"\ntoken_file="~nosuchuser_kp/k"\n', r"\[hindsight\.mini\] token_file: cannot expand ~"),
        ('[sources.team]\ntoken_file="~nosuchuser_kp/k"\n', r"source 'team' token_file: cannot expand ~"),
    ],
)
def test_unexpandable_own_token_file_is_an_error(tmp_path, text, needle):
    with pytest.raises(ConfigError, match=needle) as info:
        resolve(load(tmp_path, text), [])
    assert "nosuchuser" not in str(info.value)


def test_invalid_own_connection_is_an_error(tmp_path):
    cfg = load(tmp_path, '[wikis.facts]\nweb_url="https://g.x/a/facts"\n')
    with pytest.raises(ConfigError, match=r"(?s)\[wikis\.facts\].*forge"):
        resolve(cfg, [])


def test_own_connection_with_repo_url_is_an_error(tmp_path):
    cfg = load(
        tmp_path, '[wikis.facts]\nweb_url="https://g.x/a/facts"\nrepo_url="https://g.x/a/facts.git"\nforge="forgejo"\n'
    )
    with pytest.raises(ConfigError, match="repo_url"):
        resolve(cfg, [])


def test_included_warnings_are_passed_on(tmp_path):
    resolved = resolve(load(tmp_path, ""), [spine(tmp_path, warnings=["spine.toml: [wikis.x] skipped: …"])])
    assert resolved.warnings == ("spine.toml: [wikis.x] skipped: …",)


def test_spec_order(tmp_path):
    cfg = load(tmp_path, '[lightrag.books]\nurl="http://l:1"\n'
                         '[sources.zeta]\nlightrag="books"\npurpose="Z."\n'
                         '[sources.alpha]\nlightrag="books"\npurpose="A."\n')
    server = {"server": {"url": "http://h:1"}}
    first = spine(tmp_path, wikis={"w2": wiki("w2"), "w1": wiki("w1")}, hindsight=server,
                  banks=[Bank("b1", "server", "b1")])
    second = spine(tmp_path, "b.toml", wikis={"w3": wiki("w3")})
    names = [spec.name for spec in resolve(cfg, [first, second]).specs]
    assert names == ["zeta", "alpha", "w2", "w1", "b1", "w3"]  # per file: its wikis, then its banks


def test_first_included_file_wins_across_kinds(tmp_path):
    first = spine(tmp_path, hindsight={"server": {"url": "http://h:1"}}, banks=[Bank("sink", "server", "team")])
    second = spine(tmp_path, "b.toml", wikis={"team": wiki("team")})
    resolved = resolve(load(tmp_path, ""), [first, second])
    spec, = resolved.specs
    assert (spec.name, spec.kind, spec.origin) == ("team", "hindsight", tmp_path / "spine.toml")
    assert any(str(tmp_path / "b.toml") in w and "[wikis.team]" in w and "passed over" in w for w in resolved.warnings)


def test_override_on_derived_bank(tmp_path):
    cfg = load(tmp_path, '[sources.knowledge]\ntrust="selected"\npurpose="Main bank."\n')
    inc = spine(tmp_path, hindsight={"server": {"url": "http://h:1"}}, banks=[Bank("main", "server", "knowledge")])
    spec, = resolve(cfg, [inc]).specs
    assert (spec.kind, spec.section["trust"], spec.section["purpose"]) == ("hindsight", "selected", "Main bank.")
    assert spec.section["url"] == "http://h:1/mcp/knowledge/"


@pytest.mark.parametrize(
    "text,needle",
    [
        ('trust="bogus"\n', "source 'team' trust must be one of curated, "),
        ("trust=3\n", "source 'team' trust must be one of curated, "),
        ('purpose=""\n', "source 'team' purpose must be a non-empty string"),
        ("purpose=5\n", "source 'team' purpose must be a non-empty string"),
        ('token_env="not a name"\n', "'token_env' is not a valid environment variable name"),
        ('token_env="T"\ntoken_file="/s/t"\n', "set at most one of 'token_env' or 'token_file'"),
    ],
)
def test_invalid_override_is_an_own_error(tmp_path, text, needle):
    cfg = load(tmp_path, "[sources.team]\n" + text)
    with pytest.raises(ConfigError, match=r"source 'team'") as info:
        resolve(cfg, [spine(tmp_path, wikis={"team": wiki("team")})])
    assert needle in str(info.value) and "bogus" not in str(info.value) and "not a name" not in str(info.value)


def test_invalid_override_without_included_source_is_an_error_too(tmp_path):
    with pytest.raises(ConfigError, match="source 'gone' trust must be one of"):
        resolve(load(tmp_path, '[sources.gone]\ntrust="bogus"\n'), [])


def test_fingerprint(tmp_path):
    cfg = load(tmp_path, "")
    one, = resolve(cfg, [spine(tmp_path, wikis={"team": wiki("team")})]).specs
    again, = resolve(cfg, [spine(tmp_path, wikis={"team": wiki("team")})]).specs
    other, = resolve(cfg, [spine(tmp_path, wikis={"team": wiki("team", branch="dev")})]).specs
    assert one.fingerprint == again.fingerprint != other.fingerprint
    assert len(one.fingerprint) == 64


def test_read_includes(tmp_path):
    good, broken = tmp_path / "spine.toml", tmp_path / "broken.toml"
    good.write_text('[hindsight.server]\nurl="http://h:1"\n', encoding="utf-8")
    broken.write_text('[wikis.w]\nweb_url="https://g', encoding="utf-8")
    cfg = load(tmp_path, 'include=["spine.toml", "broken.toml", "missing.toml"]\n')
    kept = included(broken, wikis={"w": wiki("w")})
    found, warnings = read_includes(cfg, {broken: kept})
    assert [inc.path for inc in found] == [good, broken] and found[1] is kept
    assert list(found[0].connections["hindsight"]) == ["server"]
    assert len(warnings) == 2 and "broken.toml" in warnings[0] and "missing.toml" in warnings[1]
