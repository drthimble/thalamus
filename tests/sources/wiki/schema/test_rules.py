import tomllib
from datetime import date

from knowledge_proxy.sources.wiki.page import parse_page
from knowledge_proxy.sources.wiki.pages import load_pages
from knowledge_proxy.sources.wiki.schema.model import WikiSchema
from knowledge_proxy.sources.wiki.schema.rules import (
    Repo,
    check_fm,
    check_keys,
    check_section,
    check_title,
    section_key,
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
    assert "'colour' was unexpected" in issues[0].message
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
