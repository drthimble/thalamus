"""The coded config messages: Spine's words, one line per error, valid keys listed without hidden ones, a catalog
text per code."""

from typing import Literal

import pytest
from pydantic import Field

from thalamus.core import messages
from thalamus.core.config import (
    HIDDEN_KEYS,
    ConfigError,
    PositiveDuration,
    ServerConfig,
    StrictModel,
    load_config,
    parse_section,
    valid_keys,
)
from thalamus.interfaces.web.i18n import catalog
from thalamus.interfaces.web.render import core_text


class Inner(StrictModel):
    depth: int = Field(1, ge=0, le=5)


class Sample(StrictModel):
    name: str = Field("x", min_length=1)
    count: int = Field(1, ge=1)
    level: int = Field(1, ge=1, le=9)
    wait: PositiveDuration | None = None
    flag: bool = False
    mode: Literal["low", "mid"] = "low"
    tags: list[str] = Field(default_factory=list)
    inner: Inner = Field(default_factory=Inner)
    unlock: list[str] = Field(default_factory=list)  # a hidden key, as the top-level one


def refused(section: dict) -> ConfigError:
    with pytest.raises(ConfigError) as exc:
        parse_section(Sample, section, "[sample]")
    return exc.value


@pytest.mark.parametrize(
    ("section", "code", "text"),
    [
        ({"nmae": "a"}, "config.unknown_keys", "[sample]: unknown key(s): nmae; valid: count, flag, inner, level, "),
        ({"inner": {"deep": 1}}, "config.unknown_keys", "[sample] inner: unknown key(s): deep; valid: depth"),
        ({"name": 3}, "config.not_text", "[sample] name must be a string"),
        ({"name": ""}, "config.not_a_string", "[sample] name must be a non-empty string"),
        ({"count": "x"}, "config.integer_at_least", "[sample] count must be an integer of at least 1"),
        ({"count": 0}, "config.integer_at_least", "[sample] count must be an integer of at least 1"),
        ({"level": 10}, "config.integer_from_to", "[sample] level must be an integer from 1 to 9"),
        ({"inner": {"depth": 6}}, "config.integer_from_to", "[sample] inner.depth must be an integer from 0 to 5"),
        ({"wait": "0s"}, "config.not_positive_duration", "[sample] wait must be a duration above 0"),
        ({"wait": "soon"}, "config.invalid_value", "[sample] wait: invalid duration"),
        ({"flag": "yes please"}, "config.not_a_boolean", "[sample] flag must be a boolean"),
        ({"mode": "high"}, "config.not_one_of", "[sample] mode must be one of 'low', 'mid'"),
        ({"tags": "a"}, "config.not_a_list", "[sample] tags must be a list"),
        ({"inner": 3}, "config.not_a_table", "[sample] inner must be a table"),
    ],
)
def test_each_kind_of_error_has_its_code(section, code, text):
    exc = refused(section)
    assert [m.code for m in exc.messages] == [code]
    assert str(exc).startswith(text)
    assert "pydantic" not in str(exc) and "[type=" not in str(exc)


def test_unknown_keys_never_list_a_hidden_key():
    assert "unlock" in HIDDEN_KEYS
    assert "unlock" not in valid_keys(Sample).split(", ")
    exc = refused({"nmae": "a"})
    assert "unlock" not in exc.messages[0].params["valid"]


def test_unknown_top_level_keys_list_the_valid_ones_but_not_unlock(tmp_path):
    path = tmp_path / "t.toml"
    path.write_text("bogus = 1\n", encoding="utf-8")
    with pytest.raises(ConfigError) as exc:
        load_config(path, env={})
    (msg,) = exc.value.messages
    assert msg.code == "config.unknown_top_keys" and msg.params["keys"] == "bogus"
    assert "server" in msg.params["valid"] and "unlock" not in msg.params["valid"]


