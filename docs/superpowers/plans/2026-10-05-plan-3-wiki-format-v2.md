# knowledge-proxy Plan 3: Wiki-Format v2, Validator, Migration

> **Umgesetzt 2026-10-07:** Was der Code anders macht als der Plan-Text, steht am Ende unter „Abweichungen nach Review“.

> **Stand 2026-10-06:** Vor der Umsetzung den Abschnitt „Unabhängiges Review und beschlossene Kürzungen“ in `2026-10-05-plan-1-handoff.md` lesen: Er streicht Teile dieses Plans (als Abweichungen mit Review umsetzen); die Testzahlen stimmen deshalb nicht mehr exakt.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ein Validator für das Wiki-Format v2 (`kp validate`, Front Matter per JSON Schema, Regeln base 1), `review_overdue` in der Wiki-Quelle und ein einmaliges, separates Migrationsskript, das den Facts-Wiki-Klon auf einen Branch mit einem Commit umstellt.

**Architecture:** `sources/wiki/schema/` ist ein kleines Paket aus drei Dateien: `model.py` liest `wiki-schema.toml` (Pydantic-`StrictModel`, JSON-Schema-Prüfung der Fragmente), `rules.py` enthält je Regelcode eine Funktion `check_<code>(page, repo) -> list[Issue]`, `validate.py` lädt Schema und Seiten (mit `load_pages` aus Plan 2), wählt bei `--changed-since` die betroffenen Seiten und formatiert die Berichte. Die Wiki-Quelle berechnet daraus beim Indexaufbau `review_overdue`. `scripts/migrate_wiki_v2.py` liegt außerhalb des Pakets, nutzt Parser und Validator und schreibt nur per `git` mit der Identität des Users. Spec: `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md` §10.

**Tech Stack:** Python 3.13, uv, `jsonschema` (4.26, Draft 2020-12), PyYAML (über Plan 2), git, pytest.

**Voraussetzung:** Plan 2 (Wiki-Quelle) ist umgesetzt. Plan 3 nutzt daraus unverändert `knowledge_proxy.sources.wiki.page` (`Page`, `Section`, `parse_page`, `DATE`), `.repo` (`git_env`, `GIT_BASE_ARGS`, `RENAME_LOG_ARGS`, `parse_renames`, `follow_rename`), `.pages` (`is_ignored`, `load_pages`) und in Task 6 `WikiSource`/`WikiTools` sowie die Test-Fixture `remote` aus `tests/sources/wiki/conftest.py`.

**Teil einer Serie:** Plan 1 (Core, Hindsight, Deployment) und Plan 2 (Wiki-Quelle mit hybrider Suche) sind die Grundlage. Plan 3 schließt v1 ab (§3).

**Verifizierte Fakten (Prototyp auf einer Kopie des finalen Plan-2-Prototyps mit 319 Tests, inkl. `"-c", "http.followRedirects=false"` in `GIT_BASE_ARGS`; echte Daten nur auf einer Kopie des Facts-Klons):**
- `jsonschema` 4.26.0 steht bereits im `uv.lock` (über das MCP-SDK); `uv lock` nach dem Eintrag in `pyproject.toml` ändert nur die Abhängigkeitsliste von `knowledge-proxy`.
- `Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)` prüft `format: date` wirklich: `2026-13-03`, `20260603` und `YYYY-MM-DD` sind Fehler, `2026-06-03` nicht. `iter_errors` liefert alle Verstöße einer Seite; `error.json_path` ist z. B. `$.updated`, `error.validator` der Schlüsselwortname. Fehler aus `allOf`-Zweigen kommen direkt heraus (`validator == "additionalProperties"` bleibt erkennbar). `check_schema` wirft `jsonschema.exceptions.SchemaError` bei ungültigem Schema.
- Der YAML-Loader aus Plan 2 lässt `updated: 2026-06-03` als String; ein Test sichert das (§17).
- `PurePosixPath.full_match`: `**` überspannt null oder mehr Segmente (`**/_*.md` trifft `_template.md` und `kitchen/_recipe_template.md`); `**` innerhalb eines Segments wirkt wie `*`.
- macOS (APFS) findet `Host.md` auch für eine Datei `host.md`, Forgejo nicht. `LINK` prüft deshalb gegen die einmal pro Lauf per `os.walk` gesammelte Menge aller Datei- und Ordnerpfade (ohne `.git`); mit einem Vergleich ohne Groß-/Kleinschreibung schlagen `test_links` und `test_link_targets_must_match_the_case_exactly` fehl.
- `git diff --name-only <sha> HEAD` meldet bei einer Umbenennung nur den neuen Pfad; mit `--no-renames` kommen alter und neuer Pfad (Test `test_changed_since_sees_renamed_targets` schlägt ohne die Option fehl). `git log -1 --format=%cs -- <pfad>` liefert das Commit-Datum als `YYYY-MM-DD`.
- Migration auf einer Kopie des echten Klons (Branch `main`, 77 `.md`): 65 Seiten bekommen Front Matter (63 Seiten + 2 Templates), 20 Dateien werden umbenannt, in 6 Dateien werden Links angepasst, 3 Seiten werden `draft` (`homelab/host.md`, `network.md`, `services.md`: Platzhalterdatum, `updated` = letzter Commit 2026-06-25), `wiki-schema.toml` kommt dazu. Ein Commit; git erkennt alle 20 Umbenennungen in diesem Commit (Ähnlichkeit 85–98 %), damit finden `facts_wiki_read` (§9.5) und die `LINK`-Hinweise alte Pfade. Byte-Vergleich aller 71 geänderten Dateien: nur Front Matter hinzu, die `Last updated`-Zeile samt folgender Leerzeile weg, Linkziele umgeschrieben; kein abschließender Zeilenumbruch kam hinzu oder fiel weg (viele Rezepte haben keinen).
- `kp validate` auf diesem Stand: Exit 1 mit 4 Fehlern, 30 Warnungen, 0 Hinweisen (Liste unten). `kp validate --changed-since HEAD` → `0 errors`, Exit 0.
- `scripts/` landet weder im Wheel (`packages = ["src/knowledge_proxy"]`) noch im Image (`.dockerignore` ist eine Allowlist).
- Plan 3 bringt 57 Tests dazu, alle grün (319 → 376; mit dem Rerank-Nachtrag in Plan 2 321 → 378; mit Plan 1b (27 Tests, läuft vor Plan 2) und nachgezählt 349 → 406, siehe Plan 2, Nachtrag 2026-10-06; mit den Review-Fixes von Plan 1b 351 → 408). Die Zwischenstände sind ebenfalls geprüft: nach Task 2 laufen `test_model.py` und `test_rules.py` mit 20 Tests, vor dem Code von Task 6 ist `test_review_overdue.py` rot (2 failed, 1 passed), nach Task 7 laufen 4 Skript-Tests.

## Abweichungen von der Spec

- **Abschnittsnamen** (§10.2): Verglichen wird ohne Groß-/Kleinschreibung, ohne abschließenden Doppelpunkt **und ohne abschließende Klammer**: `## Zutaten (3 Personen):` erfüllt `Zutaten`, `## Zubereitung (ausführlich):` erfüllt `Zubereitung`. Die echten Rezepte nutzen diese Form.
- **Indexseiten** (§10.1, §10.3): Jede `README.md` ist eine Indexseite (SCHEMA.md: „Index = `README.md` at every level“). Für sie gelten nur `TITLE`, `LINK` und `PLACEHOLDER`; Front Matter ist nicht nötig. Nur sie zählen als Linkquelle für `INDEX`.
- **Spezifischster Glob** (§10.2): meiste feste Zeichen (alles außer `*?[]`), bei Gleichstand der längere Glob, dann der alphabetisch erste Typname.
- **`FM_UNKNOWN`**: ein Issue pro `additionalProperties`-Verstoß (die Meldung von jsonschema nennt die Felder). Typ-Fragmente kommen per `allOf` dazu und können das Basisschema nur verschärfen: Ein Feld, das `[frontmatter.properties]` nicht kennt, bleibt auch mit Fragment unbekannt (JSON-Schema-Semantik). Neue Felder gehören in die Basis.
- **`PLACEHOLDER`**: außer `YYYY-MM-DD` und `<…>` auch das Wort `TODO` (Großschreibung, ganzes Wort; `ToDo` nicht), jeweils außerhalb von Code-Fences und Inline-Code. `<…>` ohne Autolinks (`<https://…>`), HTML-Kommentare und Mail-Autolinks.
- **`LINK`**: Ziele werden URL-dekodiert (`%C3%A4`), relativ zum Ordner der Seite aufgelöst, `/x.md` relativ zum Repo-Root; ein Ziel außerhalb des Repos ist ein Fehler; `http(s):`, `mailto:` und andere Schemata werden übersprungen. Anker werden nur in `.md`-Seiten geprüft (Slugs wie Forgejo/GitHub, Wiederholungen bekommen `-1`, `-2`). Links in ignorierte Dateien werden wie jede Datei geprüft. Die Existenz wird exakt geprüft (Schreibweise wie im Repo, wie bei Forgejo): gegen die einmal pro Lauf gesammelte Menge aller Datei- und Ordnerpfade ohne `.git`, also auch unter macOS, dessen Dateisystem Groß-/Kleinschreibung ignoriert.
- **`--changed-since`** (§10.4): `git diff --name-only --no-renames <sha> HEAD`; Änderungen im Arbeitsbaum zählen nicht. Eine geänderte `wiki-schema.toml` prüft alle Seiten. Revisionen mit führendem `-` werden abgelehnt (keine Option-Injection).
- **`review_overdue`** (§5): nur `true`, sonst fehlt das Feld (§5 zeigt auch `false`); nur bei `search` und `read`. Berechnet beim Indexaufbau pro HEAD; eine unbrauchbare `wiki-schema.toml` ergibt eine Log-Warnung pro HEAD und kein `review_overdue`.
- **`wiki-schema.toml` des Facts-Wikis** (Beispiel §10.2, gegen den echten Klon abgestimmt): `ignore = ["skill/**", "**/_*.md", "SCHEMA.md"]` (`**/_*.md` erfasst auch `_template.md`); `fact` ohne Pflichtabschnitt (die Homelab-Seiten sind Tabellen, nicht `## Facts`); `plant.keys = ["Lateinisch", "Lage"]` (`Boden` steht nur auf 5 von 31 Pflanzenseiten und erzeugte 26 Warnungen ohne Nutzen); `recipe.max_age_days = 3650` (Rezepte veralten nicht, `review_overdue` wäre dort Rauschen).
- **Migration** (§10.5): Seiten mit vorhandenem Front Matter bleiben unverändert; die Templates bekommen `updated: YYYY-MM-DD`, damit neue Seiten v2 beginnen; das Skript bricht vor jeder Änderung ab bei schmutzigem Arbeitsbaum, vorhandenem Branch `migrate-wiki-v2` oder Namenskollision; es endet mit Exit 0, auch wenn der Validator danach Fehler meldet (sie sind die Review-Liste des PRs).
- **Fehler**: `ValidateError` (fehlende oder ungültige `wiki-schema.toml`, gescheitertes `git diff`); `kp validate` schreibt `validate: …` nach stderr, Exit 1.
- **Budget** (§19): Validator ~365 nicht-leere Zeilen inkl. Imports und Docstrings statt ~240 (Linkauflösung mit exakter Schreibweise, Ankern und Rename-Hinweisen, `--changed-since`, zwei Berichtsformate); Migrationsskript ~170 statt ~120 (byte-genaue Umformung, Kollisions- und Zustandsprüfung, Trockenlauf).

## Erwartete Befunde nach der Migration (für das PR-Review)

`kp validate` auf dem migrierten Facts-Wiki (Kopie, Stand 2026-10-05): **4 Fehler, 30 Warnungen, 0 Hinweise.**

| Seite | Code | Befund | Vorschlag |
|---|---|---|---|
| `garden/README.md` (Zeile 56) | `LINK` | `[…](SCHEMA.md)` zeigt auf `garden/SCHEMA.md`, die es nicht gibt | `../SCHEMA.md` |
| `kitchen/desserts/veganer-kuchen.md` | `SECTION` | `## Zubereitung` fehlt (es gibt `Zutaten` und `Hinweis`) | Zubereitung ergänzen |
| `kitchen/mains/eierpfannkuchen.md` | `SECTION` | `## Zutaten` fehlt: die Überschrift lautet `## Zutaten für 2 Personen:` | `## Zutaten (2 Personen):` |
| `kitchen/weizensauerteig.md` | `SECTION` | `## Zubereitung` fehlt (`Zutaten`, `Auffrischung`, `Rezept-Grundlagen`) | `## Auffrischung:` → `## Zubereitung:`; oder als Faktenseite: `"kitchen/weizensauerteig.md"` in `[types.fact].paths` und `type: fact` |

