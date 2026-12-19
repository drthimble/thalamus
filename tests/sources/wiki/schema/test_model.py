import sys

import pytest

from thalamus.sources.wiki.schema.model import ValidateError, load_schema

SCHEMA = """
base = 1
ignore = ["skill/**", "_*.md"]
max_age_days = 365

[frontmatter]
type = "object"
required = ["type", "updated"]
[frontmatter.properties]
type = { enum = ["fact", "recipe", "plant"] }
updated = { type = "string", format = "date" }

[types.fact]
paths = ["**"]

[types.recipe]
paths = ["kitchen/**"]
sections = ["Zutaten", "Zubereitung"]
frontmatter = { required = ["tags"] }

[types.plant]
paths = ["garden/**"]
sections = ["Facts"]
keys = ["Lateinisch"]
max_age_days = 730
"""


def write(tmp_path, text):
    path = tmp_path / "wiki-schema.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_load_schema_reads_all_parts(tmp_path):
    schema = load_schema(write(tmp_path, SCHEMA))
    assert schema.base == 1
    assert schema.ignore == ["skill/**", "_*.md"]
    assert schema.types["recipe"].sections == ["Zutaten", "Zubereitung"]
    assert schema.types["plant"].keys == ["Lateinisch"]


def test_type_follows_the_most_specific_glob(tmp_path):
    schema = load_schema(write(tmp_path, SCHEMA))
    assert schema.type_for("homelab/ports.md") == "fact"
    assert schema.type_for("kitchen/bread/feinbrot.md") == "recipe"
    assert schema.type_for("garden/lavendel.md") == "plant"
    assert schema.type_for("top.md") == "fact"


def test_specificity_ties_go_to_the_longer_glob_then_the_type_name(tmp_path):
    text = 'base = 1\n[types.b]\npaths = ["k/*.md"]\n[types.a]\npaths = ["k/**.md"]\n'
    schema = load_schema(write(tmp_path, text))
    assert schema.type_for("k/x.md") == "a"  # both have 5 literal characters; "k/**.md" is longer
    text = 'base = 1\n[types.c]\npaths = ["k/*.md"]\n[types.b]\npaths = ["k/*.md"]\n'
    assert load_schema(write(tmp_path, text)).type_for("k/x.md") == "b"


def test_no_matching_type(tmp_path):
    schema = load_schema(write(tmp_path, 'base = 1\n[types.plant]\npaths = ["garden/**"]\n'))
    assert schema.type_for("homelab/ports.md") is None
    assert schema.max_age(None) is None
    assert schema.frontmatter_schema(None) == {}


def test_max_age_and_frontmatter_fragment_per_type(tmp_path):
    schema = load_schema(write(tmp_path, SCHEMA))
    assert schema.max_age("plant") == 730
    assert schema.max_age("fact") == 365
    assert schema.frontmatter_schema("fact") == schema.frontmatter
    assert schema.frontmatter_schema("recipe") == {"allOf": [schema.frontmatter, {"required": ["tags"]}]}


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("base = 2\n", "base"),
        ("base = 1\nfrontmatter = { type = \"objekt\" }\n", "invalid JSON Schema"),
        ("base = 1\n[types.fact]\npaths = [\"**\"]\nsection = [\"Facts\"]\n", "section"),
        ("base = 1\n[types.fact]\npaths = []\n", "paths"),
        ("base = \n", "line 1"),
        ('base = 1\nanchors = "bitbucket"\n', "anchors"),
        ('base = 1\nmanaged_by = "me"\n', "managed_by"),
        (
            'base = 1\n[types.fact]\npaths = ["**"]\nfrontmatter = { properties = { x = { "$ref" = "https://example.invalid/s.json" } } }\n',
            r"types.fact.frontmatter\] uses unsupported keywords: \$ref",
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


def test_new_keys_load(tmp_path):
    text = 'base = 1\nanchors = "gitlab"\nmanaged_by = "spine"\n'
    text += '[types.chat]\npaths = ["chats/**"]\nskip_rules = ["PLACEHOLDER", "FRESH"]\n'
    schema = load_schema(write(tmp_path, text))
    assert (schema.anchors, schema.managed_by) == ("gitlab", "spine")
    assert load_schema(write(tmp_path, 'base = 1\nanchors = "github"\n')).anchors == "github"
    assert schema.types["chat"].skip_rules == ["PLACEHOLDER", "FRESH"]
    default = load_schema(write(tmp_path, 'base = 1\n[types.fact]\npaths = ["**"]\n'))
    assert (default.anchors, default.managed_by, default.types["fact"].skip_rules) == ("forgejo", None, [])


def test_skip_rules_must_name_known_codes(tmp_path):
    text = 'base = 1\n[types.chat]\npaths = ["chats/**"]\nskip_rules = ["PLACEHOLDR"]\n'
    with pytest.raises(ValidateError, match="unknown rule code 'PLACEHOLDR'"):
        load_schema(write(tmp_path, text))
