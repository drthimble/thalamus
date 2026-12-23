import sys
from pathlib import Path

import pytest

from thalamus.core.config import (
    OVERRIDE_KEYS,
    ConfigError,
    ServerConfig,
    load_config,
    optional_secret,
    parse_duration,
    parse_section,
    resolve_secret,
    section_secret,
    source_kind,
    valid_name,
)
from thalamus.core.envelope import Trust
from thalamus.core.semantic import semantic_client

HASH = "a" * 64


def write(tmp_path, text):
    path = tmp_path / "kp.toml"
    path.write_text(text)
    return path


def load(tmp_path, text):
    return load_config(write(tmp_path, text), env={})


@pytest.mark.parametrize(
    "value,seconds",
    [("250ms", 0.25), ("30s", 30.0), ("5m", 300.0), ("1h", 3600.0), ("0.5s", 0.5), (12, 12.0)],
)
def test_parse_duration(value, seconds):
    assert parse_duration(value) == seconds


@pytest.mark.parametrize("value", ["5 minutes", "-5s", -5, float("nan"), float("inf"), True, "5"])
def test_parse_duration_rejects_invalid(value):
    with pytest.raises(ValueError):
        parse_duration(value)


def test_load_minimal_config(tmp_path):
    path = write(
        tmp_path,
        f"""
[hindsight.mini]
url = "http://hindsight:8888"

[sources.hindsight]
hindsight = "mini"
bank = "chats"
purpose = "Long-term memory."

[clients.hermes]
token_sha256 = "{HASH}"
read = ["hindsight"]
""",
    )
    cfg = load_config(path, env={"THALAMUS_DATA_DIR": str(tmp_path / "d")})
    assert cfg.path == path.resolve()
    assert cfg.server.port == 8000
    assert cfg.connections == {"wikis": {}, "hindsight": {"mini": {"url": "http://hindsight:8888"}}, "lightrag": {}}
    assert cfg.sources["hindsight"] == {"hindsight": "mini", "bank": "chats", "purpose": "Long-term memory."}
    assert source_kind(cfg.sources["hindsight"]) == "hindsight"
    assert cfg.clients["hermes"].read == ["hindsight"]
    assert cfg.include == ()
    assert cfg.data_dir == tmp_path / "d"


def test_top_level_v2(tmp_path):
    cfg = load(
        tmp_path,
        'include = ["../spine/spine.toml"]\n[wikis.facts]\nweb_url="https://g.x/a/b"\n'
        'forge="forgejo"\n[sources.facts_wiki]\nwiki="facts"\npurpose="p"\n',
    )
    assert cfg.include == ((tmp_path / "../spine/spine.toml").resolve(),)
    assert cfg.connections["wikis"]["facts"]["forge"] == "forgejo"
    assert source_kind(cfg.sources["facts_wiki"]) == "wikis"


def test_include_paths_absolute_and_home(tmp_path, monkeypatch):
    for name in ("HOME", "USERPROFILE"):  # the second is Windows' name for it
        monkeypatch.setenv(name, str(tmp_path / "home"))
    absolute = (tmp_path / "abs.toml").as_posix()  # no backslashes: TOML reads them as escapes
    cfg = load(tmp_path, f'include = ["~/spine.toml", "{absolute}", "sub/s.toml"]\n')
    assert cfg.include == (
        (tmp_path / "home" / "spine.toml").resolve(),
        (tmp_path / "abs.toml").resolve(),
        (tmp_path / "sub" / "s.toml").resolve(),
    )


@pytest.mark.skipif(sys.platform == "win32", reason="Windows makes up a home folder for any ~name")
def test_unexpandable_include_is_an_error(tmp_path):
    with pytest.raises(ConfigError, match="include: cannot expand ~") as exc:
        load(tmp_path, 'include = ["~nosuchuser_kp/spine.toml"]\n')
    assert "nosuchuser" not in str(exc.value)


def test_relative_config_path_is_made_absolute(tmp_path, monkeypatch):
    write(tmp_path, 'include = ["spine.toml"]\n')
    monkeypatch.chdir(tmp_path)
    cfg = load_config("kp.toml", env={})
    assert cfg.path == (tmp_path / "kp.toml").resolve()
    assert cfg.include == ((tmp_path / "spine.toml").resolve(),)


def test_override_may_set_only_labels_and_token(tmp_path):
    load(tmp_path, '[sources.team]\ntrust="selected"\nenabled=false\n')  # ok
    with pytest.raises(ConfigError, match="pull_ttl"):
        load(tmp_path, '[sources.team]\npull_ttl="1m"\n')


