import pytest

from thalamus.core.config import StrictModel
from thalamus.core.search_all import DEFAULT_PURPOSE, SearchAllConfig
from thalamus.core.config import ServerConfig
from thalamus.core.semantic import SemanticConfig
from thalamus.interfaces.web import fields as fields_module
from thalamus.interfaces.web.i18n import LANGUAGES, catalog
from thalamus.interfaces.web.fields import (
    CORE_KEYS,
    REQUIRED,
    FormField,
    advanced_fields,
    flatten,
    nest,
    read_form,
    section_fields,
    show,
)

TOKEN_KEYS = {f"{p}token_{part}" for p in ("embed_", "rerank_") for part in ("env", "file")}


def test_wiki_advanced_fields():
    fields = advanced_fields("wiki")
    assert [f.key for f in fields] == ["pull_ttl", "smoke_query", "ignore", "max_changes", "max_page_kb"]
    assert (fields[0].kind, fields[0].default, show(fields[0], fields[0].default)) == ("duration", 300.0, "5m")


def test_hindsight_explore_is_nested():
    f = {f.key: f for f in advanced_fields("hindsight")}["explore.reflect_budget"]
    assert (f.kind, f.choices, f.default) == ("choice", ("low", "mid"), "low")


def test_kinds_of_every_source():
    kinds = {kind: {f.key: f.kind for f in advanced_fields(kind)} for kind in CORE_KEYS}
    assert kinds["wiki"] == {
        "pull_ttl": "duration", "smoke_query": "text", "ignore": "lines", "max_changes": "int", "max_page_kb": "int"
    }
    assert kinds["hindsight"]["explore.prefer_observations"] == "bool"
    assert kinds["hindsight"]["explore.timeout"] == "duration"
    assert kinds["lightrag"] == {
        "timeout": "duration", "ask_timeout": "duration", "max_tokens": "int", "smoke_query": "text",
        "drift_check_interval": "duration",
    }


def test_read_form_drops_empty_and_defaults():
    form = {"adv.pull_ttl": "5m", "adv.max_changes": "", "adv.smoke_query": "x"}
    assert read_form(advanced_fields("wiki"), form) == ({"smoke_query": "x"}, {})


def test_read_form_keeps_harsh_but_valid_values():
    assert read_form(advanced_fields("wiki"), {"adv.pull_ttl": "1s"})[0] == {"pull_ttl": "1s"}


def test_read_form_errors_name_the_field():
    assert set(read_form(advanced_fields("wiki"), {"adv.max_changes": "abc"})[1]) == {"max_changes"}


def test_read_form_errors_never_repeat_the_value():
    secret = "ghp_s3cretTokenValue"
    form = {f"adv.{f.key}": secret for f in advanced_fields("hindsight") if f.kind != "text"}
    values, errors = read_form(advanced_fields("hindsight"), form)
    assert values == {} and set(errors) == {key.removeprefix("adv.") for key in form}
    assert all(secret not in text for text in errors.values())


def test_read_form_checks_the_field_constraints():
    fields = advanced_fields("lightrag")
    errors = read_form(fields, {"adv.timeout": "0s", "adv.max_tokens": "30001", "adv.smoke_query": "ab"})[1]
    assert set(errors) == {"timeout", "max_tokens", "smoke_query"}


def test_read_form_types_and_nesting():
    form = {"adv.explore.timeout": "2m", "adv.explore.prefer_observations": "false", "adv.sources_max_tokens": "10"}
    assert read_form(advanced_fields("hindsight"), form) == (
        {"explore.timeout": "2m", "explore.prefer_observations": False, "sources_max_tokens": 10}, {}
    )


def test_read_form_lines():
    fields = advanced_fields("wiki")
    assert read_form(fields, {"adv.ignore": "_*.md\r\n\n  drafts/**  \n"})[0] == {"ignore": ["_*.md", "drafts/**"]}
    assert read_form(fields, {"adv.ignore": "**/_*\n**/_*/**"})[0] == {}