Warnungen: 16× `KEYS` (12 Pflanzenseiten ohne `Lateinisch`, darunter die sechs Apfelbäume; 4 ohne `Lage`: beide Bambusse, beide Hibiscus), 3× `INDEX` (`homelab/host.md`, `network.md`, `services.md`: die Root-`README.md` verlinkt nur `ports.md`), 10× `PLACEHOLDER` `TODO` (dieselben drei Draft-Seiten), 1× `PLACEHOLDER` `<query>` in `homelab/ports.md` (ein URL-Muster in einer Tabelle; in Backticks gesetzt verschwindet die Warnung).

---

## Dateistruktur nach Plan 3

```
pyproject.toml, uv.lock                      + jsonschema>=4.23
src/knowledge_proxy/
  cli.py                                     + kp validate <repo> [--changed-since SHA] [--format md|json]
  sources/wiki/
    __init__.py                              WikiSource: review_overdue pro HEAD (Task 6)
    capabilities.py                          WikiTools.overdue, Meta review_overdue (Task 6)
    schema/
      __init__.py                            Re-Exporte
      model.py                               SCHEMA_FILE, ValidateError, TypeRule, WikiSchema (type_for, max_age, frontmatter_schema), load_schema
      rules.py                               Issue, Repo, link_target, slugs, section_key, overdue, check_<code>, PAGE_RULES, INDEX_RULES
      validate.py                            validate_repo, overdue_pages, format_markdown, format_json
scripts/
  migrate_wiki_v2.py                         einmalig, nicht im Paket
  facts-wiki-schema.toml                     wiki-schema.toml des Facts-Wikis (das Skript legt sie im Klon an)
tests/
  test_cli.py                                + kp validate
  sources/wiki/test_review_overdue.py
  sources/wiki/schema/conftest.py, test_model.py, test_rules.py, test_validate.py
  scripts/test_migrate_wiki_v2.py
README.md, src/knowledge_proxy/sources/wiki/README.md, Spec §4/§10.2   Doku (Task 9)
```

`Issue` lebt in `rules.py` (dort entstehen die Issues; `validate.py` importiert `rules.py`, nicht umgekehrt) und wird über `knowledge_proxy.sources.wiki.schema` exportiert.

Alle Befehle laufen im Repo-Root `/Users/me/PycharmProjects/knowledge-proxy`.

---

### Task 1: Abhängigkeit und `wiki-schema.toml`-Modell

**Files:**
- Modify: `pyproject.toml`, `uv.lock`
- Create: `src/knowledge_proxy/sources/wiki/schema/__init__.py`, `src/knowledge_proxy/sources/wiki/schema/model.py`
- Test: `tests/sources/wiki/schema/test_model.py`

- [ ] **Step 1: Den fehlschlagenden Test schreiben**

`tests/sources/wiki/schema/test_model.py`:
```python
import pytest

from knowledge_proxy.sources.wiki.schema.model import ValidateError, load_schema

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
    text = 'base = 1\n[types.b]\npaths = ["k/*.md"]\n[types.c]\npaths = ["k/*.md"]\n'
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
        ("base = \n", "wiki-schema.toml"),
    ],
)
def test_invalid_schemas_are_rejected(tmp_path, text, message):
    with pytest.raises(ValidateError, match=message):
        load_schema(write(tmp_path, text))


def test_missing_schema_file(tmp_path):
    with pytest.raises(ValidateError, match="wiki-schema.toml not found"):
        load_schema(tmp_path / "wiki-schema.toml")
```

- [ ] **Step 2: Test laufen lassen, er muss scheitern**

Run: `uv run pytest tests/sources/wiki/schema/test_model.py -q`
Expected: FAIL mit `ModuleNotFoundError: No module named 'knowledge_proxy.sources.wiki.schema'`

- [ ] **Step 3: Abhängigkeit deklarieren**

In `pyproject.toml` unter `dependencies` alphabetisch einfügen (nach `httpx2`, vor `pydantic`):
```toml
    "jsonschema>=4.23",
```
Run: `uv lock`
Expected: keine neuen Pakete; `git diff uv.lock` zeigt nur `jsonschema` in der Abhängigkeitsliste von `knowledge-proxy` (Version 4.26.0 steht schon im Lock).

- [ ] **Step 4: Implementierung**

`src/knowledge_proxy/sources/wiki/schema/__init__.py` (die Re-Exporte kommen in Task 4):
```python
"""Wiki format v2: the wiki-schema.toml model, the base rules and the validator (spec §10)."""
```

`src/knowledge_proxy/sources/wiki/schema/model.py`:
```python
"""wiki-schema.toml: base rule set, ignore globs, front matter JSON Schema and page types."""

from __future__ import annotations

import tomllib
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from pydantic import Field, ValidationError

from knowledge_proxy.core.config import StrictModel

SCHEMA_FILE = "wiki-schema.toml"


class ValidateError(ValueError):
    """The repository cannot be validated: wiki-schema.toml is missing or invalid, or git failed."""


class TypeRule(StrictModel):
    paths: list[str] = Field(min_length=1)  # globs (PurePosixPath.full_match)
    sections: list[str] = []  # required H2 sections
    keys: list[str] = []  # expected "- **Key**: Value" facts
    max_age_days: int | None = Field(None, ge=1)  # overrides the top-level value
    frontmatter: dict[str, Any] | None = None  # JSON Schema fragment, combined with [frontmatter] via allOf


class WikiSchema(StrictModel):
    base: Literal[1]  # version of the base rules; only 1 exists
    ignore: list[str] = []  # globs: neither validated nor link sources
    max_age_days: int | None = Field(None, ge=1)
    frontmatter: dict[str, Any] = {}  # JSON Schema (Draft 2020-12) for every page
    types: dict[str, TypeRule] = {}

    def type_for(self, path: str) -> str | None:
        """The type with the most specific matching glob: most literal characters, then the longer glob."""
        pure = PurePosixPath(path)
        ranked = sorted(
            (-sum(c not in "*?[]" for c in glob), -len(glob), name)
            for name, rule in self.types.items()
            for glob in rule.paths
            if pure.full_match(glob)
        )
        return ranked[0][2] if ranked else None

    def max_age(self, type_name: str | None) -> int | None:
        rule = self.types.get(type_name) if type_name else None
        return rule.max_age_days if rule and rule.max_age_days else self.max_age_days

    def frontmatter_schema(self, type_name: str | None) -> dict[str, Any]:
        rule = self.types.get(type_name) if type_name else None
        if rule and rule.frontmatter:
            return {"allOf": [self.frontmatter, rule.frontmatter]}
        return self.frontmatter


def load_schema(path: Path) -> WikiSchema:
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValidateError(f"{path.name} not found in {path.parent}") from None
    except OSError as exc:
        raise ValidateError(f"cannot read {path}: {exc.strerror}") from None
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ValidateError(f"{path}: {exc}") from None
    try:
        schema = WikiSchema.model_validate(raw)
        for fragment in [schema.frontmatter, *(t.frontmatter for t in schema.types.values() if t.frontmatter)]:
            Draft202012Validator.check_schema(fragment)
    except ValidationError as exc:
        raise ValidateError(f"{path}: {exc}") from None
    except SchemaError as exc:
        raise ValidateError(f"{path}: invalid JSON Schema: {exc.message}") from None
    return schema
```

- [ ] **Step 5: Test laufen lassen**

Run: `uv run pytest tests/sources/wiki/schema/test_model.py -q`
Expected: `11 passed`

- [ ] **Step 6: Commit**