def test_override_keys():
    assert OVERRIDE_KEYS == {"trust", "purpose", "enabled", "token_env", "token_file"}
    assert source_kind({"trust": "selected"}) is None


def test_source_names_two_connections(tmp_path):
    with pytest.raises(ConfigError, match="exactly one"):
        load(tmp_path, '[sources.x]\nwiki="a"\nhindsight="b"\npurpose="p"\n')


@pytest.mark.parametrize(
    "text,needle",
    [
        ('[sources.x]\nhindsight="h"\npurpose="p"\n', "source 'x' bank is missing"),
    ],
)
def test_source_required_keys(tmp_path, text, needle):
    with pytest.raises(ConfigError) as exc:
        load(tmp_path, text)
    assert needle in str(exc.value)


def test_source_purpose_optional(tmp_path):
    assert load(tmp_path, '[sources.x]\nwiki="w"\n').sources["x"] == {"wiki": "w"}  # its model's default applies


def test_source_kinds(tmp_path):
    cfg = load(
        tmp_path, '[sources.s]\nlightrag="books"\npurpose="p"\n[sources.h]\nhindsight="m"\nbank="b"\npurpose="p"\n'
    )
    assert (source_kind(cfg.sources["s"]), source_kind(cfg.sources["h"])) == ("lightrag", "hindsight")


def test_client_rights(tmp_path):
    cfg = load(
        tmp_path,
        '[clients.hermes]\ntoken_sha256="' + "a" * 64 + '"\nread=["facts_wiki"]\n'
        'max_trust="conversational"\nwait="40s"\n',
    )
    c = cfg.clients["hermes"]
    assert (c.read, c.write, c.max_trust, c.wait) == (["facts_wiki"], [], Trust.CONVERSATIONAL, 40.0)


def test_included_set_is_gone(tmp_path):
    with pytest.raises(ConfigError, match="@all"):
        load(tmp_path, '[clients.hermes]\ntoken_sha256="' + "a" * 64 + '"\nread=["@included"]\n')


def test_client_defaults(tmp_path):
    c = load(tmp_path, f'[clients.c]\ntoken_sha256="{HASH}"\nread=["@all"]\nwrite=["agent_wiki"]\n').clients["c"]
    assert (c.read, c.write, c.max_trust, c.wait) == (["@all"], ["agent_wiki"], None, None)


def test_app_mode_skips_clients(tmp_path):
    p = write(tmp_path, "[clients.x]\nnot_a_key = 1\n")
    assert load_config(p, env={}, clients=False).clients == {}
    with pytest.raises(ConfigError, match="not_a_key"):
        load_config(p, env={})
    write(tmp_path, 'clients = "not a table"\n')
    assert load_config(p, env={}, clients=False).clients == {}  # not even read


def test_client_scopes_key_is_gone(tmp_path):
    with pytest.raises(ConfigError, match="scopes"):
        load(tmp_path, '[clients.c]\ntoken_sha256="' + "a" * 64 + '"\nscopes=[]\n')


@pytest.mark.parametrize(
    "rights,needle",
    [
        ('read=["Sk-Secret-Token"]', "read"),
        ('write=["@all"]', "write"),
        ('write=["Sk-Secret-Token"]', "write"),
        ('max_trust="trusted"', "max_trust"),
    ],
)
def test_client_rights_invalid_without_echo(tmp_path, rights, needle):
    with pytest.raises(ConfigError) as exc:
        load(tmp_path, f'[clients.c]\ntoken_sha256="{HASH}"\n{rights}\n')
    assert needle in str(exc.value) and "client 'c'" in str(exc.value)
    assert "Sk-Secret-Token" not in str(exc.value)


def test_name_longer_than_40_is_refused(tmp_path):
    with pytest.raises(ConfigError, match="invalid source name"):
        load(tmp_path, f'[sources.{"a" * 41}]\nwiki="w"\npurpose="p"\n')


def test_name_rule():
    assert valid_name("a" * 40) and valid_name("facts_wiki2")
    assert not any(valid_name(n) for n in ("a" * 41, "Facts", "2a", "a-b", "", "_a"))


def test_relative_token_file_against_base(tmp_path):
    (tmp_path / "secrets").mkdir()
    (tmp_path / "secrets" / "t").write_text("tok\n")
    assert resolve_secret({"token_file": "secrets/t"}, "token", base=tmp_path) == "tok"