def test_several_errors_one_line_each_unknown_keys_first():
    exc = refused({"level": 0, "zzz": 1, "aaa": 2, "flag": "x"})
    assert str(exc).splitlines() == [
        "[sample]: unknown key(s): aaa, zzz; valid: count, flag, inner, level, mode, name, tags, wait",
        "[sample] level must be an integer from 1 to 9",
        "[sample] flag must be a boolean",
    ]


def test_a_model_validator_names_the_section():
    with pytest.raises(ConfigError) as exc:
        parse_section(ServerConfig, {"max_jobs": 1, "max_running_jobs": 3}, "[server]")
    assert str(exc.value) == "[server]: max_jobs (1) must be >= max_running_jobs (3)"


def test_reading_errors_are_coded(tmp_path):
    for text, code in (("[server\n", "config.invalid_toml"), (None, "config.not_found")):
        path = tmp_path / "t.toml"
        path.unlink(missing_ok=True)
        if text is not None:
            path.write_text(text, encoding="utf-8")
        with pytest.raises(ConfigError) as exc:
            load_config(path, env={})
        assert [m.code for m in exc.value.messages] == [code]
    path.write_bytes(b"\xff\xfe")
    with pytest.raises(ConfigError) as exc:
        load_config(path, env={})
    assert str(exc.value) == f"{path} is not UTF-8 text"


def test_the_english_catalog_says_what_the_codes_say():
    english = catalog("en").texts
    assert {f"core.{code}": text for code, text in messages.CODES.items()} == {
        key: text for key, text in english.items() if key.startswith("core.")
    }


def test_a_page_shows_a_coded_error_in_its_language():
    exc = refused({"level": 0, "nmae": 1})
    assert core_text("de", exc.text).splitlines() == [
        "[sample]: unbekannte Schlüssel: nmae; gültig: count, flag, inner, level, mode, name, tags, wait",
        "[sample] level muss eine ganze Zahl von 1 bis 9 sein",
    ]
    assert core_text("en", exc.text) == str(exc)
    assert core_text("de", f"prefix: {exc.text}") == f"prefix: {exc.text}"  # a plain str is shown as it is


@pytest.mark.parametrize(
    ("text", "code", "line"),
    [
        ("include = 3\n", "config.include_not_list", "include must be a list of paths (strings)"),
        ("unlock = ['expert']\n", "config.unlock_not_list", "unlock must be a list of 'unsupported', 'experimental'"),
        ("[sources.Bad]\nwiki = 'w'\n", "config.bad_source_name", "invalid source name 'Bad': start with a lowercase"),
        ("[wikis.Bad]\nweb_url = 'https://g.x/a/b'\n", "config.bad_connection_name", "invalid connection name 'Bad'"),
        ("[sources.x]\nwiki = 'w'\nlightrag = 'l'\n", "config.one_connection", "source 'x': name exactly one"),
        ("[sources.x]\npurpose = 'p'\nurl = 'u'\n", "config.override_keys", "source 'x': without a connection key"),
        ("[sources.x]\nhindsight = 'h'\n", "config.missing_key", "source 'x' bank is missing"),
    ],
)
def test_the_core_s_own_rules_are_coded(tmp_path, text, code, line):
    path = tmp_path / "t.toml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError) as exc:
        load_config(path, env={})
    assert [m.code for m in exc.value.messages] == [code] and str(exc.value).startswith(line)


def test_a_secret_error_names_its_section_never_its_value():
    from thalamus.core.config import resolve_secret, section_secret

    with pytest.raises(ConfigError) as exc:
        section_secret({"token_env": "KP_UNSET_FOR_SURE"}, "token", "[semantic]")
    assert str(exc.value) == "[semantic]: environment variable KP_UNSET_FOR_SURE (from 'token_env') is unset or empty"
    assert core_text("de", exc.value.text).startswith("[semantic]: Die Umgebungsvariable KP_UNSET_FOR_SURE")
    with pytest.raises(ConfigError) as exc:
        resolve_secret({"token_env": "not a name sk-123"}, "token", env={})
    assert str(exc.value) == "'token_env' is not a valid environment variable name"
