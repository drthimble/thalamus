import sys

import pytest

from thalamus.sources.wiki.schema.model import ValidateError, load_schema

SCHEMA = """
base = 1
ignore = ["_meta/**", "_templates/**", "_facts/**", "SCHEMA.md"]

[frontmatter]
type = "object"
required = ["author"]
[frontmatter.properties]
author = { type = "string" }
stale_after = { oneOf = [{ type = "integer", minimum = 1 }, { const = "never" }] }
template = { type = "string" }

[kinds.chat]
frontmatter = { required = ["author", "chat_id", "source", "chat_date", "updated", "content_fingerprint", "tags", "topics"] }
skip_rules = ["PLACEHOLDER", "FRESH"]

[kinds.topic]
frontmatter = { required = ["author", "title"] }
"""


def write(tmp_path, text):
    path = tmp_path / "wiki-schema.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_load_schema_reads_all_parts(tmp_path):
    schema = load_schema(write(tmp_path, SCHEMA))
    assert schema.base == 1
    assert schema.ignore == ["_meta/**", "_templates/**", "_facts/**", "SCHEMA.md"]
    assert schema.max_age_days == 365  # the default
    assert set(schema.kinds) == {"chat", "topic"}
    assert schema.kinds["chat"].skip_rules == ["PLACEHOLDER", "FRESH"]
    assert schema.kinds["topic"].skip_rules == []


def test_frontmatter_per_kind(tmp_path):
    schema = load_schema(write(tmp_path, SCHEMA))
    assert schema.frontmatter_schema("human") == schema.frontmatter
    assert schema.frontmatter_schema("agent") == schema.frontmatter
    assert schema.frontmatter_schema("topic") == {"allOf": [schema.frontmatter, {"required": ["author", "title"]}]}


def test_no_kinds(tmp_path):
    schema = load_schema(write(tmp_path, "base = 1\n"))
    assert (schema.kinds, schema.max_age_days, schema.anchors) == ({}, 365, "forgejo")
    assert load_schema(write(tmp_path, "base = 1\nmax_age_days = 730\n")).max_age_days == 730
    assert schema.frontmatter_schema("chat") == {}


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("base = 2\n", "base"),
        ("base = 1\nfrontmatter = { type = \"objekt\" }\n", "invalid JSON Schema"),
        ("base = 1\n[kinds.chat]\nsection = [\"Facts\"]\n", "section"),
        ("base = 1\n[kinds.plant]\nskip_rules = []\n", "kinds.plant"),
        ("base = \n", "line 1"),
        ('base = 1\nanchors = "bitbucket"\n', "anchors"),
        ("base = 1\nmax_age_days = 0\n", "max_age_days"),
        ("base = 1\nbogus = 1\n", "bogus"),
        (
            'base = 1\n[kinds.chat]\nfrontmatter = { properties = { x = { "$ref" = "https://example.invalid/s.json" } } }\n',
            r"kinds.chat.frontmatter\] uses unsupported keywords: \$ref",
        ),
    ],
)
def test_invalid_schemas_are_rejected(tmp_path, text, message):
    with pytest.raises(ValidateError, match=message):
        load_schema(write(tmp_path, text))


@pytest.mark.parametrize(
    ("base", "message"),
    [
        (2, r"base = 2 is a newer wiki format than this Thalamus reads \(base 1\): update Thalamus"),
        (0, r"base = 0 is an older wiki format than this Thalamus reads \(base 1\): bring the wiki to base 1"),
    ],
)
def test_an_unknown_base_says_which_side_to_update(tmp_path, base, message):
    with pytest.raises(ValidateError, match=message):
        load_schema(write(tmp_path, f"base = {base}\n"))


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need extra rights on Windows")
def test_a_symlinked_schema_file_is_rejected(tmp_path):
    target = tmp_path / "elsewhere.toml"
    target.write_text("base = 1\n", encoding="utf-8")
    link = tmp_path / "wiki-schema.toml"
    link.symlink_to(target)
    with pytest.raises(ValidateError, match="symlink"):
        load_schema(link)


def test_missing_schema_file(tmp_path):
    with pytest.raises(ValidateError, match="wiki-schema.toml not found"):
        load_schema(tmp_path / "wiki-schema.toml")


def test_anchors_load(tmp_path):
    assert load_schema(write(tmp_path, 'base = 1\nanchors = "gitlab"\n')).anchors == "gitlab"
    assert load_schema(write(tmp_path, 'base = 1\nanchors = "github"\n')).anchors == "github"


def test_skip_rules_must_name_known_codes(tmp_path):
    text = 'base = 1\n[kinds.chat]\nskip_rules = ["PLACEHOLDR"]\n'
    with pytest.raises(ValidateError, match="unknown rule code 'PLACEHOLDR'"):
        load_schema(write(tmp_path, text))