def test_section_and_optional_secret_pass_base(tmp_path):
    (tmp_path / "t").write_text("tok\n")
    assert section_secret({"token_file": "t"}, "token", "source 'x'", base=tmp_path) == "tok"
    assert optional_secret({"token_file": "t"}, "token", "source 'x'", base=tmp_path) == "tok"


async def test_semantic_token_file_relative_to_base(tmp_path):
    (tmp_path / "embed").write_text("e-tok\n")
    section = {"embed_url": "http://e:1", "rerank_url": "http://r:1", "embed_token_file": "embed"}
    client = semantic_client(section, base=tmp_path)
    assert client._embed_token == "e-tok"
    await client.close()


def test_config_path_and_default_data_dir(tmp_path):
    path = write(tmp_path, "")
    cfg = load_config(env={"THALAMUS_CONFIG": str(path)})
    assert cfg.clients == {}
    assert str(cfg.data_dir) == "data"


def test_server_name_default():
    assert ServerConfig().name == "thalamus"


def test_config_from_thalamus_env(tmp_path):
    path = write(tmp_path, "")
    assert load_config(None, env={"THALAMUS_CONFIG": str(path)}).path == path


def test_default_config_file_name(tmp_path, monkeypatch):
    (tmp_path / "thalamus.toml").write_text("")
    monkeypatch.chdir(tmp_path)
    cfg = load_config(env={"KP_CONFIG": str(tmp_path / "old.toml")})  # the old variable is no longer read
    assert cfg.path == tmp_path / "thalamus.toml"


def test_data_dir_from_thalamus_env(tmp_path):
    path = write(tmp_path, "")
    env = {"THALAMUS_DATA_DIR": str(tmp_path / "d"), "KP_DATA_DIR": str(tmp_path / "old")}
    assert load_config(path, env=env).data_dir == tmp_path / "d"


def test_semantic_section_is_kept_raw_and_optional(tmp_path):
    cfg = load_config(write(tmp_path, '[semantic]\nembed_url = "http://e:1"\nbatch_size = 8\n'), env={})
    assert cfg.semantic == {"embed_url": "http://e:1", "batch_size": 8}
    assert load_config(write(tmp_path, ""), env={}).semantic is None


def test_search_all_section_is_kept_raw_and_optional(tmp_path):
    cfg = load_config(write(tmp_path, '[search_all]\npurpose = "All."\nrerank_texts = 8\n'), env={})
    assert cfg.search_all == {"purpose": "All.", "rerank_texts": 8}
    assert load_config(write(tmp_path, ""), env={}).search_all is None


def test_unlock_is_optional_and_hidden(tmp_path):
    # A top-level list of hidden options; none unless named.
    assert load_config(write(tmp_path, ""), env={}).unlock == frozenset()
    cfg = load_config(write(tmp_path, 'unlock = ["unsupported", "experimental"]\n[server]\nport = 8001\n'), env={})
    assert cfg.unlock == frozenset({"unsupported", "experimental"}) and cfg.server.port == 8001
    # Only "experimental" is named in the example (and in docs/experimental/); "unsupported" stays hidden.
    assert "unsupported" not in (Path(__file__).parents[2] / "thalamus.toml.example").read_text(encoding="utf-8")


def test_experimental_section_is_kept_raw_and_optional(tmp_path):
    cfg = load_config(write(tmp_path, '[experimental.systemone_proxy]\nupstream_model = "m"\n'), env={})
    assert cfg.experimental == {"systemone_proxy": {"upstream_model": "m"}}
    assert load_config(write(tmp_path, ""), env={}).experimental is None
    with pytest.raises(ConfigError, match=r"\[experimental\]"):
        load_config(write(tmp_path, 'experimental = "on"\n'), env={})


def test_missing_file(tmp_path):
    with pytest.raises(ConfigError) as exc:
        load_config(tmp_path / "nope.toml", env={})
    assert "not found" in str(exc.value)


