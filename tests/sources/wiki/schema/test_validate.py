import json
from datetime import date

import pytest

from thalamus.sources.wiki.repo import remove_tree
from thalamus.sources.wiki.schema import (
    Issue,
    ValidateError,
    format_json,
    format_markdown,
    validate,
    validate_repo,
)

TODAY = date(2026, 10, 5)


def found(issues):
    return [(i.path, i.code) for i in issues]


def test_valid_wiki_reports_only_real_findings(wiki):
    # index pages (README.md) need no front matter; skill/** and _template.md are ignored; skill links do not index host.md
    assert found(validate_repo(wiki.work, today=TODAY)) == [
        ("homelab/host.md", "INDEX"),
        ("homelab/host.md", "PLACEHOLDER"),
    ]


def test_index_md_is_an_index_page_too(wiki):
    # Spine wikis: a short README.md plus INDEX.md with the full tree; INDEX.md needs no front matter or
    # kebab-case name, and its links count for INDEX like those of a README.md
    wiki.write({"INDEX.md": "# Index\n\n- [Host](homelab/host.md)\n- [Nope](nope.md)\n"})
    assert found(validate_repo(wiki.work, today=TODAY)) == [
        ("INDEX.md", "LINK"),
        ("homelab/host.md", "PLACEHOLDER"),
    ]


FACT = "---\nauthor: Ada\nupdated: 2026-06-03\n---\n"
CHAT = "---\nauthor: spine:ada\nupdated: 2026-06-03\n---\n"


def with_template(name):
    return f"---\nauthor: Ada\nupdated: 2026-06-03\ntemplate: {name}\n---\n"


def schema_text(wiki):
    return (wiki.work / "wiki-schema.toml").read_text(encoding="utf-8")


def placeholders(issues):
    return [i.path for i in issues if i.code == "PLACEHOLDER"]


def test_skipped_rule_is_silent_for_its_kind(wiki):
    # the kind comes from the author, not the path: a human page among the chats still gets every rule
    wiki.write({
        "wiki-schema.toml": schema_text(wiki) + '[kinds.chat]\nskip_rules = ["PLACEHOLDER"]\n',
        "chats/x.md": CHAT + "# X\n\nport <wan-port>\n",
        "chats/z.md": FACT + "# Z\n\n<z>\n",
        "pages/y.md": FACT + "# Y\n\n<x>\n",
    })
    assert placeholders(validate_repo(wiki.work, today=TODAY)) == ["chats/z.md", "homelab/host.md", "pages/y.md"]


def test_pages_age_by_default_except_chat_files(wiki):
    # max_age_days defaults to 365; Spine's schema exempts chat files (records that never change), not topic pages
    links = "".join(f"- [{n}]({n}.md)\n" for n in ("chat", "topic", "human", "fresh"))
    old = "updated: 2025-10-04\n---\n"
    wiki.write({
        "wiki-schema.toml": schema_text(wiki) + '[kinds.chat]\nskip_rules = ["PLACEHOLDER", "FRESH"]\n',
        "notes/README.md": "# Notes\n\n" + links,
        "notes/chat.md": "---\nauthor: spine:ada\n" + old + "# Chat\n",
        "notes/topic.md": "---\nauthor: spine\n" + old + "# Topic\n",
        "notes/human.md": "---\nauthor: Ada\n" + old + "# Human\n",
        "notes/fresh.md": "---\nauthor: Ada\nupdated: 2025-10-05\n---\n# Fresh\n",  # exactly 365 days
    })
    issues = [(i.path, i.code) for i in validate_repo(wiki.work, today=TODAY) if i.path.startswith("notes/")]
    assert issues == [("notes/human.md", "FRESH"), ("notes/topic.md", "FRESH")]


def test_index_pages_ignore_skip_rules(wiki):
    # an index page gets the index rules only, whoever wrote it
    readme = CHAT + "# Wiki <x>\n\n- [Ports](homelab/ports.md)\n- [Garden](garden/README.md)\n"
    schema = schema_text(wiki) + '[kinds.chat]\nskip_rules = ["PLACEHOLDER"]\n'
    wiki.write({"wiki-schema.toml": schema, "README.md": readme})
    assert placeholders(validate_repo(wiki.work, today=TODAY)) == ["README.md", "homelab/host.md"]


