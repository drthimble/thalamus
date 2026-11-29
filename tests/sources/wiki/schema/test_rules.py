import tomllib
from datetime import date

import pytest

from thalamus.sources.wiki.page import parse_page
from thalamus.sources.wiki.pages import load_pages
from thalamus.sources.wiki.schema.model import WikiSchema
from thalamus.sources.wiki.schema.rules import (
    PAGE_RULES,
    RULE_CODES,
    Repo,
    check_fm,
    check_fresh,
    check_index,
    check_keys,
    check_link,
    check_name,
    check_placeholder,
    check_section,
    check_title,
    is_index,
    link_target,
    overdue,
    section_key,
    slugs,
)

SCHEMA = WikiSchema.model_validate(
    tomllib.loads(
        """
base = 1
ignore = ["_*.md"]
max_age_days = 365

[frontmatter]
type = "object"
required = ["type", "updated"]
additionalProperties = false
[frontmatter.properties]
type = { enum = ["fact", "recipe", "plant"] }
updated = { type = "string", format = "date" }
status = { enum = ["draft", "stable"] }
tags = { type = "array", items = { type = "string" } }

[types.fact]
paths = ["**"]

[types.recipe]
paths = ["kitchen/**"]
sections = ["Zutaten", "Zubereitung"]
frontmatter = { required = ["tags"] }

[types.plant]
paths = ["garden/**"]
sections = ["Facts"]
keys = ["Lateinisch", "Lage"]
max_age_days = 730
"""
    )
)
TODAY = date(2026, 10, 5)


def page(path, text):
    return parse_page(path, text)