@pytest.mark.parametrize(
    "text,needle",
    [
        ("[nonsense]\nx = 1", "unknown top-level"),
        ("[server]\nprot = 1", "prot"),
        ('[clients.a]\ntoken_sha256 = "short"', "token_sha256"),
        (f'[clients.Bad-Name]\ntoken_sha256 = "{HASH}"', "invalid client name"),
        ("[sources.Bad]\nwiki = 'x'\npurpose = 'p'", "invalid source name"),
        ("[wikis.Bad]\nforge = 'gitlab'", "invalid connection name 'Bad' in [wikis]"),
        ("[lightrag]\nbooks = 'x'", "[lightrag.books] must be a table"),
        ("hindsight = 5", "[hindsight] must be a table"),
        ("include = 'spine.toml'", "include must be a list of paths"),
        ("include = [5]", "include must be a list of paths"),
        ("include = ['']", "include must be a list of paths"),
        ("server = 5", "[server] must be a table"),
        ("[clients]\nhermes = 'x'", "client 'hermes' must be a table"),
        ("[sources]\na = 'type'", "source 'a' must be a table"),
        ("[server]\nport = 99999", "port"),
        ('[server]\ndata_dir_env = "KP_DATA_DIR"', "data_dir_env"),
        (f'[clients."a\\n"]\ntoken_sha256 = "{HASH}"', "invalid client name"),
        ("= broken", "kp.toml"),
        ("semantic = 5", "[semantic] must be a table"),
        ("search_all = 5", "[search_all] must be a table"),
        ("[tei]\nembed_url = 'http://e:1'", "unknown top-level key(s): tei; valid: "),  # the old section name
        ("unlock = 'unsupported'", "unlock must be a list of 'unsupported', 'experimental'"),
        ("unlock = ['expert']", "unlock must be a list of"),
    ],
)
def test_invalid_configs(tmp_path, text, needle):
    with pytest.raises(ConfigError) as exc:
        load_config(write(tmp_path, text), env={})
    assert needle in str(exc.value)


def test_secrets_are_not_echoed_in_errors(tmp_path):
    secret = "Zx9" * 14 + "q"  # 43 chars, like the token printed by `thalamus token new`
    with pytest.raises(ConfigError) as exc:
        load_config(write(tmp_path, f'[clients.a]\ntoken_sha256 = "{secret}"'), env={})
    assert secret not in str(exc.value)
    assert "client 'a'" in str(exc.value)
    with pytest.raises(ConfigError) as exc:
        load_config(write(tmp_path, f'[server]\ntoken = "{secret}"'), env={})
    assert secret not in str(exc.value)


def test_job_settings_and_client_wait(tmp_path):
    text = f"""
[server]
job_ttl = "30m"
max_running_jobs = 2
max_jobs = 5

[clients.desktop]
token_sha256 = "{HASH}"
wait = "40s"
"""
    cfg = load_config(write(tmp_path, text), env={})
    assert (cfg.server.job_ttl, cfg.server.max_running_jobs, cfg.server.max_jobs) == (1800.0, 2, 5)
    assert cfg.clients["desktop"].wait == 40.0
    cfg = load_config(write(tmp_path, f'[clients.hermes]\ntoken_sha256 = "{HASH}"\n'), env={})
    assert (cfg.server.job_ttl, cfg.server.max_running_jobs, cfg.server.max_jobs) == (3600.0, 3, 20)
    assert cfg.clients["hermes"].wait is None
    cfg = load_config(write(tmp_path, "[server]\nmax_running_jobs = 2\nmax_jobs = 2"), env={})  # equal is valid
    assert (cfg.server.max_running_jobs, cfg.server.max_jobs) == (2, 2)


@pytest.mark.parametrize(
    "text,needle",
    [
        ("[server]\nmax_running_jobs = 3\nmax_jobs = 2", "max_jobs (2) must be >= max_running_jobs (3)"),
        ("[server]\nmax_running_jobs = 0", "[server] max_running_jobs must be an integer of at least 1"),
        ('[server]\njob_ttl = "0s"', "[server] job_ttl must be a duration above 0"),
        (
            f'[clients.desktop]\ntoken_sha256 = "{HASH}"\nwait = "0s"',
            "client 'desktop' wait must be a duration above 0",
        ),
    ],
)
def test_invalid_job_settings(tmp_path, text, needle):
    with pytest.raises(ConfigError) as exc:
        load_config(write(tmp_path, text), env={})
    assert needle in str(exc.value)


def test_resolve_secret_from_env():
    assert resolve_secret({"token_env": "T"}, "token", env={"T": " s3cret \n"}) == "s3cret"


@pytest.mark.parametrize("value", ["sk-live-Zx9Zx9Zx9", "has space", "1ABC", "A=B", 42])
def test_resolve_secret_rejects_invalid_env_names_without_echoing_them(value):
    with pytest.raises(ConfigError) as exc:
        resolve_secret({"token_env": value}, "token", env={str(value): "x"})
    assert "'token_env' is not a valid environment variable name" in str(exc.value)
    assert str(value) not in str(exc.value)