```bash
git add pyproject.toml uv.lock src/knowledge_proxy/sources/wiki/schema tests/sources/wiki/schema/test_model.py
git commit -m "feat(wiki): wiki-schema.toml model with page types and front matter schema" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Regeln `FM`, `FM_UNKNOWN`, `TITLE`, `SECTION`, `KEYS`

**Files:**
- Create: `src/knowledge_proxy/sources/wiki/schema/rules.py`
- Test: `tests/sources/wiki/schema/test_rules.py`

Jede Regel ist eine Funktion `check_<code>(page, repo) -> list[Issue]`. `Repo` bündelt, was Regeln außer der Seite brauchen; die Felder `files`, `renames` und `indexed` nutzt erst Task 3.

- [ ] **Step 1: Den fehlschlagenden Test schreiben**

`tests/sources/wiki/schema/test_rules.py`:
```python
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
    assert [i.message for i in issues] == ["$: 'tags' is a required property"]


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
```

- [ ] **Step 2: Test laufen lassen, er muss scheitern**

Run: `uv run pytest tests/sources/wiki/schema/test_rules.py -q`
Expected: FAIL mit `ModuleNotFoundError: No module named 'knowledge_proxy.sources.wiki.schema.rules'`

- [ ] **Step 3: Implementierung**

`src/knowledge_proxy/sources/wiki/schema/rules.py`:
```python
"""Base rules (base = 1, spec §10.3): one function per code, each returns a list of Issues."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Literal

from jsonschema import Draft202012Validator

from knowledge_proxy.sources.wiki.page import Page, Section
from knowledge_proxy.sources.wiki.schema.model import TypeRule, WikiSchema

Severity = Literal["error", "warning", "info"]


@dataclass(frozen=True)
class Issue:
    code: str
    severity: Severity
    path: str
    line: int
    message: str
    fix: str | None = None


@dataclass(frozen=True)
class Repo:
    """What the rules need besides the page itself."""

    schema: WikiSchema
    pages: dict[str, Page]  # every *.md of the repo, ignored ones included (anchor targets)
    files: set[str]  # every file and folder path, spelled exactly as on disk (Forgejo is case-sensitive)
    renames: dict[str, str]  # old -> new path from the git history (empty without git)
    indexed: set[str]  # paths linked from a README.md
    today: date


def section_key(heading: str) -> str:
    """Tolerant section name: case-insensitive, without a trailing ':' and a trailing '(…)'."""
    text = re.sub(r"\s*\([^()]*\)$", "", heading.strip().rstrip(":").rstrip())
    return text.rstrip(":").strip().casefold()


def _rule(page: Page, repo: Repo) -> TypeRule | None:
    name = repo.schema.type_for(page.path)
    return repo.schema.types[name] if name else None


def check_fm(page: Page, repo: Repo) -> list[Issue]:
    def issue(message: str, fix: str | None = None, code: str = "FM", severity: Severity = "error") -> Issue:
        return Issue(code, severity, page.path, 1, message, fix)

    if not page.has_frontmatter:
        return [issue("front matter missing", "start the file with a --- block (type, updated)")]
    if page.frontmatter_error:
        return [issue(page.frontmatter_error, "fix the YAML between the --- lines")]
    type_name = repo.schema.type_for(page.path)
    schema = repo.schema.frontmatter_schema(type_name)
    validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
    issues = []
    for error in sorted(validator.iter_errors(page.frontmatter), key=lambda e: (e.json_path, e.message)):
        if error.validator == "additionalProperties":  # typo or unknown field
            issues.append(issue(error.message, "check the spelling or remove the field", "FM_UNKNOWN", "warning"))
        else:
            issues.append(issue(f"{error.json_path}: {error.message}"))
    if type_name and page.type and page.type != type_name:
        message = f"type {page.type!r} does not match the path (expected {type_name!r})"
        issues.append(issue(message, f"set type: {type_name}"))
    return issues


def check_title(page: Page, repo: Repo) -> list[Issue]:
    h1 = [h for h in page.headings if h.level == 1]
    if len(h1) != 1:
        line = h1[1].line if h1 else page.body_line
        message = f"expected exactly one H1, found {len(h1)}"
        return [Issue("TITLE", "error", page.path, line, message, "keep one '# Title'")]
    if page.headings[0].level != 1:
        line = page.headings[0].line
        return [Issue("TITLE", "error", page.path, line, "the H1 is not the first heading", "move '# Title' up")]
    return []


def check_section(page: Page, repo: Repo) -> list[Issue]:
    rule = _rule(page, repo)
    found: dict[str, list[Section]] = {}
    for section in page.sections:
        if section.heading:
            found.setdefault(section_key(section.heading), []).append(section)
    issues = []
    for name in rule.sections if rule else []:
        matches = found.get(section_key(name))
        if not matches:
            message, fix = f"section '## {name}' missing", f"add '## {name}'"
            issues.append(Issue("SECTION", "error", page.path, page.body_line, message, fix))
        elif not any(s.text for s in matches):
            message = f"section '## {name}' is empty"
            issues.append(Issue("SECTION", "warning", page.path, matches[0].line, message, "fill it in"))
    return issues


def check_keys(page: Page, repo: Repo) -> list[Issue]:
    rule = _rule(page, repo)
    have = {key.casefold() for key in page.facts}
    return [
        Issue("KEYS", "warning", page.path, page.body_line, f"fact '{key}' missing", f"add '- **{key}**: …'")
        for key in (rule.keys if rule else [])
        if key.casefold() not in have
    ]
```

- [ ] **Step 4: Test laufen lassen**

Run: `uv run pytest tests/sources/wiki/schema/test_rules.py -q`
Expected: `9 passed`

- [ ] **Step 5: Commit**

```bash
git add src/knowledge_proxy/sources/wiki/schema/rules.py tests/sources/wiki/schema/test_rules.py
git commit -m "feat(wiki): validator rules FM, FM_UNKNOWN, TITLE, SECTION, KEYS" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Regeln `LINK`, `INDEX`, `FRESH`, `NAME`, `PLACEHOLDER`

**Files:**
- Modify: `src/knowledge_proxy/sources/wiki/schema/rules.py`
- Test: `tests/sources/wiki/schema/test_rules.py`

- [ ] **Step 1: Die fehlschlagenden Tests ergänzen**

In `tests/sources/wiki/schema/test_rules.py` den Import `from knowledge_proxy.sources.wiki.schema.rules import (…)` ersetzen durch:
```python
from knowledge_proxy.sources.wiki.schema.rules import (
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
    link_target,
    overdue,
    section_key,
    slugs,
)
```

Ans Ende der Datei anhängen:
````python
def test_link_targets_resolve_relative_to_the_page():
    assert link_target("garden/README.md", "lavendel.md") == ("garden/lavendel.md", "")
    assert link_target("garden/README.md", "../SCHEMA.md#links") == ("SCHEMA.md", "links")
    assert link_target("garden/a.md", "apfelbaum-goldparm%C3%A4ne.md") == ("garden/apfelbaum-goldparmäne.md", "")
    assert link_target("garden/a.md", "#facts") == ("garden/a.md", "facts")
    assert link_target("garden/a.md", "/homelab/ports.md") == ("homelab/ports.md", "")
    assert link_target("a.md", "../../x.md") == ("../../x.md", "")
    assert link_target("a.md", "https://example.org/x.md") is None
    assert link_target("a.md", "mailto:me@example.org") is None


def test_links(tmp_path):
    text = (
        "# A\n## Facts\n"
        "[ok](apfelbaum-goldparm%C3%A4ne.md) [raw](apfelbaum-goldparmäne.md#facts) [web](https://x.org/y.md)\n"
        "[ignored file](../_template.md#t) [self](#facts) [folder](../kitchen/) `[code](nope.md)`\n"
        "[gone](nope.md)\n"
        "[moved](../kitchen/old.md)\n"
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
        (6, "link target missing: ../kitchen/old.md", "moved to ../kitchen/new.md"),
        (7, "anchor #nope not found in _template.md", None),
        (8, "link leaves the repository: ../../etc/passwd", None),
        (9, "link target missing: Apfelbaum-Goldparmäne.md", None),  # wrong case: Forgejo answers 404
    ]


def test_slugs_keep_umlauts_and_number_repeats():
    p = page("a.md", "# Grüner Bambus\n## Rules · 0-1023 — Canonical\n## Zutaten (3 Personen):\n## Tipp\n## Tipp\n")
    assert slugs(p) == {"grüner-bambus", "rules--0-1023--canonical", "zutaten-3-personen", "tipp", "tipp-1"}


def test_index(tmp_path):
    r = repo(tmp_path, indexed=["garden/lavendel.md"])
    assert check_index(page("garden/lavendel.md", "# L\n"), r) == []
    assert codes(check_index(page("homelab/host.md", "# H\n"), r)) == [("INDEX", "warning")]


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
        "| ToDo | `TODO` | <https://example.org> | <!-- note --> |\n"
        "```\nTODO <key>\n```\n"
    )
    issues = check_placeholder(page("homelab/host.md", text), repo(tmp_path))
    assert [(i.line, i.message) for i in issues] == [
        (5, "template marker left: <Title>"),
        (6, "template marker left: YYYY-MM-DD"),
        (8, "template marker left: TODO"),
    ]
````

- [ ] **Step 2: Test laufen lassen, er muss scheitern**

Run: `uv run pytest tests/sources/wiki/schema/test_rules.py -q`
Expected: FAIL mit `ImportError: cannot import name 'check_fresh' from 'knowledge_proxy.sources.wiki.schema.rules'`

- [ ] **Step 3: Implementierung**

In `rules.py` den Kopf (vom Docstring bis einschließlich `Severity = Literal["error", "warning", "info"]`) ersetzen durch:
````python
"""Base rules (base = 1, spec §10.3): one function per code, each returns a list of Issues."""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass
from datetime import date
from pathlib import PurePosixPath
from typing import Literal
from urllib.parse import unquote

from jsonschema import Draft202012Validator

from knowledge_proxy.sources.wiki.page import Page, Section
from knowledge_proxy.sources.wiki.repo import follow_rename
from knowledge_proxy.sources.wiki.schema.model import TypeRule, WikiSchema

Severity = Literal["error", "warning", "info"]

_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")  # http:, https:, mailto:, …
_KEBAB = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*\.md")
_FENCE = re.compile(r"\s{0,3}(```|~~~)")
_INLINE_CODE = re.compile(r"`[^`]*`")
# YYYY-MM-DD, the word TODO, and <…> template markers (not autolinks like <https://…>, comments or e-mails)
_PLACEHOLDER = re.compile(r"YYYY-MM-DD|\bTODO\b|<(?![A-Za-z][A-Za-z0-9+.-]*:|!)[^<>@\n]+>")
````

Ans Ende von `rules.py` anhängen:
```python
def is_index(path: str) -> bool:
    return PurePosixPath(path).name == "README.md"


def link_target(page_path: str, href: str) -> tuple[str, str] | None:
    """Relative href -> (repo-relative path, anchor), both URL-decoded; None for URLs, mailto: etc.

    `#anchor` alone points to the page itself; a path starting with `../` leaves the repository.
    """
    if _SCHEME.match(href):
        return None
    raw, _, anchor = href.partition("#")
    raw = unquote(raw.partition("?")[0])
    if not raw:
        return page_path, unquote(anchor)
    base = "" if raw.startswith("/") else posixpath.dirname(page_path)
    return posixpath.normpath(posixpath.join(base, raw.lstrip("/"))), unquote(anchor)


def slugs(page: Page) -> set[str]:
    """Heading anchors as Forgejo/GitHub build them; repeated headings get -1, -2, …"""
    seen: dict[str, int] = {}
    result = set()
    for heading in page.headings:
        slug = "".join(c for c in heading.text.lower() if c.isalnum() or c in " -_").replace(" ", "-")
        count = seen.get(slug, 0)
        seen[slug] = count + 1
        result.add(f"{slug}-{count}" if count else slug)
    return result


def overdue(page: Page, schema: WikiSchema, today: date) -> bool:
    """The FRESH condition: `updated` is older than max_age_days of the page's type (or the default)."""
    max_age = schema.max_age(schema.type_for(page.path))
    if not max_age or page.updated is None:
        return False
    try:
        return (today - date.fromisoformat(page.updated)).days > max_age
    except ValueError:  # e.g. 2026-13-01; FM reports it
        return False


def check_link(page: Page, repo: Repo) -> list[Issue]:
    issues = []
    for link in page.links:
        target = link_target(page.path, link.target)
        if target is None:
            continue
        path, anchor = target
        if path == ".." or path.startswith("../"):
            issues.append(Issue("LINK", "error", page.path, link.line, f"link leaves the repository: {link.target}"))
        elif path not in repo.files:  # exact spelling: Forgejo would answer 404 for a wrong case
            moved = follow_rename(path, repo.renames, lambda p: p in repo.files)
            fix = f"moved to {posixpath.relpath(moved, posixpath.dirname(page.path) or '.')}" if moved else None
            issues.append(Issue("LINK", "error", page.path, link.line, f"link target missing: {link.target}", fix))
        elif anchor and path in repo.pages and anchor not in slugs(repo.pages[path]):
            issues.append(Issue("LINK", "error", page.path, link.line, f"anchor #{anchor} not found in {path}"))
    return issues


def check_index(page: Page, repo: Repo) -> list[Issue]:
    if page.path in repo.indexed:
        return []
    fix = "link it from its folder's README.md"
    return [Issue("INDEX", "warning", page.path, 1, "not linked from any README.md", fix)]


def check_fresh(page: Page, repo: Repo) -> list[Issue]:
    if not overdue(page, repo.schema, repo.today):
        return []
    max_age = repo.schema.max_age(repo.schema.type_for(page.path))
    message = f"updated {page.updated} is older than {max_age} days"
    return [Issue("FRESH", "info", page.path, 1, message, "review the page, then set updated to today")]


def check_name(page: Page, repo: Repo) -> list[Issue]:
    name = PurePosixPath(page.path).name
    if _KEBAB.fullmatch(name):
        return []
    message = f"file name {name!r} is not kebab-case ASCII"
    return [Issue("NAME", "warning", page.path, 1, message, "rename it (a-z, 0-9, '-') and update the links to it")]


def check_placeholder(page: Page, repo: Repo) -> list[Issue]:
    issues, in_code = [], False
    for offset, line in enumerate(page.body.split("\n")):
        if _FENCE.match(line):
            in_code = not in_code
            continue
        found = [] if in_code else _PLACEHOLDER.findall(_INLINE_CODE.sub("", line))
        if found:
            message = f"template marker left: {', '.join(dict.fromkeys(found))}"
            issues.append(Issue("PLACEHOLDER", "warning", page.path, page.body_line + offset, message, "replace it"))
    return issues


PAGE_RULES = (
    check_fm, check_title, check_section, check_keys, check_link,
    check_index, check_fresh, check_name, check_placeholder,
)
INDEX_RULES = (check_title, check_link, check_placeholder)  # README.md files are index pages
```

- [ ] **Step 4: Test laufen lassen**

Run: `uv run pytest tests/sources/wiki/schema/test_rules.py -q`
Expected: `16 passed`

- [ ] **Step 5: Commit**

```bash
git add src/knowledge_proxy/sources/wiki/schema/rules.py tests/sources/wiki/schema/test_rules.py
git commit -m "feat(wiki): validator rules LINK, INDEX, FRESH, NAME, PLACEHOLDER" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: `validate_repo`, `--changed-since` und Berichte

**Files:**
- Create: `src/knowledge_proxy/sources/wiki/schema/validate.py`, `tests/sources/wiki/schema/conftest.py`
- Modify: `src/knowledge_proxy/sources/wiki/schema/__init__.py`
- Test: `tests/sources/wiki/schema/test_validate.py`

Git-Lesebefehle laufen wie in Plan 2 isoliert (`git_env(<tmp home>)`, `GIT_BASE_ARGS`). Ohne Git-Repo gibt es keine Rename-Hinweise, aber keinen Fehler. `_files` sammelt einmal pro Lauf alle Datei- und Ordnerpfade (ohne `.git`) in der Schreibweise auf der Platte; `LINK` vergleicht exakt dagegen.

- [ ] **Step 1: Fixture und fehlschlagenden Test schreiben**

`tests/sources/wiki/schema/conftest.py`:
```python
import subprocess
from pathlib import Path

import pytest

from knowledge_proxy.sources.wiki.repo import git_env

SCHEMA = """
base = 1
ignore = ["skill/**", "_*.md"]
max_age_days = 365

[frontmatter]
type = "object"
required = ["type", "updated"]
additionalProperties = false
[frontmatter.properties]
type = { enum = ["fact", "plant"] }
updated = { type = "string", format = "date" }
status = { enum = ["draft", "stable"] }

[types.fact]
paths = ["**"]

[types.plant]
paths = ["garden/**"]
sections = ["Facts"]
keys = ["Lage"]
"""


def fm(type_="fact", updated="2026-06-03"):
    return f"---\ntype: {type_}\nupdated: {updated}\n---\n"


PAGES = {
    "wiki-schema.toml": SCHEMA,
    "README.md": "# Wiki\n\n- [Ports](homelab/ports.md)\n- [Garden](garden/README.md)\n",
    "garden/README.md": "# Garden\n\n- [Lavendel](lavendel.md)\n",
    "garden/lavendel.md": fm("plant") + "# Lavendel\n\n## Facts\n- **Lage**: sonnig\n",
    "homelab/ports.md": fm() + "# Ports\n\nSee [host](host.md).\n",
    "homelab/host.md": fm() + "# Host\n\nTODO\n",
    "skill/SKILL.md": "no title, [broken](nope.md), [host](../homelab/host.md)\n",
    "_template.md": "# <Title>\n",
}


class Wiki:
    """A wiki working tree in tmp_path with real git (isolated config, fixed identity)."""

    def __init__(self, root: Path, home: Path):
        self.root, self.home = root, home

    def git(self, *args: str) -> str:
        cmd = ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-C", str(self.root), *args]
        return subprocess.run(cmd, env=git_env(self.home), check=True, capture_output=True, text=True).stdout.strip()

    def write(self, files: dict[str, str]) -> None:
        for path, text in files.items():
            file = self.root / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text, encoding="utf-8")

    def commit(self, message: str = "change") -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")


@pytest.fixture
def wiki(tmp_path):
    (tmp_path / "home").mkdir()
    (tmp_path / "wiki").mkdir()
    w = Wiki(tmp_path / "wiki", tmp_path / "home")
    w.git("init", "-q", "-b", "main")
    w.write(PAGES)
    return w
```

