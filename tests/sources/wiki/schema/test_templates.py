import sys

import pytest

from thalamus.sources.wiki.schema.templates import TemplateRule, load_template

RECIPE = (
    "---\nauthor: Ada\nstale_after: never\n---\n# <Rezept>\n\n"
    "## Zutaten\n- **Portionen**: <Zahl>\n- **Backzeit**: <Minuten>\n\n"
    "## Zubereitung\n```\n## kein Abschnitt\n- **kein Schlüssel**: x\n```\n### Tipp\n"
)


def templates(tmp_path, files):
    for name, text in files.items():
        (tmp_path / "_templates").mkdir(exist_ok=True)
        (tmp_path / "_templates" / name).write_text(text, encoding="utf-8")
    return tmp_path


def test_sections_are_h2_headings_and_keys_are_fact_lines(tmp_path):
    root = templates(tmp_path, {"recipe.md": RECIPE})
    assert load_template(root, "recipe") == TemplateRule(("Zutaten", "Zubereitung"), ("Portionen", "Backzeit"))


def test_a_missing_template_is_none(tmp_path):
    assert load_template(tmp_path, "recipe") is None
    assert load_template(templates(tmp_path, {"plant.md": "# P\n"}), "recipe") is None


def test_names_match_the_spelling_on_disk(tmp_path):
    # a case-insensitive file system (macOS) finds _templates/plant.md for Plant; a case-sensitive forge does not
    root = templates(tmp_path, {"plant.md": "## Facts\n"})
    assert load_template(root, "plant") == TemplateRule(("Facts",), ())
    assert load_template(root, "Plant") is None
    (root / "_templates").rename(root / "_Templates")
    assert load_template(root, "plant") is None


@pytest.mark.parametrize("name", ["../secret", "a/b", "a\\b", "", "nul\0"])
def test_names_with_a_path_are_refused(tmp_path, name):
    (tmp_path / "secret.md").write_text("## Geheim\n", encoding="utf-8")
    templates(tmp_path, {"b.md": "## B\n"})
    (tmp_path / "_templates" / "a").mkdir()
    (tmp_path / "_templates" / "a" / "b.md").write_text("## B\n", encoding="utf-8")
    assert load_template(tmp_path, name) is None


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need extra rights on Windows")
def test_symlinks_are_refused(tmp_path):
    outside = tmp_path / "outside.md"
    outside.write_text("## Draußen\n", encoding="utf-8")
    root = tmp_path / "wiki"
    (root / "_templates").mkdir(parents=True)
    (root / "_templates" / "recipe.md").symlink_to(outside)
    assert load_template(root, "recipe") is None
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "plant.md").write_text("## Facts\n", encoding="utf-8")
    other = tmp_path / "other"
    other.mkdir()
    (other / "_templates").symlink_to(elsewhere)
    assert load_template(other, "plant") is None
