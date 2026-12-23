import tomllib
from datetime import date

import pytest

from thalamus.sources.wiki.page import parse_page
from thalamus.sources.wiki.pages import load_pages, spine_files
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
    check_template,
    check_title,
    is_index,
    link_target,
    overdue,
    section_key,
    slugs,
)
from thalamus.sources.wiki.schema.templates import load_template

SCHEMA = WikiSchema.model_validate(
    tomllib.loads(
        """
base = 2
ignore = ["_*.md", "_templates/**"]
max_age_days = 365

[frontmatter]
type = "object"
required = ["updated"]
additionalProperties = false
[frontmatter.properties]
author = { type = "string" }
updated = { type = "string", format = "date" }
status = { enum = ["draft", "stable"] }
tags = { type = "array", items = { type = "string" } }
template = { type = "string" }
stale_after = { oneOf = [{ type = "integer", minimum = 1 }, { const = "never" }] }
chat_id = { type = "string" }

[kinds.chat]
frontmatter = { required = ["author", "chat_id"] }
skip_rules = ["PLACEHOLDER"]
"""
    )
)
TODAY = date(2026, 10, 5)
TEMPLATES = {
    "_templates/recipe.md": "---\nstale_after: never\n---\n# <Rezept>\n\n## Zutaten\n\n## Zubereitung\n",
    "_templates/plant.md": "# <Pflanze>\n\n## Facts\n- **Lateinisch**: <Name>\n- **Lage**: <sonnig>\n",
}


def page(path, text):
    return parse_page(path, text)


