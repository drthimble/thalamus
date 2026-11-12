import pytest

from knowledge_proxy.core.config import (
    ConfigError,
    ServerConfig,
    load_config,
    optional_secret,
    parse_duration,
    parse_section,
    resolve_secret,
    section_secret,
)

HASH = "a" * 64


def write(tmp_path, text):
    path = tmp_path / "kp.toml"
    path.write_text(text)
    return path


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
[clients.hermes]
token_sha256 = "{HASH}"
scopes = ["hindsight:read"]

[sources.hindsight]
type = "hindsight"
""",
    )
    cfg = load_config(path, env={"KP_DATA_DIR": str(tmp_path / "d")})
    assert cfg.server.port == 8000
    assert cfg.clients["hermes"].scopes == ["hindsight:read"]
    assert cfg.sources["hindsight"]["type"] == "hindsight"
    assert cfg.data_dir == tmp_path / "d"


def test_config_path_and_default_data_dir(tmp_path):
    path = write(tmp_path, "")
    cfg = load_config(env={"KP_CONFIG": str(path)})
    assert cfg.clients == {}
    assert str(cfg.data_dir) == "data"


def test_semantic_section_is_kept_raw_and_optional(tmp_path):
    cfg = load_config(write(tmp_path, '[semantic]\nembed_url = "http://e:1"\nbatch_size = 8\n'), env={})
    assert cfg.semantic == {"embed_url": "http://e:1", "batch_size": 8}
    assert load_config(write(tmp_path, ""), env={}).semantic is None


def test_search_all_section_is_kept_raw_and_optional(tmp_path):
    cfg = load_config(write(tmp_path, '[search_all]\npurpose = "All."\nrerank_texts = 8\n'), env={})
    assert cfg.search_all == {"purpose": "All.", "rerank_texts": 8}
    assert load_config(write(tmp_path, ""), env={}).search_all is None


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
        ("[sources.Bad]\ntype = 'x'", "invalid source name"),
        ("[sources.ok]\nurl = 'x'", "missing 'type'"),
        ("server = 5", "[server] must be a table"),
        ("[clients]\nhermes = 'x'", "client 'hermes' must be a table"),
        ("[sources]\na = 'type'", "source 'a' must be a table"),
        ("[server]\nport = 99999", "port"),
        ('[server]\ndata_dir_env = "KP_DATA_DIR"', "data_dir_env"),
        (f'[clients."a\\n"]\ntoken_sha256 = "{HASH}"', "invalid client name"),
        ("= broken", "kp.toml"),
        ("semantic = 5", "[semantic] must be a table"),
        ("search_all = 5", "[search_all] must be a table"),
        ("[tei]\nembed_url = 'http://e:1'", "unknown top-level sections: ['tei']"),  # the old section name
    ],
)
def test_invalid_configs(tmp_path, text, needle):
    with pytest.raises(ConfigError) as exc:
        load_config(write(tmp_path, text), env={})
    assert needle in str(exc.value)


def test_secrets_are_not_echoed_in_errors(tmp_path):
    secret = "Zx9" * 14 + "q"  # 43 chars, like the token printed by `kp token new`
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
        ("[server]\nmax_running_jobs = 0", "greater than or equal to 1"),
        ('[server]\njob_ttl = "0s"', "greater than 0"),
        (f'[clients.desktop]\ntoken_sha256 = "{HASH}"\nwait = "0s"', "greater than 0"),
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
    assert str(exc.value).startswith("[server]: ")


def test_section_secret_errors_start_with_the_section(monkeypatch):
    monkeypatch.setenv("KP_TEST_SECTION_TOKEN", "s3cret")
    monkeypatch.delenv("KP_TEST_SECTION_UNSET", raising=False)
    assert section_secret({"token_env": "KP_TEST_SECTION_TOKEN"}, "token", "source 'x'") == "s3cret"
    with pytest.raises(ConfigError) as exc:
        section_secret({"token_env": "KP_TEST_SECTION_UNSET"}, "token", "source 'x'")
    assert str(exc.value) == "source 'x': environment variable KP_TEST_SECTION_UNSET (from 'token_env') is unset or empty"


def test_optional_secret_is_none_only_without_a_reference(monkeypatch):
    monkeypatch.setenv("KP_TEST_SECTION_TOKEN", "s3cret")
    monkeypatch.delenv("KP_TEST_SECTION_UNSET", raising=False)
    assert optional_secret({}, "token", "source 'x'") is None
    assert optional_secret({"token_env": "KP_TEST_SECTION_TOKEN"}, "token", "source 'x'") == "s3cret"
    with pytest.raises(ConfigError, match=r"^source 'x': environment variable KP_TEST_SECTION_UNSET "):
        optional_secret({"token_env": "KP_TEST_SECTION_UNSET"}, "token", "source 'x'")  # named, so it must resolve