def test_every_field_has_its_help_in_every_catalog():
    """A field's help is a catalog text (fields.<kind or section>.<key>): a key a model gains needs its line in en
    and de, which this test asks for."""
    every = [f for kind in ("wiki", "hindsight", "lightrag") for f in advanced_fields(kind)]
    every += section_fields(SemanticConfig, TOKEN_KEYS, "semantic")
    every += section_fields(SearchAllConfig, set(), "search_all")
    every += section_fields(ServerConfig, set(), "server")
    assert {f.help_key for f in every} >= {"fields.wiki.pull_ttl", "fields.hindsight.explore.timeout"}
    for lang in LANGUAGES:
        missing = [f.help_key for f in every if f.help_key not in catalog(lang).texts]
        assert not missing, (lang, missing)
    used = {f.help_key for f in every} | {f"fields.semantic.{p}token_env" for p in ("embed_", "rerank_")}
    assert {key for key in catalog("en").texts if key.startswith("fields.")} == used  # no line left over


def test_show():
    by_key = {f.key: f for f in advanced_fields("hindsight")}
    timeout = by_key["timeout"]
    shown = [show(timeout, s) for s in (3600.0, 90.0, 0.25, 1.5, 0.0, 5400.0)]
    assert shown == ["1h", "90s", "250ms", "1.5s", "0s", "90m"]
    assert show(timeout, "2m") == "2m"
    assert show(by_key["explore.prefer_observations"], True) == "true"
    assert show({f.key: f for f in advanced_fields("wiki")}["ignore"], ["a", "b"]) == "a\nb"


def test_new_field_types_are_caught(monkeypatch):
    class Odd(StrictModel):
        purpose: str
        ratio: set[str] = set()

    monkeypatch.setitem(fields_module.CORE_KEYS, "odd", {"purpose"})
    monkeypatch.setattr(fields_module, "source_models", lambda: {"odd": Odd})
    with pytest.raises(TypeError, match="ratio"):
        advanced_fields("odd")


def test_a_hand_made_field_reads_by_its_kind():
    field = FormField(key="wait", kind="duration", default=30.0, choices=(), help_key="fields.wait")
    assert read_form([field], {"adv.wait": "1m"}) == ({"wait": "1m"}, {})
    assert set(read_form([field], {"adv.wait": "soon"})[1]) == {"wait"}


def test_nest_and_flatten():
    assert nest({"explore.timeout": "2m", "timeout": "1m"}) == {"explore": {"timeout": "2m"}, "timeout": "1m"}
    assert flatten(nest({"explore.timeout": "2m"})) == {"explore.timeout": "2m"}


def test_section_fields_cover_semantic_and_search_all():
    semantic = {f.key: f for f in section_fields(SemanticConfig, TOKEN_KEYS, "semantic")}
    assert list(semantic) == [key for key in SemanticConfig.model_fields if key not in TOKEN_KEYS]
    assert semantic["embed_url"].required and semantic["rerank_url"].required
    assert not semantic["embed_model"].required and semantic["embed_model"].kind == "text"  # str | None as str
    assert semantic["query_timeout"].kind == "duration" and semantic["batch_size"].kind == "int"
    search_all = {f.key: f for f in section_fields(SearchAllConfig, set(), "search_all")}
    assert list(search_all) == list(SearchAllConfig.model_fields)
    assert search_all["source_min_score"].kind == "float" and search_all["source_min_score"].default is None
    assert not search_all["purpose"].required and search_all["purpose"].default == DEFAULT_PURPOSE


def test_read_form_required_and_float():
    values, errors = read_form(section_fields(SemanticConfig, TOKEN_KEYS, "semantic"), {"adv.batch_size": "8"})
    assert values == {"batch_size": 8} and errors == {"embed_url": REQUIRED, "rerank_url": REQUIRED}
    fields = section_fields(SearchAllConfig, set(), "search_all")
    values, errors = read_form(fields, {"adv.source_min_score": "0.25"})
    assert values == {"source_min_score": 0.25} and errors == {}  # purpose left empty: the default applies
    assert read_form(fields, {"adv.purpose": DEFAULT_PURPOSE}) == ({}, {})  # equal to the default: left out
    values, errors = read_form(fields, {"adv.purpose": "All.", "adv.source_min_score": "high"})
    assert values == {"purpose": "All."} and set(errors) == {"source_min_score"}
    assert read_form(fields, {"adv.purpose": "All.", "adv.source_min_score": ""}) == ({"purpose": "All."}, {})