def test_pages_follow_their_template(wiki, monkeypatch):
    reads = []
    real = validate.load_template
    monkeypatch.setattr(validate, "load_template", lambda root, name: reads.append(name) or real(root, name))
    links = "".join(f"- [{n}]({n}.md)\n" for n in ("rosmarin", "salbei", "thymian"))
    wiki.write({
        "garden/README.md": "# Garden\n\n- [Lavendel](lavendel.md)\n" + links,
        "garden/rosmarin.md": with_template("plant") + "# Rosmarin\n\n## Facts\n- **Licht**: hell\n",
        "garden/salbei.md": with_template("plant") + "# Salbei\n\n## Pflege\nGießen.\n",
        "garden/thymian.md": with_template("kraut") + "# Thymian\n",
    })
    issues = [(i.path, i.code, i.message) for i in validate_repo(wiki.work, today=TODAY)]
    assert [i for i in issues if i[0].startswith("garden/")] == [
        ("garden/rosmarin.md", "KEYS", "fact 'Lage' missing"),
        ("garden/salbei.md", "SECTION", "section '## Facts' missing"),
        ("garden/salbei.md", "KEYS", "fact 'Lage' missing"),
        ("garden/thymian.md", "TEMPLATE", "template kraut not found in _templates/"),
    ]
    assert sorted(reads) == ["kraut", "plant"]  # each template once per check


def test_link_check_uses_the_wiki_anchor_rule(wiki):
    links = "[gitlab](#fragen--antworten) [forgejo](#fragen-antworten) [host](host.md)"
    page = FACT + f"# Ports\n\n## Fragen & Antworten\n\n{links}\n"
    wiki.write({"wiki-schema.toml": 'anchors = "gitlab"\n' + schema_text(wiki), "homelab/ports.md": page})
    issues = [i for i in validate_repo(wiki.work, today=TODAY) if i.code == "LINK"]
    assert [i.message for i in issues] == ["anchor #fragen-antworten not found in homelab/ports.md"]


def test_issues_are_sorted_by_path_severity_and_line(wiki):
    wiki.write({"garden/lavendel.md": "---\ntemplate: plant\n---\n# Lavendel\n\n[x](gone.md)\n"})
    wiki.write({"garden/README.md": "no title\n- [L](lavendel.md)\n"})
    assert [(i.path, i.code, i.severity) for i in validate_repo(wiki.work, today=TODAY)] == [
        ("garden/README.md", "TITLE", "error"),
        ("garden/lavendel.md", "FM", "error"),
        ("garden/lavendel.md", "SECTION", "error"),
        ("garden/lavendel.md", "LINK", "error"),
        ("garden/lavendel.md", "KEYS", "warning"),
        ("homelab/host.md", "INDEX", "warning"),
        ("homelab/host.md", "PLACEHOLDER", "warning"),
    ]


def test_link_fix_hint_comes_from_the_rename_history(wiki):
    wiki.commit("init")
    wiki.git("mv", "homelab/host.md", "homelab/server.md")
    wiki.commit("rename")
    issues = [i for i in validate_repo(wiki.work, today=TODAY) if i.code == "LINK"]
    assert [(i.path, i.message, i.fix) for i in issues] == [
        ("homelab/ports.md", "link target missing: host.md", "moved to server.md"),
    ]


def test_link_targets_must_match_the_case_exactly(wiki):
    # macOS finds homelab/Host.md for homelab/host.md; Forgejo (case-sensitive) does not
    page = FACT + "# Ports\n\n[h](Host.md) [g](../garden/)\n"
    wiki.write({"homelab/ports.md": page})
    issues = [i for i in validate_repo(wiki.work, today=TODAY) if i.code == "LINK"]
    assert [(i.path, i.message) for i in issues] == [("homelab/ports.md", "link target missing: Host.md")]


def test_without_git_there_are_no_hints(wiki):
    wiki.commit("init")
    wiki.git("mv", "homelab/host.md", "homelab/server.md")
    wiki.commit("rename")
    remove_tree(wiki.work / ".git")
    issues = [i for i in validate_repo(wiki.work, today=TODAY) if i.code == "LINK"]
    assert [(i.path, i.fix) for i in issues] == [("homelab/ports.md", None)]