def test_resolve_secret_from_file(tmp_path):
    secret = tmp_path / "token"
    secret.write_text("from-file\n")
    assert resolve_secret({"token_file": str(secret)}, "token", env={}) == "from-file"


def test_resolve_secret_accepts_ordinary_token_characters():
    assert resolve_secret({"token_env": "T"}, "token", env={"T": "abc-DEF_123.~+/=:"}) == "abc-DEF_123.~+/=:"


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(chr(0xFEFF) + "sekretbody", id="bom"),  # a file written by a Windows editor
        pytest.param("sekret\nbody", id="line-break"),
        pytest.param("sekret" + chr(0xA0) + "body", id="no-break-space"),
        pytest.param("sekret" + chr(0x200B) + "body", id="zero-width-space"),
    ],
)
def test_resolve_secret_rejects_unprintable_values_without_echoing_them(tmp_path, value):
    # such a value would make the HTTP library fail with the whole `Bearer <value>` header in its message
    secret = tmp_path / "token"
    secret.write_text(value, encoding="utf-8")
    for section, env in (({"token_file": str(secret)}, {}), ({"token_env": "T"}, {"T": value})):
        with pytest.raises(ConfigError) as exc:
            resolve_secret(section, "token", env=env)
        assert "must be printable ASCII" in str(exc.value) and "token_" in str(exc.value)
        assert "sekret" not in str(exc.value)


@pytest.mark.parametrize(
    "section,env,needle",
    [
        ({}, {}, "exactly one"),
        ({"token_env": "T", "token_file": "/x"}, {}, "exactly one"),
        ({"token_env": "T"}, {}, "unset or empty"),
        ({"token_file": "/does/not/exist"}, {}, "cannot read"),
    ],
)
def test_resolve_secret_errors(section, env, needle):
    with pytest.raises(ConfigError) as exc:
        resolve_secret(section, "token", env=env)
    assert needle in str(exc.value)


@pytest.mark.parametrize(
    ("content", "problem"),
    [(b" \n", "is empty"), (b"\xff\xfesekret", "is not UTF-8 text")],  # \xff\xfe: a UTF-16 byte order mark
    ids=["empty", "not-utf8"],
)
def test_resolve_secret_rejects_an_empty_or_undecodable_file(tmp_path, content, problem):
    secret = tmp_path / "token"
    secret.write_bytes(content)
    with pytest.raises(ConfigError) as exc:
        resolve_secret({"token_file": str(secret)}, "token", env={})
    assert str(exc.value) == f"token_file {secret} {problem}"


def test_parse_section_errors_start_with_the_section():
    assert parse_section(ServerConfig, {"port": 8080}, "[server]").port == 8080
    with pytest.raises(ConfigError) as exc:
        parse_section(ServerConfig, {"port": 0}, "[server]")
    assert str(exc.value) == "[server] port must be an integer from 1 to 65535"


def test_section_secret_errors_start_with_the_section(monkeypatch):
    monkeypatch.setenv("KP_TEST_SECTION_TOKEN", "s3cret")
    monkeypatch.delenv("KP_TEST_SECTION_UNSET", raising=False)
    assert section_secret({"token_env": "KP_TEST_SECTION_TOKEN"}, "token", "source 'x'") == "s3cret"
    with pytest.raises(ConfigError) as exc:
        section_secret({"token_env": "KP_TEST_SECTION_UNSET"}, "token", "source 'x'")
    assert str(exc.value) == (
        "source 'x': environment variable KP_TEST_SECTION_UNSET (from 'token_env') is unset or empty"
    )


def test_optional_secret_is_none_only_without_a_reference(monkeypatch):
    monkeypatch.setenv("KP_TEST_SECTION_TOKEN", "s3cret")
    monkeypatch.delenv("KP_TEST_SECTION_UNSET", raising=False)
    assert optional_secret({}, "token", "source 'x'") is None
    assert optional_secret({"token_env": "KP_TEST_SECTION_TOKEN"}, "token", "source 'x'") == "s3cret"
    with pytest.raises(ConfigError, match=r"^source 'x': environment variable KP_TEST_SECTION_UNSET "):
        optional_secret({"token_env": "KP_TEST_SECTION_UNSET"}, "token", "source 'x'")  # named, so it must resolve