def repo(tmp_path, files=None, renames=None, indexed=()):
    for path, text in (files or {}).items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text, encoding="utf-8")
    paths = {p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*")}
    return Repo(SCHEMA, load_pages(tmp_path, []), paths, renames or {}, set(indexed), TODAY)


def codes(issues):
    return [(i.code, i.severity) for i in issues]


def test_fm_missing_and_unparsable(tmp_path):
    r = repo(tmp_path)
    assert codes(check_fm(page("a.md", "# A\n"), r)) == [("FM", "error")]
    issues = check_fm(page("a.md", "---\ntype: [\n---\n# A\n"), r)
    assert codes(issues) == [("FM", "error")]
    assert "not valid YAML" in issues[0].message


def test_fm_reports_every_violation_at_once(tmp_path):
    text = "---\ntype: fakt\nupdated: 2026-6-3\ntags: garten\ncolour: red\n---\n# A\n"
    issues = check_fm(page("a.md", text), repo(tmp_path))
    assert codes(issues) == [("FM_UNKNOWN", "warning")] + [("FM", "error")] * 4
    assert "'colour'" in issues[0].message
    assert [i.message.split(":")[0] for i in issues[1:4]] == ["$.tags", "$.type", "$.updated"]
    assert issues[4].fix == "set type: fact"


def test_fm_keeps_dates_as_strings(tmp_path):
    assert check_fm(page("a.md", "---\ntype: fact\nupdated: 2026-06-03\n---\n# A\n"), repo(tmp_path)) == []


def test_fm_type_must_match_the_path(tmp_path):
    issues = check_fm(page("garden/x.md", "---\ntype: fact\nupdated: 2026-06-03\n---\n# X\n"), repo(tmp_path))
    assert codes(issues) == [("FM", "error")]
    assert issues[0].fix == "set type: plant"


def test_fm_type_fragment_is_combined(tmp_path):
    issues = check_fm(page("kitchen/x.md", "---\ntype: recipe\nupdated: 2026-06-03\n---\n# X\n"), repo(tmp_path))
    assert codes(issues) == [("FM", "error")]
    assert "'tags'" in issues[0].message


def test_title(tmp_path):
    r = repo(tmp_path)
    assert check_title(page("a.md", "# A\n## B\n"), r) == []
    assert codes(check_title(page("a.md", "text\n"), r)) == [("TITLE", "error")]
    assert check_title(page("a.md", "# A\n# B\n"), r)[0].line == 2
    assert check_title(page("a.md", "## B\n# A\n"), r)[0].message == "the H1 is not the first heading"


def test_sections_compare_tolerantly(tmp_path):
    text = "# R\n\n## Zutaten (3 Personen):\n- Mehl\n\n## zubereitung:\nKneten.\n"
    assert check_section(page("kitchen/r.md", text), repo(tmp_path)) == []
    assert section_key("Zubereitung (ausführlich):") == "zubereitung"
    assert section_key("Zutaten: (3 Personen)") == "zutaten"


def test_section_missing_or_empty(tmp_path):
    issues = check_section(page("kitchen/r.md", "# R\n\n## Zutaten:\n\n## Tipp:\nx\n"), repo(tmp_path))
    assert codes(issues) == [("SECTION", "warning"), ("SECTION", "error")]
    assert issues[1].message == "section '## Zubereitung' missing"
    assert check_section(page("homelab/ports.md", "# P\n"), repo(tmp_path)) == []  # fact needs no section


def test_keys(tmp_path):
    text = "# L\n\n## Facts\n- **lateinisch**: Lavandula\n"
    issues = check_keys(page("garden/l.md", text), repo(tmp_path))
    assert [i.message for i in issues] == ["fact 'Lage' missing"]
    assert check_keys(page("homelab/ports.md", "# P\n"), repo(tmp_path)) == []


def test_link_targets_resolve_relative_to_the_page():
    assert link_target("garden/README.md", "lavendel.md") == ("garden/lavendel.md", "")
    assert link_target("garden/README.md", "../SCHEMA.md#links") == ("SCHEMA.md", "links")
    assert link_target("garden/a.md", "apfelbaum-goldparm%C3%A4ne.md") == ("garden/apfelbaum-goldparmäne.md", "")
    assert link_target("garden/a.md", "#facts") == ("garden/a.md", "facts")
    assert link_target("garden/a.md", "/homelab/ports.md") == ("homelab/ports.md", "")
    assert link_target("a.md", "../../x.md") == ("../../x.md", "")
    assert link_target("a.md", "https://example.org/x.md") is None
    assert link_target("a.md", "mailto:me@example.org") is None
    assert link_target("a.md", "//example.org/x.md") is None  # protocol-relative URL, not a repo path


def test_links(tmp_path):
    text = (
        "# A\n## Facts\n"
        "[ok](apfelbaum-goldparm%C3%A4ne.md) [raw](apfelbaum-goldparmäne.md#facts) [web](https://x.org/y.md)\n"
        "[ignored file](../_template.md#t) [self](#facts) [folder](../kitchen/) `[code](nope.md)`\n"
        "[gone](nope.md)\n"
        "[moved](../kitchen/old.md#zutaten)\n"
        "[anchor](../_template.md#nope)\n"
        "[out](../../etc/passwd)\n"
        "[case](Apfelbaum-Goldparmäne.md)\n"
    )
    other = "# T\n\n## Facts\n"
    files = {"garden/a.md": text, "garden/apfelbaum-goldparmäne.md": other, "_template.md": other}
    r = repo(tmp_path, {**files, "kitchen/new.md": other}, renames={"kitchen/old.md": "kitchen/new.md"})
    issues = check_link(r.pages["garden/a.md"], r)
    assert [(i.line, i.message, i.fix) for i in issues] == [
        (5, "link target missing: nope.md", None),
        (6, "link target missing: ../kitchen/old.md#zutaten", "moved to ../kitchen/new.md#zutaten"),
        (7, "anchor #nope not found in _template.md", None),
        (8, "link leaves the repository: ../../etc/passwd", None),
        (9, "link target missing: Apfelbaum-Goldparmäne.md", None),  # wrong case: Forgejo answers 404
    ]


def test_slugs_keep_umlauts_and_number_repeats():
    p = page("a.md", "# Grüner Bambus\n## Rules · 0-1023 — Canonical\n## Zutaten (3 Personen):\n## Tipp\n## Tipp\n")
    assert slugs(p) == {"grüner-bambus", "rules-0-1023-canonical", "zutaten-3-personen", "tipp", "tipp-1"}
    assert slugs(page("a.md", "# A b\n## A b\n"), "gitlab") == {"a-b", "a-b-1"}


@pytest.mark.parametrize(("heading", "forgejo", "gitlab"), [
    ("Fragen & Antworten", "fragen-antworten", "fragen--antworten"),
    ("Version 3.5", "version-3-5", "version-35"),
    ("Ein/Aus", "ein-aus", "einaus"),
    ("Größe und Ü", "größe-und-ü", "größe-und-ü"),
    ("a - b", "a-b", "a---b"),
])
def test_slugs_follow_the_anchor_rule(heading, forgejo, gitlab):
    p = page("a.md", f"# {heading}\n")
    assert slugs(p) == {forgejo}
    assert slugs(p, "gitlab") == {gitlab}
    assert slugs(p, "github") == {gitlab}  # GitHub's rule is gitlab.com's today


def test_index(tmp_path):
    r = repo(tmp_path, indexed=["garden/lavendel.md"])
    assert check_index(page("garden/lavendel.md", "# L\n"), r) == []
    issues = check_index(page("homelab/host.md", "# H\n"), r)
    assert [(i.code, i.severity, i.message) for i in issues] == [
        ("INDEX", "warning", "not linked from any README.md or INDEX.md"),
    ]


@pytest.mark.parametrize(("path", "expected"), [
    ("README.md", True), ("garden/README.md", True), ("INDEX.md", True), ("kitchen/INDEX.md", True),
    ("index.md", False), ("readme.md", False), ("garden/lavendel.md", False),
])
def test_is_index(path, expected):
    assert is_index(path) is expected


def test_fresh_uses_the_type_override(tmp_path):
    r = repo(tmp_path)
    old = "---\ntype: plant\nupdated: 2025-01-01\n---\n# L\n"
    assert check_fresh(page("garden/l.md", old), r) == []  # 642 days < 730
    issues = check_fresh(page("homelab/h.md", old.replace("plant", "fact")), r)
    assert codes(issues) == [("FRESH", "info")]
    assert issues[0].message == "updated 2025-01-01 is older than 365 days"
    assert not overdue(page("homelab/h.md", "# H\n> Last updated: YYYY-MM-DD\n"), SCHEMA, TODAY)
    assert overdue(page("homelab/h.md", "# H\n> Last updated: 2024-01-01\n"), SCHEMA, TODAY)
    assert not overdue(page("homelab/h.md", "---\nupdated: 2024-13-01\n---\n# H\n"), SCHEMA, TODAY)


def test_name(tmp_path):
    r = repo(tmp_path)
    assert check_name(page("garden/apfelbaum-james-grieve.md", "# A\n"), r) == []
    assert codes(check_name(page("kitchen/lemon_squash.md", "# L\n"), r)) == [("NAME", "warning")]
    assert codes(check_name(page("garden/bambus-grüner-bambus.md", "# B\n"), r)) == [("NAME", "warning")]


def test_placeholders_outside_code(tmp_path):
    text = (
        "---\ntype: fact\nupdated: 2026-06-03\n---\n"
        "# <Title>\n"
        "> Last updated: YYYY-MM-DD\n"
        "## Hardware\nTODO — RAM\n"
        "| ToDo | `TODO` | <https://example.org> | <!-- note --> | <br> <details> a < b > c <-> [l](<a.md>) |\n"
        "```\nTODO <key>\n```\n"
    )
    issues = check_placeholder(page("homelab/host.md", text), repo(tmp_path))
    assert [(i.line, i.message) for i in issues] == [
        (5, "template marker left: <Title>"),
        (6, "template marker left: YYYY-MM-DD"),
        (8, "template marker left: TODO"),
    ]


def test_rule_codes_are_the_codes_the_rules_emit(tmp_path):
    # one page that breaks every page rule: RULE_CODES (the valid skip_rules) must not drift from the rules
    text = "---\ntype: fact\nupdated: 2020-01-01\ncolour: red\n---\nTODO [x](nope.md)\n"
    p = page("garden/Lemon_x.md", text)
    assert {i.code for rule in PAGE_RULES for i in rule(p, repo(tmp_path))} == RULE_CODES