def test_changed_since_checks_changed_pages_and_their_linkers(wiki):
    wiki.write({"garden/lavendel.md": "# Lavendel\n"})  # broken, but unchanged later
    wiki.write({"HEAD": "x\n"})  # a file named like a revision must not turn revisions into pathspecs
    base = wiki.commit("init")
    wiki.write({"homelab/host.md": "# Host\n\n[x](gone.md)\n"})
    wiki.commit("edit host")
    assert found(validate_repo(wiki.work, changed_since=base, today=TODAY)) == [
        ("homelab/host.md", "FM"),
        ("homelab/host.md", "LINK"),
        ("homelab/host.md", "INDEX"),
    ]  # ports.md (links host.md) was checked too and is fine


def test_changed_since_sees_deleted_targets(wiki):
    base = wiki.commit("init")
    wiki.git("rm", "-q", "garden/lavendel.md")
    wiki.commit("delete")
    assert found(validate_repo(wiki.work, changed_since=base, today=TODAY)) == [("garden/README.md", "LINK")]


def test_changed_since_sees_renamed_targets(wiki):
    base = wiki.commit("init")
    wiki.git("mv", "garden/lavendel.md", "garden/lavendel-alt.md")
    wiki.commit("rename")
    issues = validate_repo(wiki.work, changed_since=base, today=TODAY)
    assert [(i.path, i.code, i.fix) for i in issues] == [
        ("garden/README.md", "LINK", "moved to lavendel-alt.md"),
        ("garden/lavendel-alt.md", "INDEX", "link it from INDEX.md or its folder's README.md"),
    ]


def test_changed_template_rechecks_its_pages(wiki):
    base = wiki.commit("init")
    wiki.write({"_templates/plant.md": "# <Pflanze>\n\n## Facts\n- **Lage**: <sonnig>\n- **Wasser**: <viel>\n"})
    wiki.commit("template")
    assert found(validate_repo(wiki.work, changed_since=base, today=TODAY)) == [("garden/lavendel.md", "KEYS")]


def test_changed_schema_rechecks_every_page(wiki):
    base = wiki.commit("init")
    wiki.write({"wiki-schema.toml": (wiki.work / "wiki-schema.toml").read_text() + "\n# tweak\n"})
    wiki.commit("schema")
    full = validate_repo(wiki.work, today=TODAY)
    assert full and validate_repo(wiki.work, changed_since=base, today=TODAY) == full


@pytest.mark.parametrize("since", ["no-such-commit", "--output=/tmp/x"])
def test_changed_since_rejects_bad_revisions(wiki, since):
    wiki.commit("init")
    with pytest.raises(ValidateError):
        validate_repo(wiki.work, changed_since=since)


def test_changed_since_never_uses_an_enclosing_repository(wiki):
    wiki.write({"sub/wiki-schema.toml": (wiki.work / "wiki-schema.toml").read_text()})
    wiki.commit("init")  # the wiki in sub/ is a folder of this repository, not a clone of its own
    with pytest.raises(ValidateError, match="needs a git repository"):
        validate_repo(wiki.work / "sub", changed_since="HEAD")


ISSUES = [
    Issue("INDEX", "warning", "a.md", 1, "not linked from any README.md or INDEX.md", "link it"),
    Issue("FRESH", "info", "a.md", 1, "updated 2024-01-01 is older than 365 days"),
    Issue("LINK", "error", "b.md", 3, "link target missing: x.md", "moved to y.md"),
]


def test_format_markdown_puts_errors_first():
    text = format_markdown(ISSUES)
    assert text.startswith("# Wiki validation\n\n1 errors, 1 warnings, 1 infos\n")
    assert text.index("## b.md") < text.index("## a.md")
    assert "- **error** `LINK` line 3: link target missing: x.md — fix: moved to y.md" in text
    assert "- **info** `FRESH` line 1: updated 2024-01-01 is older than 365 days\n" in text
    assert format_markdown([]).startswith("# Wiki validation\n\n0 errors, 0 warnings, 0 infos")


def test_format_json_is_a_list_of_issue_dicts():
    data = json.loads(format_json(ISSUES))
    assert data[2] == {
        "code": "LINK",
        "severity": "error",
        "path": "b.md",
        "line": 3,
        "message": "link target missing: x.md",
        "fix": "moved to y.md",
    }