`tests/sources/wiki/schema/test_validate.py`:
```python
import json
from datetime import date

import pytest

from knowledge_proxy.sources.wiki.pages import load_pages
from knowledge_proxy.sources.wiki.schema import (
    Issue,
    ValidateError,
    format_json,
    format_markdown,
    overdue_pages,
    validate_repo,
)

TODAY = date(2026, 10, 5)


def found(issues):
    return [(i.path, i.code) for i in issues]


def test_valid_wiki_reports_only_real_findings(wiki):
    # README.md needs no front matter; skill/** and _template.md are ignored; skill links do not index host.md
    assert found(validate_repo(wiki.root, today=TODAY)) == [
        ("homelab/host.md", "INDEX"),
        ("homelab/host.md", "PLACEHOLDER"),
    ]


def test_issues_are_sorted_by_path_severity_and_line(wiki):
    wiki.write({"garden/lavendel.md": "# Lavendel\n\n[x](gone.md)\n"})
    wiki.write({"garden/README.md": "no title\n- [L](lavendel.md)\n"})
    assert [(i.path, i.code, i.severity) for i in validate_repo(wiki.root, today=TODAY)] == [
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
    issues = [i for i in validate_repo(wiki.root, today=TODAY) if i.code == "LINK"]
    assert [(i.path, i.message, i.fix) for i in issues] == [
        ("homelab/ports.md", "link target missing: host.md", "moved to server.md"),
    ]


def test_link_targets_must_match_the_case_exactly(wiki):
    # macOS finds homelab/Host.md for homelab/host.md; Forgejo (case-sensitive) does not
    page = "---\ntype: fact\nupdated: 2026-06-03\n---\n# Ports\n\n[h](Host.md) [g](../garden/)\n"
    wiki.write({"homelab/ports.md": page})
    issues = [i for i in validate_repo(wiki.root, today=TODAY) if i.code == "LINK"]
    assert [(i.path, i.message) for i in issues] == [("homelab/ports.md", "link target missing: Host.md")]


def test_without_git_there_are_no_hints(wiki):
    (wiki.root / "homelab/host.md").unlink()
    issues = [i for i in validate_repo(wiki.root, today=TODAY) if i.code == "LINK"]
    assert [(i.path, i.fix) for i in issues] == [("homelab/ports.md", None)]


def test_changed_since_checks_changed_pages_and_their_linkers(wiki):
    wiki.write({"garden/lavendel.md": "# Lavendel\n"})  # broken, but unchanged later
    base = wiki.commit("init")
    wiki.write({"homelab/host.md": "# Host\n\n[x](gone.md)\n"})
    wiki.commit("edit host")
    assert found(validate_repo(wiki.root, changed_since=base, today=TODAY)) == [
        ("homelab/host.md", "FM"),
        ("homelab/host.md", "LINK"),
        ("homelab/host.md", "INDEX"),
    ]  # ports.md (links host.md) was checked too and is fine


def test_changed_since_sees_deleted_targets(wiki):
    base = wiki.commit("init")
    wiki.git("rm", "-q", "garden/lavendel.md")
    wiki.commit("delete")
    assert found(validate_repo(wiki.root, changed_since=base, today=TODAY)) == [("garden/README.md", "LINK")]


def test_changed_since_sees_renamed_targets(wiki):
    base = wiki.commit("init")
    wiki.git("mv", "garden/lavendel.md", "garden/lavendel-alt.md")
    wiki.commit("rename")
    issues = validate_repo(wiki.root, changed_since=base, today=TODAY)
    assert [(i.path, i.code, i.fix) for i in issues] == [
        ("garden/README.md", "LINK", "moved to lavendel-alt.md"),
        ("garden/lavendel-alt.md", "INDEX", "link it from its folder's README.md"),
    ]


def test_changed_schema_rechecks_every_page(wiki):
    base = wiki.commit("init")
    wiki.write({"wiki-schema.toml": (wiki.root / "wiki-schema.toml").read_text() + "\n# tweak\n"})
    wiki.commit("schema")
    assert len(validate_repo(wiki.root, changed_since=base, today=TODAY)) == 2


@pytest.mark.parametrize("since", ["no-such-commit", "--output=/tmp/x"])
def test_changed_since_rejects_bad_revisions(wiki, since):
    wiki.commit("init")
    with pytest.raises(ValidateError):
        validate_repo(wiki.root, changed_since=since)


def test_missing_schema_is_an_error(tmp_path):
    with pytest.raises(ValidateError, match="wiki-schema.toml not found"):
        validate_repo(tmp_path)


def test_overdue_pages(wiki):
    wiki.write({"homelab/ports.md": "---\ntype: fact\nupdated: 2025-01-01\n---\n# Ports\n"})
    pages = load_pages(wiki.root, [])
    assert overdue_pages(wiki.root, pages, TODAY) == {"homelab/ports.md"}
    (wiki.root / "wiki-schema.toml").unlink()
    assert overdue_pages(wiki.root, pages, TODAY) == set()
    (wiki.root / "wiki-schema.toml").write_text("base = 2\n")
    with pytest.raises(ValidateError):
        overdue_pages(wiki.root, pages, TODAY)


ISSUES = [
    Issue("INDEX", "warning", "a.md", 1, "not linked from any README.md", "link it"),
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
```

- [ ] **Step 2: Test laufen lassen, er muss scheitern**

Run: `uv run pytest tests/sources/wiki/schema/test_validate.py -q`
Expected: FAIL mit `ImportError: cannot import name 'Issue' from 'knowledge_proxy.sources.wiki.schema'`

- [ ] **Step 3: Implementierung**

`src/knowledge_proxy/sources/wiki/schema/validate.py`:
```python
"""validate_repo: the base rules over a whole wiki clone, plus Markdown and JSON reports."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from dataclasses import asdict
from datetime import date
from pathlib import Path

from knowledge_proxy.sources.wiki.page import Page
from knowledge_proxy.sources.wiki.pages import is_ignored, load_pages
from knowledge_proxy.sources.wiki.repo import GIT_BASE_ARGS, RENAME_LOG_ARGS, git_env, parse_renames
from knowledge_proxy.sources.wiki.schema.model import SCHEMA_FILE, ValidateError, load_schema
from knowledge_proxy.sources.wiki.schema.rules import (
    INDEX_RULES,
    PAGE_RULES,
    Issue,
    Repo,
    is_index,
    link_target,
    overdue,
)

SEVERITIES = {"error": 0, "warning": 1, "info": 2}


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    with tempfile.TemporaryDirectory() as home:
        cmd = ["git", *GIT_BASE_ARGS, "-C", str(root), *args]
        return subprocess.run(cmd, env=git_env(Path(home)), capture_output=True, timeout=60)


def _renames(root: Path) -> dict[str, str]:
    """Rename history for LINK fix hints; no git repository (or no git) -> no hints."""
    if not (root / ".git").exists():
        return {}
    try:
        result = _git(root, *RENAME_LOG_ARGS)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    return parse_renames(result.stdout) if result.returncode == 0 else {}


def _files(root: Path) -> set[str]:
    """Every file and folder below root except .git, spelled as on disk (also on case-insensitive macOS)."""
    files = {"."}
    for folder, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d != ".git"]
        base = Path(folder).relative_to(root).as_posix()
        files.update(name if base == "." else f"{base}/{name}" for name in dirs + names if name != ".git")
    return files


def _changed(root: Path, since: str) -> set[str]:
    if since.startswith("-"):
        raise ValidateError(f"invalid revision {since!r}")
    try:
        result = _git(root, "diff", "--name-only", "--no-renames", "-z", since, "HEAD")
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValidateError(f"git diff failed: {exc!r}") from None
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip().splitlines()[-1:]
        raise ValidateError(f"git diff {since} HEAD failed: {' '.join(detail) or result.returncode}")
    return {path for path in result.stdout.decode("utf-8", errors="replace").split("\0") if path}


def _targets(page: Page) -> set[str]:
    return {target[0] for link in page.links if (target := link_target(page.path, link.target))}


def validate_repo(root: Path, changed_since: str | None = None, today: date | None = None) -> list[Issue]:
    """Issues of the wiki at `root` (needs wiki-schema.toml), sorted by path, severity and line.

    With `changed_since` only pages changed since that commit and pages linking to them are checked;
    INDEX still sees every README.md.
    """
    root = Path(root)
    schema = load_schema(root / SCHEMA_FILE)
    every = load_pages(root, [])
    pages = {path: page for path, page in every.items() if not is_ignored(path, schema.ignore)}
    indexed = set().union(*(_targets(page) for path, page in pages.items() if is_index(path)))
    repo = Repo(schema, every, _files(root), _renames(root), indexed, today or date.today())
    selected = list(pages)
    if changed_since is not None:
        changed = _changed(root, changed_since)
        if SCHEMA_FILE not in changed:  # new rules concern every page
            selected = [path for path, page in pages.items() if path in changed or _targets(page) & changed]
    issues: list[Issue] = []
    for path in selected:
        for rule in INDEX_RULES if is_index(path) else PAGE_RULES:
            issues += rule(pages[path], repo)
    return sorted(issues, key=_order)


def _order(issue: Issue) -> tuple[str, int, int, str]:
    return issue.path, SEVERITIES[issue.severity], issue.line, issue.code


def overdue_pages(root: Path, pages: dict[str, Page], today: date | None = None) -> set[str]:
    """Paths whose review is overdue (FRESH); empty without wiki-schema.toml, ValidateError if it is invalid."""
    if not (root / SCHEMA_FILE).exists():
        return set()
    schema = load_schema(root / SCHEMA_FILE)
    today = today or date.today()
    return {
        path
        for path, page in pages.items()
        if not is_index(path) and not is_ignored(path, schema.ignore) and overdue(page, schema, today)
    }


def format_markdown(issues: list[Issue]) -> str:
    """Report for humans: one section per page, pages with errors first, errors first within a page."""
    counts = {severity: sum(i.severity == severity for i in issues) for severity in SEVERITIES}
    summary = f"{counts['error']} errors, {counts['warning']} warnings, {counts['info']} infos"
    out = ["# Wiki validation", "", summary, ""]
    groups: dict[str, list[Issue]] = {}
    for issue in sorted(issues, key=_order):
        groups.setdefault(issue.path, []).append(issue)
    for path, group in sorted(groups.items(), key=lambda item: (SEVERITIES[item[1][0].severity], item[0])):
        out += [f"## {path}", ""]
        for issue in group:
            fix = f" — fix: {issue.fix}" if issue.fix else ""
            out.append(f"- **{issue.severity}** `{issue.code}` line {issue.line}: {issue.message}{fix}")
        out.append("")
    return "\n".join(out)


def format_json(issues: list[Issue]) -> str:
    return json.dumps([asdict(issue) for issue in issues], ensure_ascii=False, indent=2) + "\n"
```

`src/knowledge_proxy/sources/wiki/schema/__init__.py` (komplett ersetzen):
```python
"""Wiki format v2: the wiki-schema.toml model, the base rules and the validator (spec §10)."""

from knowledge_proxy.sources.wiki.schema.model import SCHEMA_FILE, TypeRule, ValidateError, WikiSchema, load_schema
from knowledge_proxy.sources.wiki.schema.rules import Issue, link_target, overdue
from knowledge_proxy.sources.wiki.schema.validate import format_json, format_markdown, overdue_pages, validate_repo

__all__ = [
    "SCHEMA_FILE",
    "Issue",
    "TypeRule",
    "ValidateError",
    "WikiSchema",
    "format_json",
    "format_markdown",
    "link_target",
    "load_schema",
    "overdue",
    "overdue_pages",
    "validate_repo",
]
```

- [ ] **Step 4: Tests laufen lassen**

Run: `uv run pytest tests/sources/wiki/schema -q`
Expected: `42 passed` (11 + 16 + 15)

- [ ] **Step 5: Commit**

```bash
git add src/knowledge_proxy/sources/wiki/schema tests/sources/wiki/schema
git commit -m "feat(wiki): validate_repo with --changed-since scope, Markdown and JSON reports" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: `kp validate`

**Files:**
- Modify: `src/knowledge_proxy/cli.py`
- Test: `tests/test_cli.py`

`validate` braucht keine Config (wie `token new`) und läuft deshalb vor `load_config`. Der Import des Validators steht in der Funktion, wie bei `cmd_serve`.

- [ ] **Step 1: Die fehlschlagenden Tests anhängen**

Ans Ende von `tests/test_cli.py`:
```python
WIKI_SCHEMA = 'base = 1\n[frontmatter]\ntype = "object"\nrequired = ["type", "updated"]\n[types.fact]\npaths = ["**"]\n'


def write_wiki(tmp_path, page):
    (tmp_path / "wiki-schema.toml").write_text(WIKI_SCHEMA)
    (tmp_path / "README.md").write_text("# Wiki\n\n- [Page](page.md)\n")
    (tmp_path / "page.md").write_text(page)
    return str(tmp_path)