def repo(tmp_path, files=None, renames=None, indexed=()):
    for path, text in {**TEMPLATES, **(files or {})}.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text, encoding="utf-8")
    paths = {p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*")}
    templates = {name: load_template(tmp_path, name) for name in ("recipe", "plant", "Plant", "nope")}
    return Repo(SCHEMA, load_pages(tmp_path, [], spine_files(tmp_path)), paths, renames or {}, set(indexed), templates, TODAY)


def codes(issues):
    return [(i.code, i.severity) for i in issues]


def test_fm_missing_and_unparsable(tmp_path):
    r = repo(tmp_path)
    assert codes(check_fm(page("a.md", "# A\n"), r)) == [("FM", "error")]
    issues = check_fm(page("a.md", "---\nauthor: [\n---\n# A\n"), r)
    assert codes(issues) == [("FM", "error")]
    assert "not valid YAML" in issues[0].message


def test_fm_reports_every_violation_at_once(tmp_path):
    text = "---\nauthor: 3\nupdated: 2026-6-3\ntags: garten\ncolour: red\nstale_after: 0\n---\n# A\n"
    issues = check_fm(page("a.md", text), repo(tmp_path))
    assert codes(issues) == [("FM_UNKNOWN", "warning")] + [("FM", "error")] * 4
    assert "'colour'" in issues[0].message
    assert [i.message.split(":")[0] for i in issues[1:]] == ["$.author", "$.stale_after", "$.tags", "$.updated"]


def test_fm_keeps_dates_as_strings(tmp_path):
    assert check_fm(page("a.md", "---\nauthor: Ada\nupdated: 2026-06-03\n---\n# A\n"), repo(tmp_path)) == []


def test_fm_a_type_is_just_an_unknown_field(tmp_path):
    issues = check_fm(page("a.md", "---\ntype: fact\nupdated: 2026-06-03\n---\n# A\n"), repo(tmp_path))
    assert codes(issues) == [("FM_UNKNOWN", "warning")]


def test_fm_kind_fragment_is_combined(tmp_path):
    text = "---\nauthor: spine:ada\nupdated: 2026-06-03\n---\n# X\n"
    issues = check_fm(page("chats/x.md", text), repo(tmp_path))
    assert codes(issues) == [("FM", "error")]
    assert "'chat_id'" in issues[0].message
    human = "---\nauthor: Ada\nupdated: 2026-06-03\n---\n# X\n"  # the chat fragment is not for her
    assert check_fm(page("chats/x.md", human), repo(tmp_path)) == []


def test_title(tmp_path):
    r = repo(tmp_path)
    assert check_title(page("a.md", "# A\n## B\n"), r) == []
    assert codes(check_title(page("a.md", "text\n"), r)) == [("TITLE", "error")]
    assert check_title(page("a.md", "# A\n# B\n"), r)[0].line == 2
    assert check_title(page("a.md", "## B\n# A\n"), r)[0].message == "the H1 is not the first heading"


RECIPE = "---\nupdated: 2026-06-03\ntemplate: recipe\n---\n"
PLANT = "---\nupdated: 2026-06-03\ntemplate: plant\n---\n"


def test_sections_compare_tolerantly(tmp_path):
    text = RECIPE + "# R\n\n## Zutaten (3 Personen):\n- Mehl\n\n## zubereitung:\nKneten.\n"
    assert check_section(page("kitchen/r.md", text), repo(tmp_path)) == []
    assert section_key("Zubereitung (ausführlich):") == "zubereitung"
    assert section_key("Zutaten: (3 Personen)") == "zutaten"


def test_section_missing_or_empty(tmp_path):
    issues = check_section(page("kitchen/r.md", RECIPE + "# R\n\n## Zubereitung:\n\n## Tipp:\nx\n"), repo(tmp_path))
    assert codes(issues) == [("SECTION", "error"), ("SECTION", "warning")]
    assert issues[0].message == "section '## Zutaten' missing"
    assert issues[1].message == "section '## Zubereitung' is empty"


def test_a_page_without_template_needs_no_section_or_key(tmp_path):
    p = page("kitchen/r.md", "---\nupdated: 2026-06-03\n---\n# R\n")
    assert check_section(p, repo(tmp_path)) == check_keys(p, repo(tmp_path)) == check_template(p, repo(tmp_path)) == []


def test_keys(tmp_path):
    text = PLANT + "# L\n\n## Facts\n- **lateinisch**: Lavandula\n"
    issues = check_keys(page("garden/l.md", text), repo(tmp_path))
    assert [(i.code, i.severity, i.message) for i in issues] == [("KEYS", "warning", "fact 'Lage' missing")]


def test_template_not_found(tmp_path):
    p = page("kitchen/r.md", "---\nupdated: 2026-06-03\ntemplate: nope\n---\n# R\n")
    issues = check_template(p, repo(tmp_path))
    assert [(i.code, i.severity, i.line, i.message) for i in issues] == [
        ("TEMPLATE", "error", 1, "template nope not found in _templates/"),
    ]
    assert check_section(p, repo(tmp_path)) == check_keys(p, repo(tmp_path)) == []  # nothing to compare with
    assert check_template(page("kitchen/r.md", RECIPE + "# R\n"), repo(tmp_path)) == []


def test_template_names_match_exactly(tmp_path):
    # macOS finds _templates/plant.md for Plant; a case-sensitive forge does not
    p = page("garden/l.md", "---\nupdated: 2026-06-03\ntemplate: Plant\n---\n# L\n")
    assert [i.message for i in check_template(p, repo(tmp_path))] == ["template Plant not found in _templates/"]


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


def fresh(r, front):
    return codes(check_fresh(page("homelab/h.md", f"---\n{front}---\n# H\n"), r))


def test_fresh_follows_stale_after_else_max_age_days(tmp_path):
    r = repo(tmp_path)
    assert fresh(r, "updated: 2025-10-05\n") == []  # 365 days
    issues = check_fresh(page("homelab/h.md", "---\nupdated: 2025-10-04\n---\n# H\n"), r)
    assert codes(issues) == [("FRESH", "info")]
    assert issues[0].message == "updated 2025-10-04 is older than 365 days"
    assert fresh(r, "updated: 2026-09-25\nstale_after: 10\n") == []  # 10 days
    issues = check_fresh(page("homelab/h.md", "---\nupdated: 2026-09-24\nstale_after: 10\n---\n# H\n"), r)
    assert [i.message for i in issues] == ["updated 2026-09-24 is older than 10 days"]
    assert fresh(r, "updated: 2024-10-04\nstale_after: 730\n") == [("FRESH", "info")]
    assert fresh(r, "updated: 2025-01-01\nstale_after: 730\n") == []
    assert fresh(r, "updated: 1900-01-01\nstale_after: never\n") == []
    assert fresh(r, "updated: 2024-01-01\nstale_after: 0\n") == [("FRESH", "info")]  # invalid: max_age_days (FM)
    assert not overdue(page("homelab/h.md", "---\nupdated: YYYY-MM-DD\n---\n# H\n"), SCHEMA, TODAY)
    assert overdue(page("homelab/h.md", "---\nupdated: 2024-01-01\n---\n# H\n"), SCHEMA, TODAY)
    # The old format's line is no date any more.
    assert not overdue(page("homelab/h.md", "# H\n> Last updated: 2024-01-01\n"), SCHEMA, TODAY)
    assert not overdue(page("homelab/h.md", "---\nupdated: 2024-13-01\n---\n# H\n"), SCHEMA, TODAY)


def test_name(tmp_path):
    r = repo(tmp_path)
    assert check_name(page("garden/apfelbaum-james-grieve.md", "# A\n"), r) == []
    assert codes(check_name(page("kitchen/lemon_squash.md", "# L\n"), r)) == [("NAME", "warning")]
    assert codes(check_name(page("garden/bambus-grüner-bambus.md", "# B\n"), r)) == [("NAME", "warning")]


def test_placeholders_outside_code(tmp_path):
    text = (
        "---\nauthor: Ada\nupdated: 2026-06-03\n---\n"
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
    text = "---\nupdated: 2020-01-01\ncolour: red\nstale_after: 0\ntemplate: plant\n---\nTODO [x](nope.md)\n"
    p = page("garden/Lemon_x.md", text)
    r = repo(tmp_path)
    found = {i.code for rule in PAGE_RULES for i in rule(p, r)}
    missing = page("garden/x.md", "---\ntemplate: nope\n---\n# X\n")
    assert found | {i.code for i in check_template(missing, r)} == RULE_CODES
    assert check_template in PAGE_RULES