def test_validate_needs_no_config_and_exits_1_only_on_errors(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("KP_CONFIG", raising=False)
    repo = write_wiki(tmp_path, "---\ntype: fact\nupdated: 2026-06-03\n---\n# Page\n\nTODO\n")
    assert main(["validate", repo]) == 0  # a warning only
    assert "0 errors, 1 warnings, 0 infos" in capsys.readouterr().out
    (tmp_path / "page.md").write_text("# Page\n\nTODO\n")
    assert main(["validate", repo, "--format", "json"]) == 1
    assert [i["code"] for i in json.loads(capsys.readouterr().out)] == ["FM", "PLACEHOLDER"]


def test_validate_without_schema_fails(tmp_path, capsys):
    assert main(["validate", str(tmp_path)]) == 1
    assert "validate: wiki-schema.toml not found" in capsys.readouterr().err
```

- [ ] **Step 2: Test laufen lassen, er muss scheitern**

Run: `uv run pytest tests/test_cli.py -q`
Expected: `2 failed` mit `SystemExit: 2` (argparse: `invalid choice: 'validate'`), die übrigen Tests grün.

- [ ] **Step 3: Implementierung**

In `src/knowledge_proxy/cli.py`:

Docstring:
```python
"""kp: serve | smoke | token new | upstream diff/accept | validate."""
```

Import (nach `import sys`):
```python
from pathlib import Path
```

Nach `upstream.add_parser("accept", …)` und vor `args = parser.parse_args(argv)`:
```python
    validate = sub.add_parser("validate", help="check a wiki clone against its wiki-schema.toml")
    validate.add_argument("repo", help="path to the wiki clone")
    validate.add_argument(
        "--changed-since", metavar="SHA", help="only pages changed since SHA and pages linking to them"
    )
    validate.add_argument("--format", choices=["md", "json"], default="md", help="report format (default: md)")
```

Im `try`-Block direkt nach dem `token`-Zweig:
```python
        if args.cmd == "validate":
            return cmd_validate(Path(args.repo), args.changed_since, args.format)
```

Neue Funktion vor `cmd_serve`:
```python
def cmd_validate(repo: Path, changed_since: str | None, fmt: str) -> int:
    from knowledge_proxy.sources.wiki.schema import ValidateError, format_json, format_markdown, validate_repo

    try:
        issues = validate_repo(repo, changed_since)
    except ValidateError as exc:
        print(f"validate: {exc}", file=sys.stderr)
        return 1
    print(format_json(issues) if fmt == "json" else format_markdown(issues), end="")
    return 1 if any(issue.severity == "error" for issue in issues) else 0
```

- [ ] **Step 4: Tests laufen lassen**

Run: `uv run pytest tests/test_cli.py -q`
Expected: alle grün (2 Tests mehr als vorher).

- [ ] **Step 5: CLI prüfen**

Run: `uv run kp validate --help`
Expected: Usage mit `repo`, `--changed-since SHA`, `--format {md,json}`.

- [ ] **Step 6: Commit**

```bash
git add src/knowledge_proxy/cli.py tests/test_cli.py
git commit -m "feat(cli): kp validate (exit 1 on errors, md or json report)" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: `review_overdue` in der Wiki-Quelle

**Files:**
- Modify: `src/knowledge_proxy/sources/wiki/__init__.py`, `src/knowledge_proxy/sources/wiki/capabilities.py`
- Test: `tests/sources/wiki/test_review_overdue.py`

Die Stellen sind gegen den finalen Plan-2-Code geprüft: `WikiSource.refresh` baut `_pages` und den Index bei neuem HEAD neu, `WikiTools._item` baut die Item-Meta von `search` und `read`. Der Test baut die Quelle wie `tests/sources/wiki/test_source.py` über `build()` und nutzt die Fixture `remote` aus `tests/sources/wiki/conftest.py`. Sonst ändert sich an der Quelle nichts.

- [ ] **Step 1: Den fehlschlagenden Test schreiben**

`tests/sources/wiki/test_review_overdue.py`:
```python
"""review_overdue (spec §5): pages older than the clone's wiki-schema.toml allows are marked."""

from knowledge_proxy.core.config import AppConfig, ServerConfig
from knowledge_proxy.sources.wiki import build

SCHEMA = 'base = 1\nmax_age_days = 1\n[types.fact]\npaths = ["**"]\n'  # every dated fixture page is older


def make_source(remote, tmp_path):
    section = {"type": "wiki", "purpose": "Facts.", "repo_url": remote.url, "web_url": "https://git.example/"}
    section["pull_ttl"] = "0s"
    app = AppConfig(server=ServerConfig(), clients={}, sources={"facts_wiki": section}, data_dir=tmp_path / "data")
    return build("facts_wiki", section, app)


async def call(source, tool, **args):
    capability = {c.name: c for c in source.capabilities()}[f"facts_wiki_{tool}"]
    return (await capability.handler(**args)).items


async def test_without_wiki_schema_there_is_no_review_overdue(remote, tmp_path):
    item = (await call(make_source(remote, tmp_path), "read", path="homelab/ports.md"))[0]
    assert "review_overdue" not in item.meta


async def test_old_pages_are_marked_in_search_and_read(remote, tmp_path):
    remote.commit("add schema", {"wiki-schema.toml": SCHEMA})
    source = make_source(remote, tmp_path)
    assert (await call(source, "read", path="homelab/ports.md"))[0].meta["review_overdue"] is True
    hits = {i.ref: i.meta for i in await call(source, "search", query="sonnig", limit=10)}
    assert hits["garden/lavendel.md"]["review_overdue"] is True
    network = (await call(source, "read", path="homelab/network.md"))[0]  # no updated date at all
    assert "review_overdue" not in network.meta


async def test_unusable_schema_logs_once_per_head(remote, tmp_path, caplog):
    remote.commit("broken schema", {"wiki-schema.toml": "base = 2\n"})
    source = make_source(remote, tmp_path)
    for _ in range(2):  # pull_ttl 0: two fetches, same HEAD, one rebuild
        item = (await call(source, "read", path="homelab/ports.md"))[0]
        assert "review_overdue" not in item.meta
    assert caplog.text.count("wiki-schema.toml is unusable") == 1
```

- [ ] **Step 2: Test laufen lassen, er muss scheitern**

Run: `uv run pytest tests/sources/wiki/test_review_overdue.py -q`
Expected: `2 failed, 1 passed` (`KeyError: 'review_overdue'` und die fehlende Log-Warnung).

- [ ] **Step 3: Implementierung**

`src/knowledge_proxy/sources/wiki/capabilities.py`, in `WikiTools.__init__` nach `self.semantic = semantic`:
```python
        self.overdue: set[str] = set()  # paths with review_overdue; WikiSource sets it per HEAD
```

In `WikiTools._item` die Zeile `meta = {**meta, "commit": (self.mirror.head or "")[:10]}` ersetzen durch (der vorhandene Filter auf `None` lässt das Feld bei frischen Seiten weg):
```python
        overdue = page.path in self.overdue or None  # None: the filter below drops the key
        meta = {**meta, "commit": (self.mirror.head or "")[:10], "review_overdue": overdue}
```

`src/knowledge_proxy/sources/wiki/__init__.py`, Import (nach dem `repo`-Import):
```python
from knowledge_proxy.sources.wiki.schema import ValidateError, overdue_pages
```

In `WikiSource.refresh` im Neuaufbau-Zweig nach `self._head = head`:
```python
            self._tools.overdue = self._overdue()
```

Neue Methode in `WikiSource` (vor `start`):
```python
    def _overdue(self) -> set[str]:
        """Pages whose review is overdue per the clone's wiki-schema.toml (none without the file)."""
        try:
            return overdue_pages(self.mirror.directory, self._pages)
        except ValidateError as exc:  # logged once per HEAD: refresh calls this only for a new HEAD
            log.warning("%s: no review_overdue, wiki-schema.toml is unusable: %s", self.name, exc)
            return set()
```

- [ ] **Step 4: Tests laufen lassen**

Run: `uv run pytest tests/sources/wiki -q`
Expected: alle grün (`test_review_overdue.py`: 3 passed).

- [ ] **Step 5: Commit**

```bash
git add src/knowledge_proxy/sources/wiki/__init__.py src/knowledge_proxy/sources/wiki/capabilities.py tests/sources/wiki/test_review_overdue.py
git commit -m "feat(wiki): review_overdue meta from the clone's wiki-schema.toml" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: Migrationsskript, Teil 1: Text-Umformungen

**Files:**
- Create: `scripts/migrate_wiki_v2.py`
- Test: `tests/scripts/test_migrate_wiki_v2.py`

Das Skript ist kein Paketmodul. Der Test lädt es per `importlib` aus `scripts/`. Alle Umformungen arbeiten auf dem Text als `str` mit `\n`; das Lesen und Schreiben als Bytes (Task 8) erhält die Datei sonst Byte für Byte.

- [ ] **Step 1: Den fehlschlagenden Test schreiben**

`tests/scripts/test_migrate_wiki_v2.py`:
```python
import importlib.util
import sys
import unicodedata
from pathlib import Path

SCRIPT = Path(__file__).parents[2] / "scripts" / "migrate_wiki_v2.py"


def load_script():
    spec = importlib.util.spec_from_file_location("migrate_wiki_v2", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["migrate_wiki_v2"] = module
    spec.loader.exec_module(module)
    return module


migrate = load_script()

BODY = "**Purpose:** Brot.\n\n## Zutaten:\n- Mehl\n\n## Zubereitung:\nBacken."  # no final newline, like many recipes
BAGUETTE = "# Baguette\n\n> Last updated: 2026-06-26\n\n" + BODY


def test_kebab():
    assert migrate.kebab("apfelbaum-goldparmäne.md") == "apfelbaum-goldparmaene.md"
    assert migrate.kebab("franzoesisches_baguette.md") == "franzoesisches-baguette.md"
    assert migrate.kebab("_Oma_Muster--Kuchen (alt).md") == "oma-muster-kuchen-alt.md"
    assert migrate.kebab("GRÖSSE_ÄÖÜß.md") == "groesse-aeoeuess.md"
    assert migrate.kebab(unicodedata.normalize("NFD", "grüner-bambus.md")) == "gruener-bambus.md"


def test_convert_keeps_the_rest_byte_for_byte():
    expected = "---\ntype: recipe\nupdated: 2026-06-26\n---\n# Baguette\n\n" + BODY
    assert migrate.convert(BAGUETTE, "recipe", "2026-06-26", draft=False) == expected
    draft = migrate.convert("# Host\n> Last updated: YYYY-MM-DD\nText\n", "fact", "2026-09-01", draft=True)
    assert draft == "---\ntype: fact\nupdated: 2026-09-01\nstatus: draft\n---\n# Host\nText\n"


def test_legacy_date():
    assert migrate.legacy_date(BAGUETTE) == "2026-06-26"
    assert migrate.legacy_date("# H\n> Last updated: YYYY-MM-DD\n") is None
    assert migrate.legacy_date("# H\n> Last updated: 2026-13-01\n") is None
    assert migrate.legacy_date("# H\n") is None


def test_rewrite_links_keeps_anchors_and_the_relative_form():
    renames = {"kitchen/a_b.md": "kitchen/a-b.md"}
    text = (
        "[1](a_b.md) [2](./a_b.md#zutaten) [3](<a_b.md>) [4](https://x.org/a_b.md) `[5](a_b.md)`\n"
        "[6](../kitchen/a_b.md)"
    )
    assert migrate.rewrite_links("kitchen/README.md", text, renames) == (
        "[1](a-b.md) [2](./a-b.md#zutaten) [3](<a-b.md>) [4](https://x.org/a_b.md) `[5](a_b.md)`\n"
        "[6](../kitchen/a-b.md)"
    )
```

- [ ] **Step 2: Test laufen lassen, er muss scheitern**

Run: `uv run pytest tests/scripts -q`
Expected: FAIL beim Sammeln: `FileNotFoundError: … scripts/migrate_wiki_v2.py`

- [ ] **Step 3: Implementierung**

`scripts/migrate_wiki_v2.py`:
```python
"""One-time migration of a v1 wiki clone to format v2 (spec §10.5). Not part of the package.

    uv run python scripts/migrate_wiki_v2.py <clone>           # dry run: print the planned changes
    uv run python scripts/migrate_wiki_v2.py <clone> --apply   # branch migrate-wiki-v2, one commit, report

Pages get front matter (type from the schema globs; updated from "> Last updated:", else the last
commit date plus status: draft) and lose the legacy line; file names become kebab-case ASCII
(git mv) and relative links to renamed files are rewritten. README.md files only get link updates;
skill/** stays untouched. The script never pushes.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from pathlib import PurePosixPath

from knowledge_proxy.sources.wiki.page import DATE, parse_page
from knowledge_proxy.sources.wiki.schema import link_target

_LEGACY = re.compile(r">\s*Last updated:\s*(\S+)", re.IGNORECASE)
_INLINE_CODE = re.compile(r"(`[^`]*`)")
_UMLAUTS = {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}


def kebab(name: str) -> str:
    """File name -> kebab-case ASCII: umlauts transliterated, other characters outside [a-z0-9-] -> '-'."""
    stem = unicodedata.normalize("NFC", name.removesuffix(".md")).lower()
    for umlaut, ascii_ in _UMLAUTS.items():
        stem = stem.replace(umlaut, ascii_)
    return re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9-]", "-", stem)).strip("-") + ".md"


def rewrite_links(path: str, text: str, renames: dict[str, str]) -> str:
    """Point relative links at renamed files to the new names; anchors and the relative form stay."""
    lines = text.split("\n")
    for link in parse_page(path, text).links:
        target = link_target(path, link.target)
        if target is None or target[0] not in renames:
            continue
        href, sep, anchor = link.target.partition("#")
        folder = href.rpartition("/")[0] + "/" if "/" in href else ""
        new = folder + PurePosixPath(renames[target[0]]).name + sep + anchor
        pattern = r"(\]\(\s*<?)" + re.escape(link.target) + r"(?=[>)\s])"
        parts = _INLINE_CODE.split(lines[link.line - 1])  # odd parts are `code` and stay as they are
        parts[::2] = [re.sub(pattern, lambda m: m.group(1) + new, part) for part in parts[::2]]
        lines[link.line - 1] = "".join(parts)
    return "\n".join(lines)


def convert(text: str, type_name: str, updated: str, draft: bool) -> str:
    """Front matter on top; the "> Last updated:" line and one blank line after it go away."""
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if _LEGACY.match(line):
            del lines[i : i + 2 if i + 1 < len(lines) and not lines[i + 1].strip() else i + 1]
            break
    head = ["---", f"type: {type_name}", f"updated: {updated}", *(["status: draft"] if draft else []), "---"]
    return "\n".join(head + lines)


def legacy_date(text: str) -> str | None:
    """The date of the "> Last updated:" line, if it is a real one (not YYYY-MM-DD, not 2026-13-01)."""
    match = next((m for line in text.split("\n") if (m := _LEGACY.match(line))), None)
    try:
        return date.fromisoformat(match.group(1)).isoformat() if match and DATE.fullmatch(match.group(1)) else None
    except ValueError:
        return None
```

- [ ] **Step 4: Test laufen lassen**

Run: `uv run pytest tests/scripts -q`
Expected: `4 passed`

- [ ] **Step 5: Commit**

```bash
git add scripts/migrate_wiki_v2.py tests/scripts/test_migrate_wiki_v2.py
git commit -m "feat(scripts): migrate_wiki_v2 text transforms (names, links, front matter)" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 8: Migrationsskript, Teil 2: Trockenlauf und `--apply`

**Files:**
- Create: `scripts/facts-wiki-schema.toml`
- Modify: `scripts/migrate_wiki_v2.py`
- Test: `tests/scripts/test_migrate_wiki_v2.py`

Git-Lesebefehle (`log`, `status`, `rev-parse`) laufen isoliert wie im Dienst. Die schreibenden (`switch -c`, `mv`, `add`, `commit`) laufen mit der normalen Umgebung des Users, weil der Commit seine Identität (und ggf. Signatur) braucht. Die Tests setzen deshalb per `GIT_CONFIG_*` eine neutrale Test-Identität und blenden globale/System-Config aus. Gepusht wird nie.

- [ ] **Step 1: Die fehlschlagenden Tests ergänzen**

In `tests/scripts/test_migrate_wiki_v2.py` die Importzeilen am Dateianfang (bis vor `SCRIPT = `) ersetzen durch:
```python
import importlib.util
import subprocess
import sys
import unicodedata
from pathlib import Path

import pytest

from knowledge_proxy.sources.wiki.repo import RENAME_LOG_ARGS, parse_renames
from knowledge_proxy.sources.wiki.schema import load_schema, validate_repo
```

Ans Ende der Datei anhängen:
```python
V1 = {
    "README.md": (
        "# Wiki\n\n- [Baguette](kitchen/franzoesisches_baguette.md)\n"
        "- [Apfel](garden/apfelbaum-goldparm%C3%A4ne.md#facts)\n- [Host](homelab/host.md)\n- [Schema](SCHEMA.md)\n"
    ),
    "SCHEMA.md": "# Schema\n\nSee [the baguette](./kitchen/franzoesisches_baguette.md).\n",
    "_template.md": "# <Title>\n\n> Last updated: YYYY-MM-DD\n\n**Purpose:** <one sentence>\n\n## Facts\n",
    "kitchen/README.md": "# Kitchen\n\n- [Baguette](franzoesisches_baguette.md)\n",
    "kitchen/franzoesisches_baguette.md": BAGUETTE,
    "garden/README.md": "# Garden\n\n- [Goldparmäne](apfelbaum-goldparmäne.md)\n",
    "garden/apfelbaum-goldparmäne.md": (
        "# Goldparmäne\n\n> Last updated: 2026-06-03\n\n## Facts\n- **Lateinisch**: Malus\n- **Lage**: sonnig\n"
    ),
    "homelab/host.md": "# Host\n\n> Last updated: YYYY-MM-DD\n\n## Hardware\nMac Mini\n",
    "skill/my_skill.md": "[x](../kitchen/franzoesisches_baguette.md)\n",
}


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def clone(tmp_path, monkeypatch):
    # The script's write commands use the caller's git config: give them a neutral test identity.
    for key, value in {
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_COUNT": "2",
        "GIT_CONFIG_KEY_0": "user.name",
        "GIT_CONFIG_VALUE_0": "Test",
        "GIT_CONFIG_KEY_1": "user.email",
        "GIT_CONFIG_VALUE_1": "test@example.invalid",
        "GIT_COMMITTER_DATE": "2026-09-01T12:00:00",  # the draft pages' `updated` (git log %cs)
    }.items():
        monkeypatch.setenv(key, value)
    root = tmp_path / "facts"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    for path, text in V1.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "v1")
    return root


def test_dry_run_changes_nothing(clone, capsys):
    assert migrate.main([str(clone)]) == 0
    out = capsys.readouterr().out
    assert "rename        kitchen/franzoesisches_baguette.md -> kitchen/franzoesisches-baguette.md" in out
    assert "front matter  homelab/host.md (fact, 2026-09-01, draft)" in out
    assert "add           wiki-schema.toml" in out
    assert "dry run: nothing changed" in out
    assert git(clone, "status", "--porcelain") == ""
    assert git(clone, "branch", "--show-current") == "main"


def test_apply_commits_once_on_a_new_branch(clone, capsys):
    assert migrate.main([str(clone), "--apply"]) == 0
    assert git(clone, "branch", "--show-current") == "migrate-wiki-v2"
    assert git(clone, "rev-list", "--count", "main..HEAD") == "1"
    assert git(clone, "status", "--porcelain") == ""
    read = lambda path: (clone / path).read_text(encoding="utf-8")  # noqa: E731
    assert read("kitchen/franzoesisches-baguette.md") == migrate.convert(BAGUETTE, "recipe", "2026-06-26", False)
    assert read("homelab/host.md").startswith("---\ntype: fact\nupdated: 2026-09-01\nstatus: draft\n---\n# Host\n")
    assert read("garden/apfelbaum-goldparmaene.md").startswith("---\ntype: plant\nupdated: 2026-06-03\n---\n")
    assert "[Baguette](kitchen/franzoesisches-baguette.md)" in read("README.md")
    assert "[Apfel](garden/apfelbaum-goldparmaene.md#facts)" in read("README.md")
    assert "[the baguette](./kitchen/franzoesisches-baguette.md)" in read("SCHEMA.md")
    assert read("garden/README.md") == "# Garden\n\n- [Goldparmäne](apfelbaum-goldparmaene.md)\n"
    template = "---\ntype: fact\nupdated: YYYY-MM-DD\n---\n# <Title>\n\n**Purpose:** <one sentence>\n\n## Facts\n"
    assert read("_template.md") == template
    assert read("skill/my_skill.md") == V1["skill/my_skill.md"]
    assert load_schema(clone / "wiki-schema.toml").types["plant"].keys == ["Lateinisch", "Lage"]
    renames = parse_renames(subprocess.run(["git", "-C", str(clone), *RENAME_LOG_ARGS], capture_output=True).stdout)
    assert renames == {
        "garden/apfelbaum-goldparmäne.md": "garden/apfelbaum-goldparmaene.md",
        "kitchen/franzoesisches_baguette.md": "kitchen/franzoesisches-baguette.md",
    }  # git sees renames, so <wiki>_read and LINK hints find the old paths
    assert validate_repo(clone) == []
    assert "0 errors, 0 warnings, 0 infos" in capsys.readouterr().out


def test_apply_refuses_a_dirty_tree(clone, capsys):
    (clone / "homelab/host.md").write_text("# changed\n")
    assert migrate.main([str(clone), "--apply"]) == 1
    assert "not clean" in capsys.readouterr().err
    assert git(clone, "branch", "--show-current") == "main"


def test_apply_refuses_an_existing_branch(clone, capsys):
    git(clone, "branch", "migrate-wiki-v2")
    assert migrate.main([str(clone), "--apply"]) == 1
    assert "exists already" in capsys.readouterr().err


def test_collisions_abort_before_any_change(clone, capsys):
    (clone / "kitchen/franzoesisches-baguette.md").write_text("# other\n")
    git(clone, "add", "-A")
    git(clone, "commit", "-q", "-m", "clash")
    assert migrate.main([str(clone), "--apply"]) == 1
    assert "would overwrite ['kitchen/franzoesisches-baguette.md']" in capsys.readouterr().err
    assert git(clone, "branch", "--show-current") == "main"
    assert git(clone, "status", "--porcelain") == ""


def test_not_a_clone(tmp_path, capsys):
    assert migrate.main([str(tmp_path)]) == 1
    assert "not a git clone" in capsys.readouterr().err
```

- [ ] **Step 2: Test laufen lassen, er muss scheitern**

Run: `uv run pytest tests/scripts -q`
Expected: `6 failed, 4 passed` mit `AttributeError: module 'migrate_wiki_v2' has no attribute 'main'`

- [ ] **Step 3: `wiki-schema.toml` des Facts-Wikis anlegen**

`scripts/facts-wiki-schema.toml`:
```toml
# wiki-schema.toml of the facts wiki (spec §10.2); `kp validate <clone>` checks the wiki against it.
# scripts/migrate_wiki_v2.py adds this file to the clone if it has none.
base = 1
ignore = ["skill/**", "**/_*.md", "SCHEMA.md"]  # Hermes skill files, templates (also _template.md), conventions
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

[types.fact]  # default type; homelab pages are tables, so no required section
paths = ["**"]

[types.recipe]
paths = ["kitchen/**"]
sections = ["Zutaten", "Zubereitung"]
max_age_days = 3650  # recipes do not go stale

[types.plant]
paths = ["garden/**"]
sections = ["Facts"]
keys = ["Lateinisch", "Lage"]
max_age_days = 730
```

- [ ] **Step 4: Implementierung**

In `scripts/migrate_wiki_v2.py` den Block von `from __future__ import annotations` bis einschließlich der Zeile `_UMLAUTS = {…}` ersetzen durch:
```python
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path, PurePosixPath

from knowledge_proxy.sources.wiki.page import DATE, parse_page
from knowledge_proxy.sources.wiki.pages import is_ignored, load_pages
from knowledge_proxy.sources.wiki.repo import GIT_BASE_ARGS, git_env
from knowledge_proxy.sources.wiki.schema import (
    SCHEMA_FILE,
    ValidateError,
    format_markdown,
    link_target,
    load_schema,
    validate_repo,
)

BRANCH = "migrate-wiki-v2"
FACTS_SCHEMA = Path(__file__).with_name("facts-wiki-schema.toml")
TEMPLATES = ("_template.md", "kitchen/_recipe_template.md")  # converted too, so new pages start in v2
UNTOUCHED = ["skill/**"]
_LEGACY = re.compile(r">\s*Last updated:\s*(\S+)", re.IGNORECASE)
_INLINE_CODE = re.compile(r"(`[^`]*`)")
_UMLAUTS = {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}
```

Ans Ende der Datei anhängen:
```python
class MigrationError(Exception):
    pass


@dataclass
class Plan:
    renames: dict[str, str] = field(default_factory=dict)  # old path -> new path
    texts: dict[str, str] = field(default_factory=dict)  # old path -> new content
    notes: list[str] = field(default_factory=list)
    add_schema: bool = False


def read_git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory() as home:
        cmd = ["git", *GIT_BASE_ARGS, "-C", str(root), *args]
        return subprocess.run(cmd, env=git_env(Path(home)), capture_output=True, encoding="utf-8", timeout=60)


def write_git(root: Path, *args: str) -> None:
    """Changes run with the user's own git config: the commit needs their identity."""
    subprocess.run(["git", "-C", str(root), *args], check=True)


def plan_migration(root: Path) -> Plan:
    plan = Plan(add_schema=not (root / SCHEMA_FILE).exists())
    schema = load_schema(FACTS_SCHEMA if plan.add_schema else root / SCHEMA_FILE)
    files = load_pages(root, UNTOUCHED)  # every .md except skill/**, parsed
    pages = [p for p in files if PurePosixPath(p).name != "README.md" and not is_ignored(p, schema.ignore)]
    for path in pages:
        new = str(PurePosixPath(path).with_name(kebab(PurePosixPath(path).name)))
        if new != path:
            plan.renames[path] = new
    targets = list(plan.renames.values())
    clashes = sorted({new for new in targets if targets.count(new) > 1 or new in files})
    if clashes:
        raise MigrationError(f"renaming would overwrite {clashes}; rename these files by hand first")
    for path, page in files.items():
        text = (root / path).read_bytes().decode("utf-8")  # bytes: keep line endings exactly
        new_text = rewrite_links(path, text, plan.renames)
        if new_text != text:
            plan.notes.append(f"links         {path}")
        is_template = path in TEMPLATES
        if (path in pages or is_template) and not page.has_frontmatter:
            type_name = schema.type_for(path)
            if type_name is None:
                raise MigrationError(f"no type in {SCHEMA_FILE} matches {path}")
            updated = "YYYY-MM-DD" if is_template else legacy_date(text)
            draft = updated is None
            if draft:
                last_commit = read_git(root, "log", "-1", "--format=%cs", "--", path).stdout.strip()
                updated = last_commit or date.today().isoformat()
            new_text = convert(new_text, type_name, updated, draft)
            plan.notes.append(f"front matter  {path} ({type_name}, {updated}{', draft' if draft else ''})")
        if new_text != text:
            plan.texts[path] = new_text
    plan.notes += [f"rename        {old} -> {new}" for old, new in plan.renames.items()]
    if plan.add_schema:
        plan.notes.append(f"add           {SCHEMA_FILE}")
    return plan


def check_ready(root: Path) -> None:
    status = read_git(root, "status", "--porcelain")
    if status.returncode != 0 or status.stdout.strip():
        raise MigrationError("the working tree is not clean (or not a git clone); commit or stash first")
    if read_git(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{BRANCH}").returncode == 0:
        raise MigrationError(f"branch {BRANCH} exists already; delete it or use a fresh clone")


def apply(root: Path, plan: Plan) -> None:
    write_git(root, "switch", "-q", "-c", BRANCH)
    for path, text in plan.texts.items():
        (root / path).write_bytes(text.encode("utf-8"))
    for old, new in plan.renames.items():
        write_git(root, "mv", old, new)
    if plan.add_schema:
        (root / SCHEMA_FILE).write_bytes(FACTS_SCHEMA.read_bytes())
    write_git(root, "add", "-A")
    message = ["-m", "Migrate the wiki to format v2", "-m", "Generated by scripts/migrate_wiki_v2.py."]
    write_git(root, "commit", "-q", *message)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="One-time migration of a wiki clone to format v2.")
    parser.add_argument("clone", type=Path, help="path to a clean clone of the wiki")
    parser.add_argument("--apply", action="store_true", help=f"create branch {BRANCH} and commit the changes")
    args = parser.parse_args(argv)
    root = args.clone
    try:
        if not (root / ".git").exists():
            raise MigrationError(f"{root} is not a git clone")
        if args.apply:
            check_ready(root)
        plan = plan_migration(root)
    except (MigrationError, ValidateError) as exc:
        print(f"migrate: {exc}", file=sys.stderr)
        return 1
    print("\n".join(plan.notes) or "nothing to migrate")
    if not args.apply:
        print("\ndry run: nothing changed; rerun with --apply")
        return 0
    try:
        apply(root, plan)
    except subprocess.CalledProcessError as exc:
        print(f"migrate: {exc}; inspect the clone (git status) before retrying", file=sys.stderr)
        return 1
    print(f"\ncommitted on branch {BRANCH} (not pushed). Validator report:\n")
    print(format_markdown(validate_repo(root)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 5: Tests laufen lassen**

Run: `uv run pytest tests/scripts -q`
Expected: `10 passed`

- [ ] **Step 6: Gesamte Suite und Paketinhalt prüfen**

Run: `uv run pytest -q`
Expected: alle grün; Plan 3 bringt 57 Tests dazu (11 + 16 + 15 + 2 + 3 + 10), im Prototyp 319 → 376; mit Plan 1b davor und nachgezählt (Plan 2, Nachtrag 2026-10-06) `408 passed` (406 vor den Review-Fixes von Plan 1b).

Run: `uv build --wheel -o /tmp/kp-wheel && unzip -l /tmp/kp-wheel/knowledge_proxy-0.1.0-py3-none-any.whl | grep -E "schema/|migrate"`
Expected: nur die vier Dateien unter `knowledge_proxy/sources/wiki/schema/`, kein `migrate_wiki_v2.py`.

- [ ] **Step 7: Commit**

```bash
git add scripts tests/scripts/test_migrate_wiki_v2.py
git commit -m "feat(scripts): migrate_wiki_v2 dry run and --apply (one commit on migrate-wiki-v2)" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 9: Doku und Spec-Abgleich

**Files:**
- Modify: `README.md`, `src/knowledge_proxy/sources/wiki/README.md`, `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md`

- [ ] **Step 1: README**

In der Tabelle unter `## Commands` nach der Zeile `kp upstream accept` einfügen:
```markdown
| `kp validate <repo> [--changed-since SHA] [--format md\|json]` | check a wiki clone against its `wiki-schema.toml` (no config needed) |
```

In der Tabelle unter `### Exit codes` nach der Zeile `kp upstream accept` einfügen:
```markdown
| `kp validate` | no errors (warnings and infos allowed) | errors found, `wiki-schema.toml` missing or invalid, `git diff` failed | — |
```

Vor `## Upgrading an upstream deliberately` einfügen:
```markdown
## Wiki format v2

Wiki pages start with YAML front matter (`type`, `updated`, optional `status: draft` and `tags`).
The wiki's own `wiki-schema.toml` defines page types per folder, required sections, expected fact
keys and the review age (spec §10). `kp validate <clone>` checks a clone against it: Markdown report
by default, `--format json` for programs, `--changed-since <sha>` for the pages changed since that
commit plus the pages linking to them. In the proxy, pages older than their `max_age_days` carry
`review_overdue: true`, drafts come back as `unverified`.

`scripts/migrate_wiki_v2.py` converted the v1 facts wiki once: dry run by default, `--apply`
creates branch `migrate-wiki-v2` with one commit and prints the validator report; it never pushes.
It is not part of the package or the image.
```

- [ ] **Step 2: Wiki-README**

Ans Ende von `src/knowledge_proxy/sources/wiki/README.md` anhängen:
```markdown
## Format v2 and review_overdue

If the clone has a `wiki-schema.toml`, the source marks pages whose `updated` is older than the
`max_age_days` of their type with `review_overdue: true` in `search` and `read` results (computed
once per HEAD). Without the file nothing is marked; an unusable file is logged once per HEAD.
`kp validate <clone>` reports everything else; the rules are in `schema/rules.py` (base 1).
```

- [ ] **Step 3: Spec abgleichen**

Die Spec folgt dem Code (lokale Ersetzungen wie in Plan 2, Task 12, Step 4; dessen Ersetzungen sind schon angewendet, die alten Texte unten stammen aus diesem Stand). In `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md` vierzehn Stellen ersetzen: Status, §4 (`schema/` zurück in den Baum, `cli.py`, `scripts/`), §5, §10.2 (Beispiel und Absatz), §10.3, §10.4, §10.5. Jeder alte Text kommt genau einmal vor (geprüft: Spec mit den 13 Ersetzungen aus Plan 2, dann diese 14).

Alt:
```markdown
die manuelle Prüfung (Task 15) umgesetzt und mit dem Code abgeglichen, ebenso Plan 2 (Wiki-Quelle,
§9) bis auf die manuelle Prüfung (Task 13). Wiki-Format v2 und Validator (§10) folgen mit Plan 3.
```
Neu:
```markdown
die manuelle Prüfung (Task 15) umgesetzt und mit dem Code abgeglichen, ebenso Plan 2 (Wiki-Quelle,
§9) bis auf die manuelle Prüfung (Task 13) und Plan 3 (Wiki-Format v2, Validator, Migration, §10)
bis auf die Migration des Facts-Wikis (Task 10).
```

Alt:
```markdown
      capabilities.py       Tools search/read/list, Pfadsicherheit
```
Neu:
```markdown
      capabilities.py       Tools search/read/list, Pfadsicherheit
      schema/               Validator: model.py (wiki-schema.toml), rules.py (Regeln base 1), validate.py
```

Alt:
```markdown
  cli.py                    kp serve | smoke | token new | upstream diff/accept
                            (`validate` kommt mit Plan 3)
```
Neu:
```markdown
  cli.py                    kp serve | smoke | token new | upstream diff/accept | validate
```

Alt:
```markdown
scripts/migrate_wiki_v2.py  einmalig, nicht Teil des Dienstes
```
Neu:
```markdown
scripts/migrate_wiki_v2.py  einmalig, nicht Teil des Dienstes
scripts/facts-wiki-schema.toml  wiki-schema.toml des Facts-Wikis (legt das Migrationsskript an)
```

Alt:
```markdown
    "meta": {"updated": "2026-09-03", "review_overdue": false}
```
Neu:
```markdown
    "meta": {"updated": "2026-09-03", "review_overdue": true}
```

Alt:
```markdown
beiden; `trust_reason` steht nur bei Herabstufung.
```
Neu:
```markdown
beiden; `trust_reason` steht nur bei Herabstufung. `review_overdue: true` steht nur bei Seiten, deren
`updated` älter als `max_age_days` ihres Typs ist (§10.2); sonst fehlt das Feld.
```

Alt:
```markdown
ignore = ["skill/**", "_*.md", "SCHEMA.md"]
```
Neu:
```markdown
ignore = ["skill/**", "**/_*.md", "SCHEMA.md"]  # **/_*.md trifft auch _template.md
```

Alt:
```markdown
[types.fact]                                # Default-Typ
paths    = ["**"]
sections = ["Facts"]
```
Neu:
```markdown
[types.fact]                                # Default-Typ; Homelab-Seiten sind Tabellen
paths    = ["**"]
```

Alt:
```markdown
sections = ["Zutaten", "Zubereitung"]
```
Neu:
```markdown
sections = ["Zutaten", "Zubereitung"]
max_age_days = 3650                         # Rezepte veralten nicht
```

Alt:
```markdown
keys     = ["Lateinisch", "Lage", "Boden"]
```
Neu:
```markdown
keys     = ["Lateinisch", "Lage"]
```

Alt:
```markdown
Der Typ folgt dem spezifischsten passenden Glob. Abschnittsnamen werden tolerant verglichen
(Groß-/Kleinschreibung, abschließender Doppelpunkt). Steht im Front Matter ein `type`, muss er
zum Glob-Typ passen.
```
Neu:
```markdown
Der Typ folgt dem spezifischsten passenden Glob (meiste feste Zeichen, dann der längere Glob, dann
der Typname). Abschnittsnamen werden tolerant verglichen (Groß-/Kleinschreibung, abschließender
Doppelpunkt, abschließende Klammer wie in `Zutaten (3 Personen):`). Steht im Front Matter ein
`type`, muss er zum Glob-Typ passen. Jede `README.md` ist eine Indexseite: Für sie gelten nur
`TITLE`, `LINK` und `PLACEHOLDER`, und nur sie zählen als Linkquelle für `INDEX`.
```

Alt:
```markdown
| `LINK` | relatives Linkziel oder Anker fehlt (Hinweis auf neuen Pfad per §9.5) | Fehler |
| `INDEX` | Seite ist von keinem `README.md` verlinkt | Warnung |
| `FRESH` | `updated` älter als `max_age_days` | Hinweis |
| `NAME` | Dateiname nicht kebab-case ASCII | Warnung |
| `PLACEHOLDER` | Template-Reste wie `<…>`, `YYYY-MM-DD` | Warnung |
```
Neu:
```markdown
| `LINK` | relatives Linkziel (exakte Schreibweise) oder Anker fehlt (Hinweis auf neuen Pfad per §9.5) | Fehler |
| `INDEX` | Seite ist von keinem `README.md` verlinkt | Warnung |
| `FRESH` | `updated` älter als `max_age_days` | Hinweis |
| `NAME` | Dateiname nicht kebab-case ASCII | Warnung |
| `PLACEHOLDER` | Template-Reste wie `<…>`, `YYYY-MM-DD`, `TODO` (außerhalb von Code) | Warnung |
```

Alt:
```markdown
Mit `--changed-since` prüft er geänderte Seiten plus alle Seiten, die auf sie verlinken.
```
Neu:
```markdown
Mit `--changed-since` prüft er geänderte Seiten plus alle Seiten, die auf sie verlinken
(verglichen wird `<sha>` mit HEAD, ohne Arbeitsbaum; Umbenennungen zählen als alter und neuer
Pfad; eine geänderte `wiki-schema.toml` prüft alle Seiten).
```

Alt:
```markdown
`scripts/migrate_wiki_v2.py` läuft einmal lokal: `Last updated`-Zeile → Front Matter, Typ aus
dem Pfad, Dateinamen normalisieren (ä → ae, `_` → `-`) inkl. Link-Anpassung, danach Validator
als Report. Ergebnis ist ein Branch mit **einem** PR; unfertige Ecken markierst du im Review als
`draft`. Danach versteht der Validator nur v2.
```
Neu:
```markdown
`scripts/migrate_wiki_v2.py` läuft einmal lokal (Trockenlauf, dann `--apply`): `Last updated`-Zeile
→ Front Matter, Typ aus dem Pfad, Dateinamen normalisieren (ä → ae, `_` → `-`) inkl.
Link-Anpassung, danach Validator als Report. Seiten ohne gültiges Datum bekommen das letzte
Commit-Datum und `status: draft`. Ergebnis ist ein Branch `migrate-wiki-v2` mit **einem** Commit
für **einen** PR (das Skript pusht nie); weitere unfertige Ecken markierst du im Review als
`draft`. Danach versteht der Validator nur v2.
```

- [ ] **Step 4: Commit**

```bash
git add README.md src/knowledge_proxy/sources/wiki/README.md docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md
git commit -m "docs: wiki format v2, kp validate and the migration script" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 10: Migration des Facts-Wikis (User)

Dieser Task läuft durch den User: Er braucht Schreibrechte auf das Facts-Repo in Forgejo und entscheidet im Review. Das Skript ändert nur den frischen Klon und pusht nie.

- [ ] **Step 1: Frischen Klon anlegen**

```bash
git clone https://git.example.com/tcgoellnitz/facts.git /tmp/facts-v2
```
Expected: Branch `main`, `git -C /tmp/facts-v2 status` sauber.

- [ ] **Step 2: Trockenlauf**

```bash
uv run python scripts/migrate_wiki_v2.py /tmp/facts-v2
```
Expected: 65 Zeilen `front matter`, 20 Zeilen `rename`, 6 Zeilen `links`, eine Zeile `add wiki-schema.toml`; `draft` nur bei `homelab/host.md`, `homelab/network.md`, `homelab/services.md`; am Ende `dry run: nothing changed`. Weicht etwas davon ab (das Wiki hat sich seit 2026-10-05 geändert), die Liste lesen, bevor es weitergeht.

- [ ] **Step 3: Migration anwenden**

```bash
uv run python scripts/migrate_wiki_v2.py /tmp/facts-v2 --apply
```
Expected: `committed on branch migrate-wiki-v2 (not pushed)`, danach der Bericht mit `4 errors, 30 warnings, 0 infos` (siehe „Erwartete Befunde“).

- [ ] **Step 4: Diff prüfen**

```bash
git -C /tmp/facts-v2 show --stat -M HEAD
git -C /tmp/facts-v2 show -M HEAD -- homelab garden/README.md
```
Prüfen: Die drei Homelab-Drafts stimmen (`status: draft` bleibt, bis die Seiten fertig sind); die 20 Umbenennungen erscheinen als `rename` (keine Lösch-/Neu-Paare); weitere unfertige Seiten bei Bedarf selbst auf `status: draft` setzen.

- [ ] **Step 5: Befunde beheben und SCHEMA.md anpassen**

Die vier Fehler aus „Erwartete Befunde“ beheben. In `SCHEMA.md` die Abschnitte `## Conventions` (Punkte *Filenames* und *Last updated*), `## Page schema` und `## Contribution rule` durch diesen Vorschlag ersetzen (den Rest unverändert lassen):
```markdown
## Conventions
- **Filenames:** kebab-case ASCII (`ports.md`, `apfelbaum-goldparmaene.md`): lowercase a–z, digits
  and `-`; umlauts transliterated (ä → ae, ö → oe, ü → ue, ß → ss).
- **Front matter:** every page except the READMEs starts with a YAML block:
  `type` (fact | recipe | plant, must match the folder, see `wiki-schema.toml`), `updated` (date of
  the last real review, `YYYY-MM-DD`), optional `status: draft` for unfinished pages and `tags`.

## Page schema
- `wiki-schema.toml` is the machine-readable schema: page types per folder, required sections and
  fact keys, front matter rules, review age. `kp validate <clone>` (knowledge-proxy) checks the wiki
  against it; exit 1 means errors.
- `_template.md` and `kitchen/_recipe_template.md` are the canonical page shapes: copy one to start
  a new page, then set `updated`.

## Contribution rule
- **Human:** commits directly to `main`.
- **Agents:** no push to `main`, only propose via Forgejo PR → human merges.
```
Dann committen und prüfen:
```bash
git -C /tmp/facts-v2 commit -am "Fix validator findings, document format v2"
uv run kp validate /tmp/facts-v2
```
Expected: `0 errors, … warnings`, Exit 0.

- [ ] **Step 6: Branch pushen, PR öffnen, mergen**

```bash
git -C /tmp/facts-v2 push -u origin migrate-wiki-v2
```
In Forgejo den PR `migrate-wiki-v2` → `main` öffnen, den Diff dort noch einmal ansehen (Umbenennungen, Drafts) und per Merge-Commit mergen: Dann steht der geprüfte Migrations-Commit mit seinen erkannten Umbenennungen unverändert in der Historie (§9.5).

- [ ] **Step 7: Nachkontrolle**

```bash
git -C /tmp/facts-v2 switch main && git -C /tmp/facts-v2 pull
uv run kp validate /tmp/facts-v2
```
Expected: Exit 0.

Nach dem nächsten Pull des Proxys (spätestens nach `pull_ttl`), z. B. in Claude Code: `facts_wiki_search` mit „ports“ liefert Items mit `meta.type` (`fact`) und `meta.updated`; eine Suche, die eine der drei Homelab-Seiten trifft (z. B. „CrowdSec“), liefert sie mit `trust` `unverified` und `trust_reason` `draft`; `facts_wiki_read("kitchen/bread/franzoesisches_baguette.md")` liefert die neue Seite mit der Warnung `moved` (`… → kitchen/bread/franzoesisches-baguette.md`).

---

## Abweichungen nach Review (Umsetzung 2026-10-07)

Umgesetzt auf `feat/plan-3-wiki-format-v2` wie unter „Arbeitsweise“ in der Übergabe: pro Task Implementer,
Spec-Review (mechanischer Diff gegen den Plan-Text) und Code-Review (Opus für Schema-Laden, Regeln über Seiten,
`validate_repo` mit git und das Migrationsskript; Sonnet für CLI und Doku), Review-Funde als Folge-Commits, am Ende
ein Abschluss-Review des ganzen Branches („ready to merge“). Der Code im Branch ist maßgeblich, nicht der Plan-Text
oben; Spec, README und Wiki-README folgen dem Code. Testzahlen: Basis 396, Ende **442 passed** (~22 s); die
„Expected“-Zahlen oben stimmen deshalb nicht.

**Beschlossene Kürzungen (Übergabe 2026-10-06):**
- **Task 6 entfällt:** kein `review_overdue` zur Laufzeit; die Wiki-Quelle liest `wiki-schema.toml` nicht. Mit ihr
  entfallen `overdue_pages` und die Exporte `overdue`/`overdue_pages`. Stattdessen ein Satz im `purpose` des
  Facts-Wikis (`config.example.toml`): `updated` ist das Datum der letzten Prüfung; Fakten älter als ein Jahr
  (Pflanzen zwei Jahre, Rezepte altern nicht) können veraltet sein.
- **Migrationsskript als Wegwerf-Werkzeug:** Tasks 7 und 8 als ein Task, ohne `tests/scripts/`; geprüft einmal mit
  den Plan-Tests als Wegwerf-Datei im Scratchpad. Nach der Migration werden Skript, `facts-wiki-schema.toml` und
  der Migrationsabsatz der README gelöscht.
- Task 1, Schritt 3: `uv lock` lief beim User (der Auto-Modus blockt es).

**Aus den Reviews (Details in den Commits):**
- `wiki-schema.toml`: ein Symlink wird abgelehnt (vorher: Datei außerhalb des Klons gelesen, FIFO hing);
  `$ref`/`$dynamicRef`/`$recursiveRef` in Front-Matter-Fragmenten abgelehnt (jsonschema holte `http:` ohne Timeout
  und las `file:`-Pfade, deren Inhalt in Fehlermeldungen landete); `RecursionError` → `ValidateError`;
  Schemafehler nennen Fragment und JSON-Pfad.
- Seitenparser (Plan-2-Code): YAML-Integer über 100 Zeichen werden abgelehnt. Hex/Binär/Basis 60 luden über
  Pythons 4300-Stellen-Grenze hinaus, danach warfen `str()`/`repr()`: `parse_page` warf bei einem riesigen Schlüssel,
  `Page.tags` brach den Indexaufbau, jsonschema brach `check_fm`.
- `check_fm`: `RecursionError`-Schutz (`format: regex` kompiliert Werte), gleiche Issues nur einmal, `FM_UNKNOWN`
  mit JSON-Pfad.
- Anker wie **Forgejo** (`CleanValue`: Buchstaben, Ziffern, `_`; jede andere Folge ein `-`), nicht wie GitHub: echte
  H1 mit `—` ergaben sonst falsche `LINK`-Fehler (der Plan-Kopf oben, „Forgejo/GitHub“, ist hier überholt). Anker
  pro Zielseite einmal berechnet (vorher quadratisch).
- `PLACEHOLDER` übergeht schließende und gängige Inline-HTML-Tags, Vergleiche, Pfeile und Linkziele in spitzen
  Klammern; `//host/…` ist kein Repo-Pfad; der Umbenennungshinweis behält den Anker.
- `--changed-since`: `--` hinter `HEAD` (eine unbekannte Revision plus Dateien namens `HEAD`/`<rev>` wurden sonst zu
  Pfadangaben: nichts ausgewählt, Exit 0); `.git` im Ordner nötig und `GIT_CEILING_DIRECTORIES` (sonst diffte git ein
  umgebendes Repo oder fiel auf `--no-index` zurück); Fehlermeldung mit der ersten stderr-Zeile.
- Migrationsskript: meldet als `check` Dateien, die nach dem Umbenennen noch einen alten Namen enthalten
  (Referenz-Links, HTML-Links; Skript und Validator sehen sie nicht); Selbstanker bleiben; `git mv --`; bei einem
  Abbruch mitten im `--apply` der Rat, frisch zu klonen.
- Tests: kein festgenagelter jsonschema-Wortlaut, doppelte Tests gestrichen bzw. zusammengelegt, „ohne Config“ und
  „ohne git“ wirklich geprüft, `--changed-since` in der CLI durchgereicht.

**Bewusst nicht umgesetzt** (geprüft, Ertrag zu klein): Grenzen für Globs und `pattern` (Backtracking bei einer
feindlichen `wiki-schema.toml`; die Datei pflegt ein Mensch, nur CLI und Skript laden sie); Fence-Zeichen-Paarung
(wie in `page.py`); `--changed-since` übersieht eine Seite, deren README-Eintrag entfernt wurde (`INDEX` nur im
vollen Lauf), und Links auf gelöschte Ordner; nicht als UTF-8 lesbare Seiten werden übersprungen (Warnung auf
stderr, kein Issue); kein Markdown-Escaping im Bericht; `Last updated` in Codeblöcken im Skript (stattdessen
Vorabprüfung in der Anleitung); gemeinsame Regexe mit `page.py`; Skill-Dateien nach alten Namen durchsuchen.

**Für die Write-Tools vormerken:** `wiki-schema.toml` darf nur ein Mensch ändern (ein PR wird gegen seine eigene
Schema-Datei geprüft, `ignore = ["**"]` ergäbe 0 Issues; Globs/`pattern` können den Validator verlangsamen); eine
Forgejo-Action bräuchte Markdown-Escaping im Bericht und einen harten Fehler für unlesbare Seiten.

**Umfang:** Validator 394 nicht-leere Zeilen (`model.py` 82, `rules.py` 196, `validate.py` 100, `__init__.py` 16)
plus 15 in `cli.py`; Migrationsskript 176. Die Review-Fixes trugen etwa +30 Zeilen bei (Plan-Code ~365/~170).

**Task 10 (User):** Schritt für Schritt in `2026-10-07-plan-3-task-10-anleitung.md`; sie ersetzt die Schritte oben
(mit Vorabprüfung, Zählhilfen und Diff-Prüfungen). **Erledigt 2026-10-07:** Claude lief die Schritte 1–5 ab, alle
Zahlen trafen die Erwartung (65 Front Matter, 20 Umbenennungen, 6 Link-Dateien, 0 `check`; 4 Fehler, 30 Warnungen;
20× `R`, kein `D`); die mechanischen Fixes kamen als zweiter Commit, `weizensauerteig.md` und `veganer-kuchen.md`
bleiben beim User. Facts-PR #2 per Merge-Commit `f016da4` gemergt; Nachkontrolle über den Proxy bestanden. Danach
Skript und `facts-wiki-schema.toml` gelöscht. Der User korrigierte beide Rezepte und löschte die drei Homelab-Drafts;
Stand `d75caf3`: 0 Fehler, 16 `KEYS`-Warnungen.
