# knowledge-proxy Plan 2: Wiki-Quelle mit hybrider Suche (TEI)

> **Stand 2026-10-07:** Umgesetzt; Abweichungen vom Plan-Text stehen am Ende unter „Abweichungen nach Review“. Der Code im Branch ist maßgeblich, die Testzahlen im Plan stimmen nicht mehr.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Git-Wikis als read-only Quelle: isolierter Lese-Spiegel mit TTL-Pull, Tools `<wiki>_search`, `<wiki>_read`, `<wiki>_list`, lexikalische Suche (SQLite FTS5 Trigram) und optional semantische Suche mit Rerank über TEI.

**Architecture:** Alles liegt in `sources/wiki/` (kein Import aus anderen Quellen, nur aus `core/`). `repo.py` kapselt git (isolierte Umgebung, Spiegel, Renames), `pages.py`/`page.py` lesen und parsen Seiten, `index.py` ist der FTS-Index pro HEAD, `semantic.py` der TEI-Client mit Embedding-Cache und Vektoren, `search.py` führt FTS und Vektoren per TEI-Rerank zusammen, `capabilities.py` baut die drei Tools, `__init__.py` hält den Zustand (`WikiSource`). Der Core bekommt nur die optionale `[tei]`-Sektion und den Registry-Eintrag. Spec: `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md` (§9).

**Tech Stack:** Python 3.13, uv, FastMCP 4.0.11, git (Subprozess), SQLite FTS5 (stdlib `sqlite3`), PyYAML, httpx2 (kommt mit FastMCP), pytest + pytest-asyncio.

**Teil einer Serie:** Plan 1 (Core, Hindsight, Deployment) und Plan 1b (Abholschein für langsame Tools, `2026-10-06-plan-1b-slow-tool-tickets.md`) sind umgesetzt. Plan 2 (dieser) baut die Wiki-Quelle. Plan 3 (Wiki-Format v2, Validator, Migration) setzt Plan 2 voraus und importiert `page.py`, `repo.py` (`auth_header`, `git_env`, `GIT_BASE_ARGS`, `RENAME_LOG_ARGS`, `parse_renames`, `follow_rename`) und `pages.py` (`is_ignored`, `load_pages`): diese Namen und Signaturen nicht ändern (`GIT_BASE_ARGS` enthält auch `-c http.followRedirects=false`; Plan 3 liest es nur).

Alle Code-Blöcke stammen aus einem Prototyp, in dem jeder Task-Schritt so ausgeführt wurde, wie er hier steht; zuletzt nachgespielt auf dem Ergebnis von Plan 1b (Endstand: `349 passed`, mit den Review-Fixes von Plan 1b `351`, siehe Nachträge unten).

**Verifizierte Fakten (in Probes und im Prototyp geprüft):**
- git 2.54 (macOS) mit der Umgebung `HOME=<eigenes>`, `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null`, `GIT_TERMINAL_PROMPT=0`, `LC_ALL=C` plus `-c credential.helper=`: ein feindlicher globaler Credential-Helper läuft nie (ohne diese Isolation läuft er, gegengeprüft), git scheitert sofort („terminal prompts disabled“). Mit `-c http.followRedirects=false` bricht git bei einer Umleitung ab (`The requested URL returned error: 302`), das Umleitungsziel sieht keinen Request; ohne die Option folgt git der ersten Umleitung (dass curl den Header dabei entfernte, lag nur am Portwechsel). Ein `kill` nur auf `git` lässt dessen `git-remote-http` weiterlaufen (hält Verbindung und Pipes, `Process.wait()` hängt); mit `start_new_session=True` und `os.killpg` enden beide (Stress-Probe: 30 Timeouts, keine Warnung, kein Rest). Das Token per `GIT_CONFIG_COUNT=1`, `GIT_CONFIG_KEY_0=http.extraHeader`, `GIT_CONFIG_VALUE_0="Authorization: Basic <b64(kp:TOKEN)>"` kommt schon beim ersten Request an (`/info/refs?service=git-upload-pack`). Die Umgebung wird neu gebaut (nur `PATH` wird übernommen), geerbte `GIT_DIR` o. ä. wirken nicht.
- `git log -M --diff-filter=R --name-status -z --format= HEAD` liefert NUL-getrennte Tripel `R098\0alt\0neu\0…`, neueste zuerst; Umlaut-Pfade kommen mit `-z` roh.
- SQLite 3.49.1: FTS5 mit `tokenize='trigram remove_diacritics 1'` funktioniert; `"teig"` findet „Sauerteig“, `"parmane"` findet „Goldparmäne“. Das Bereinigen der Query (an Leerraum trennen, Wörter < 3 Zeichen verwerfen, innere `"` verdoppeln, quoten, mit `OR` verbinden) neutralisiert FTS-Syntax (`AND OR NOT ( "`, Spaltenfilter). `bm25(table, w1, …)` gewichtet pro Spalte, kleiner = besser.
- PyYAML 6.0.3: eine `SafeLoader`-Unterklasse ohne Timestamp-Resolver lässt `updated: 2026-06-03` einen String (`page.py`).
- Python 3.13: `PurePosixPath(p).full_match(glob)` mit `**` über null oder mehr Segmente (`**/_*.md` trifft `_template.md` und `kitchen/_recipe_template.md`; `_*.md` nur oben). `Path.rglob` steigt nicht in symlinkte Verzeichnisse ab. `math.sumprod` (C-Schleife) wirft `ValueError` bei ungleicher Länge.
- FastMCP 4 bringt `httpx2` 2.13.1 mit (API wie httpx inkl. `AsyncClient`, `MockTransport` mit async Handler, `Timeout`); im Lock gibt es kein `httpx`. Ein `AsyncClient` darf außerhalb eines laufenden Loops entstehen (die CLI baut Quellen vor `asyncio.run`). Abgelehnte Verbindung → `httpx2.ConnectError`. `fastmcp.utilities.tests.asgi_client` liefert `Tool.input_schema` (`inputSchema` ist deprecated).
- TEI 1.9.4 im LAN (`http://192.0.2.10:30008` embed, `:30009` rerank): `GET /info` → `{"model_id": "BAAI/bge-m3", "max_client_batch_size": 32, …}` (Reranker `BAAI/bge-reranker-v2-m3`, ebenfalls 32). `POST /embed {"inputs": [..]}` → Liste von 1024-dim. Vektoren, L2-normiert (Kosinus = Skalarprodukt). `POST /rerank {"query": q, "texts": [..]}` → `[{"index": i, "score": s}, …]` (0..1, sortiert). Mehr als 32 Texte → HTTP 422 `{"error": "batch size 33 > maximum allowed batch size 32", "error_type": "Validation"}`; 40 Rerank-Kandidaten brauchen also zwei Requests, die Scores sind pro Paar und damit über Requests vergleichbar. `POST /embed {"inputs": [..], "truncate": true}` und `POST /rerank {…, "truncate": true}` liefern HTTP 200 mit normalen Ergebnissen.
- Gemessen am 2026-10-06 (TEI auf der CPU): Rerank kostet ~0,65 ms pro Token, linear in Kandidaten × Textlänge: 20 × ~150 Tokens 2,1 s, 40 × ~400 Tokens 10,4 s, 40 × ~1000 Tokens 26 s; Embedding ähnlich (32 × ~100 Tokens 2,5 s). Hindsights eigenes `recall` (Budget `low`) braucht damit ~30 s. Deshalb `rerank_candidates = 20` und `rerank_max_chars = 1000` (~3 s pro Suche) als Defaults; das Design bleibt, mit schnellerem Reranker werden nur die Werte erhöht. Die Hintergrund-Füllung der Vektoren (~300 Abschnitte) braucht etwa eine Minute und bleibt unter `index_timeout`.
- Noch offen, bestätigt in Task 13: die Header-Form gegen Forgejo (Basic mit Token als Passwort).
- Nachtrag 2026-10-06 (Defaults für den langsamen Reranker): `rerank_candidates` 40 → 20, neues Feld `rerank_max_chars` (Task 3, 9, 12), +2 Tests (`test_tei_rejects` mit `rerank_max_chars`, `test_rerank_texts_are_cut_to_rerank_max_chars`). Per Nachspielen aller Tasks geprüft (siehe nächster Punkt); dabei zeigte sich, dass `test_the_reranker_decides_the_order` (Task 9) mit 20 Kandidaten scheiterte: `homelab/network.md` ist dann kein Vektor-Kandidat mehr. Der Test setzt deshalb `rerank_candidates=40`.
- Nachtrag 2026-10-06 (Plan 1b läuft vorher): `PositiveDuration` liegt schon im Core, Task 1 verschiebt es nicht mehr. Task 12 übernimmt die neuen Schlüssel der Beispiel-Config (`job_ttl`, `max_running_jobs`, `max_jobs`, `[clients.desktop]` mit `wait`). Alle Tasks wurden auf dem Ergebnis von Plan 1b nachgespielt (Endstand `349 passed`); jede „Expected“-Zeile entspricht der echten Ausgabe. Gesamtzahl: 199 Tests nach Plan 1 + 27 aus Plan 1b + 123 aus Plan 2 = 349. Plan 1b brachte nach Review 29 Tests (2 aus Review-Fixes, in `tests/interfaces/test_render.py` und `test_tickets.py`), also gerechnet **351**; die Zahlen pro Datei in diesem Plan ändert das nicht. Die ursprüngliche Endzahl (`319`, mit dem Rerank-Nachtrag `321`) stammt aus einem Prototyp auf einem Plan-1-Stand mit 198 Tests; danach kam `test_structured_content_starts_with_the_notice` (`tests/interfaces/test_render.py`, Commit `8933af1`) dazu. Die Zahlen pro Datei betrifft das nicht; Task 1 Step 5 enthält die 5 Config-Tests aus Plan 1b (`117` statt `112`).

## Abweichungen von der Spec

Task 12 zieht die Spec an diesen Stellen nach.

- **Dateien:** `sync.py` (§4) heißt `repo.py` (git-Runner, Spiegel und Rename-Helfer, die Plan 3 mitnutzt); dazu `pages.py` (Seiten laden, auch für den Validator) und `search.py` (hybride Suche, Snippet).
- **Kein `mode`-Feld** (§6 zeigt `mode = "pr_only"`): v1 hat keine Write-Tools; `StrictModel` lehnt das Feld ab, ein späteres Feld bricht keine Config.
- **Neues Feld `ignore`** (Globs, Default `["_*.md", "**/_*.md"]`): weder indexiert noch gelistet, per Pfad aber lesbar. Die Spec kennt `ignore` nur in `wiki-schema.toml` (§10.2, Plan 3). `token_env`/`token_file` sind optional (öffentliche Repos brauchen kein Token).
- **Abhängigkeiten** (§4): `httpx2` statt `httpx` (FastMCP 4 bringt httpx2 mit, `httpx` ist nicht im Lock); `markdown-it-py` entfällt (zeilenbasierter Parser).
- **Snippet:** eigene Funktion statt FTS5-`snippet()` (§9.3), gleich für FTS- und Vektor-Treffer.
- **Vektorsuche:** `math.sumprod` über `array("f")` (stdlib, 4 Byte pro Dimension) statt einer Python-Schleife über Listen.
- **TEI-Parallelität:** `max_concurrent` gilt pro Wiki-Quelle und Endpunkt (ein TEI-Client pro Wiki), nicht über alle Quellen.
- **Rerank-Defaults** (§6, §9.3): 20 statt 40 Kandidaten, Texte auf `rerank_max_chars` (1000) gekürzt; bemessen für den heutigen CPU-Reranker, per Config erhöhbar.
- **Modellwechsel in TEI** (§16.12): Die `model_id` wird einmal pro Prozess gelesen; der automatische Neuaufbau der Vektoren greift nach einem Neustart.
- **TEI-Requests** senden `truncate: true` (gegen TEI 1.9.4 geprüft): Ein zu langer Abschnitt wird gekürzt statt abgelehnt (sonst scheiterte die ganze Füllung an einem Abschnitt).
- **Git ohne Umleitungen** (Zusatz zu §9.2): `GIT_BASE_ARGS` enthält auch `-c http.followRedirects=false`, damit der Token-Header nie einer Umleitung auf einen anderen Host folgt.
- **Fehlschlag des Query-Embeddings:** kein Rerank-Versuch, direkt FTS-Reihenfolge mit `semantic_unavailable` (spart einen zweiten Timeout).
- **Defekter Clone** (§9.1): Beim ersten `ensure()` jedes Prozesses wird ein vorhandener Clone nur übernommen, wenn `HEAD` und `origin/<branch>` auflösbar sind und `remote.origin.url` gleich `repo_url` ist; sonst löschen und neu klonen (deckt auch geänderte `repo_url`/`branch` ab). `freshness.as_of` eines übernommenen Clones ist die Zeit von `.git/FETCH_HEAD`.
- **Listen-Items** tragen weder Commit noch URL (kompakter Baum); Such- und Lese-Items tragen beides.

## Dateistruktur nach Plan 2

```
src/knowledge_proxy/
  core/config.py                  + optionale [tei]-Sektion (AppConfig.tei, roh)
  core/registry.py                + "wiki": wiki.build
  sources/wiki/
    __init__.py                   WikiSource (refresh, start/stop, smoke), build
    config.py                     TeiConfig, WikiConfig
    page.py                       Heading, Section, Link, Page, parse_page, DATE
    repo.py                       auth_header, git_env, GIT_BASE_ARGS, RENAME_LOG_ARGS, parse_renames,
                                  follow_rename, GitError, Git, WikiMirror
    pages.py                      is_ignored, load_pages
    index.py                      fts_query, SectionIndex
    semantic.py                   SemanticError, embed_text, TeiClient, EmbeddingCache, Semantic
    search.py                     PageHit, hybrid_search, snippet
    capabilities.py               page_path, WikiTools
    README.md
tests/sources/wiki/
  conftest.py                     Remote (echtes git), PAGES, FakeTei, Fixtures remote/index/fake_tei/make_semantic
  test_page.py, test_config.py, test_repo.py, test_pages.py, test_index.py,
  test_semantic.py, test_search.py, test_capabilities.py, test_source.py
pyproject.toml, uv.lock           + httpx2, pyyaml
config.example.toml, README.md, Containerfile, tests/test_example_config.py
```

Datenpfade zur Laufzeit: `$KP_DATA_DIR/wikis/<name>` (Clone), `$KP_DATA_DIR/wikis/<name>.embeddings.sqlite` (Vektor-Cache), `$KP_DATA_DIR/git-home` (git-`HOME`).

Alle Befehle laufen im Repo-Root `/Users/me/PycharmProjects/knowledge-proxy`.

---

### Task 1: Core: `[tei]`-Sektion, Abhängigkeiten

**Files:**
- Modify: `src/knowledge_proxy/core/config.py`, `pyproject.toml`, `uv.lock`
- Test: `tests/core/test_config.py`

- [ ] **Step 1: Die fehlschlagenden Tests schreiben**

In `tests/core/test_config.py` in der Parametrisierung von `test_invalid_configs` ersetzen:

Alt:
```python
        ("= broken", "kp.toml"),
    ],
)
```
Neu:
```python
        ("= broken", "kp.toml"),
        ("tei = 5", "[tei] must be a table"),
    ],
)
```

und vor `test_missing_file` einen Test einfügen:

Alt:
```python
def test_missing_file(tmp_path):
```
Neu:
```python
def test_tei_section_is_kept_raw_and_optional(tmp_path):
    cfg = load_config(write(tmp_path, '[tei]\nembed_url = "http://e:1"\nbatch_size = 8\n'), env={})
    assert cfg.tei == {"embed_url": "http://e:1", "batch_size": 8}
    assert load_config(write(tmp_path, ""), env={}).tei is None


def test_missing_file(tmp_path):
```

- [ ] **Step 2: Tests laufen lassen, sie müssen scheitern**

Run: `uv run pytest tests/core/test_config.py -q`
Expected: FAIL mit `unknown top-level sections: ['tei']` (2 failed)

- [ ] **Step 3: Implementierung**

In `src/knowledge_proxy/core/config.py` drei Stellen ersetzen. Die Wiki-Quelle validiert `[tei]` selbst (Task 11); der Core reicht die Tabelle roh durch, der Default `None` hält bestehende `AppConfig(...)`-Aufrufe gültig. `PositiveDuration` liegt seit Plan 1b im Core (Task 3 importiert es von dort):

Alt:
```python
_TOP_LEVEL = {"server", "clients", "sources"}
```
Neu:
```python
_TOP_LEVEL = {"server", "clients", "sources", "tei"}
```

Alt:
```python
    sources: dict[str, dict[str, Any]]  # raw sections; each source validates its own
    data_dir: Path
```
Neu:
```python
    sources: dict[str, dict[str, Any]]  # raw sections; each source validates its own
    data_dir: Path
    tei: dict[str, Any] | None = None  # raw [tei] section; the wiki source validates it
```

Alt:
```python
    data_dir = Path(env.get("KP_DATA_DIR") or "data")
    return AppConfig(server=server, clients=clients, sources=sources, data_dir=data_dir)
```
Neu:
```python
    tei = raw.get("tei")
    if tei is not None:
        _table(tei, "[tei]")
    data_dir = Path(env.get("KP_DATA_DIR") or "data")
    return AppConfig(server=server, clients=clients, sources=sources, data_dir=data_dir, tei=tei)
```

In `pyproject.toml` die Abhängigkeiten ersetzen. Beide Pakete sind schon transitiv im Lock (`httpx2` kommt mit FastMCP 4, ein `httpx` gibt es dort nicht):

Alt:
```toml
    "fastmcp>=4.0.11,<4.1",
    "pydantic>=2.12",
]
```
Neu:
```toml
    "fastmcp>=4.0.11,<4.1",
    "httpx2>=2.13",
    "pydantic>=2.12",
    "pyyaml>=6.0",
]
```

- [ ] **Step 4: Lock aktualisieren**

Run: `uv lock`
Expected: `Resolved 77 packages …`; im Diff von `uv.lock` ändern sich nur die Abhängigkeitslisten von `knowledge-proxy` (+`httpx2`, +`pyyaml`).

- [ ] **Step 5: Tests laufen lassen**

Run: `uv run pytest tests/core/test_config.py tests/sources/hindsight -q`
Expected: `117 passed`

- [ ] **Step 6: Commit**

```bash
git add src/knowledge_proxy/core/config.py pyproject.toml uv.lock tests/core/test_config.py
git commit -m "feat(core): optional [tei] section, declare httpx2 and pyyaml" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Seitenmodell (`page.py`)

**Files:**
- Create: `src/knowledge_proxy/sources/wiki/__init__.py` (vorläufig nur der Docstring, Task 11 füllt ihn), `src/knowledge_proxy/sources/wiki/page.py`
- Test: `tests/sources/wiki/test_page.py`

- [ ] **Step 1: Den fehlschlagenden Test schreiben**

`tests/sources/wiki/test_page.py`:
````python
from knowledge_proxy.sources.wiki.page import Heading, Link, Section, parse_page

V1 = """# Lavendel

> Last updated: 2026-06-03

**Purpose:** Care facts.

## Facts
- **Lateinisch**: Lavandula angustifolia
- **Lage:** sonnig

## Links
See [ports](../homelab/ports.md) and `[not](a-link.md)`.
"""

V2 = """---
type: plant
updated: 2026-06-03
status: draft
tags: [garten, staude]
---
# Lavendel

**Purpose:** x

## Facts
- **Lage**: sonnig

```
## not a heading
[x](y.md)
```
"""


def test_v1_page():
    page = parse_page("garden/lavendel.md", V1)
    assert page.title == "Lavendel"
    assert page.legacy_updated == "2026-06-03"
    assert page.updated == "2026-06-03"
    assert not page.has_frontmatter
    assert page.frontmatter == {}
    assert (page.type, page.status, page.tags) == (None, "stable", [])
    assert page.facts == {"Lateinisch": "Lavandula angustifolia", "Lage": "sonnig"}
    assert [(s.heading, s.line) for s in page.sections] == [("", 1), ("Facts", 7), ("Links", 11)]
    assert page.sections[0].text.startswith("> Last updated: 2026-06-03")
    assert page.links == [Link("ports", "../homelab/ports.md", 12)]


def test_v2_front_matter_keeps_dates_as_strings():
    page = parse_page("garden/lavendel.md", V2)
    tags = ["garten", "staude"]
    assert page.frontmatter == {"type": "plant", "updated": "2026-06-03", "status": "draft", "tags": tags}
    assert (page.updated, page.type, page.status, page.tags) == ("2026-06-03", "plant", "draft", tags)
    assert page.body_line == 7
    assert page.body.startswith("# Lavendel")
    assert page.headings == [Heading(1, "Lavendel", 7), Heading(2, "Facts", 11)]
    assert page.sections[-1] == Section("Facts", page.sections[-1].text, 11)
    assert "## not a heading" in page.sections[-1].text
    assert page.links == []  # links inside fenced code do not count
    assert page.facts == {"Lage": "sonnig"}


def test_placeholder_date_is_not_an_update():
    page = parse_page("homelab/host.md", "# Host\n\n> Last updated: YYYY-MM-DD\n")
    assert page.legacy_updated == "YYYY-MM-DD"
    assert page.updated is None


def test_unusable_front_matter_is_reported_not_raised():
    bad = parse_page("x.md", "---\n: [\n---\n# T\n")
    assert bad.has_frontmatter and bad.frontmatter == {}
    assert bad.frontmatter_error == "front matter is not valid YAML (ParserError)"
    assert parse_page("x.md", "---\n- a\n---\n# T\n").frontmatter_error == "front matter is not a mapping"
    unclosed = parse_page("x.md", "---\nno closing\n# T")
    assert not unclosed.has_frontmatter
    assert unclosed.title == "T"


def test_crlf_and_missing_title():
    page = parse_page("skill/SKILL.md", "Intro line\r\n\r\n## Usage\r\nRun it.\r\n")
    assert page.title is None
    assert [(s.heading, s.text) for s in page.sections] == [("", "Intro line"), ("Usage", "Run it.")]
````

- [ ] **Step 2: Test laufen lassen, er muss scheitern**

Run: `uv run pytest tests/sources/wiki/test_page.py -q`
Expected: FAIL mit `ModuleNotFoundError: No module named 'knowledge_proxy.sources.wiki'`

- [ ] **Step 3: Implementierung**

`page.py` ist der verifizierte Parser aus der Planung (gegen alle 77 echten Seiten gelaufen). Plan 3 baut den Validator darauf auf: Namen und Felder nicht ändern.

`src/knowledge_proxy/sources/wiki/__init__.py`:
```python
"""Git-backed wikis as read-only sources with hybrid search."""
```

`src/knowledge_proxy/sources/wiki/page.py`:
````python
"""One parsed wiki page. Parsed once; used by the index, the tools and the validator.

Line-based on purpose: the wiki is hand-written Markdown (headings, lists, tables, links), so a
small parser that skips fenced code is enough and stays readable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import yaml


class _Loader(yaml.SafeLoader):
    """SafeLoader without implicit timestamps: `updated: 2026-06-03` stays a string."""


_Loader.yaml_implicit_resolvers = {
    key: [r for r in resolvers if r[0] != "tag:yaml.org,2002:timestamp"]
    for key, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}

_HEADING = re.compile(r"(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE = re.compile(r"\s{0,3}(```|~~~)")
_INLINE_CODE = re.compile(r"`[^`]*`")
_LINK = re.compile(r"\[([^\]]*)\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
_FACT = re.compile(r"\s*[-*]\s+\*\*(.+?)\*\*\s*:?\s*(.*)$")
_LEGACY_UPDATED = re.compile(r">\s*Last updated:\s*(\S+)", re.IGNORECASE)
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


@dataclass(frozen=True)
class Heading:
    level: int
    text: str
    line: int  # 1-based line in the file


@dataclass(frozen=True)
class Section:
    heading: str  # H2 text; "" for the part before the first H2
    text: str  # body below the heading, without the heading line
    line: int


@dataclass(frozen=True)
class Link:
    label: str
    target: str  # raw href as written, e.g. "../SCHEMA.md#links"
    line: int


@dataclass(frozen=True)
class Page:
    path: str  # repo-relative POSIX path
    text: str  # the whole file
    body: str  # the file without front matter
    body_line: int  # 1-based file line where `body` starts
    frontmatter: dict[str, Any] = field(default_factory=dict)
    frontmatter_error: str | None = None  # set when a front matter block exists but is unusable
    has_frontmatter: bool = False
    title: str | None = None  # text of the first H1
    headings: list[Heading] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)
    facts: dict[str, str] = field(default_factory=dict)  # "- **Key**: Value", first wins
    links: list[Link] = field(default_factory=list)
    legacy_updated: str | None = None  # value of a v1 "> Last updated: ..." line, as written

    @property
    def updated(self) -> str | None:
        """ISO date from front matter, else from the v1 line; None if missing or a placeholder."""
        value = self.frontmatter.get("updated", self.legacy_updated)
        return value if isinstance(value, str) and DATE.fullmatch(value) else None

    @property
    def type(self) -> str | None:
        value = self.frontmatter.get("type")
        return value if isinstance(value, str) else None

    @property
    def status(self) -> str:
        value = self.frontmatter.get("status")
        return value if isinstance(value, str) else "stable"

    @property
    def tags(self) -> list[str]:
        value = self.frontmatter.get("tags")
        return [str(t) for t in value if t is not None] if isinstance(value, list) else []


def _split_frontmatter(text: str) -> tuple[str | None, str, int]:
    """(front matter source or None, body, 1-based body start line)."""
    lines = text.split("\n")
    if not lines or lines[0].rstrip() != "---":
        return None, text, 1
    for i in range(1, len(lines)):
        if lines[i].rstrip() in ("---", "..."):
            return "\n".join(lines[1:i]), "\n".join(lines[i + 1 :]), i + 2
    return None, text, 1  # no closing marker: treat the file as having no front matter


def parse_page(path: str, text: str) -> Page:
    text = text.replace("\r\n", "\n")
    source, body, body_line = _split_frontmatter(text)
    frontmatter: dict[str, Any] = {}
    error = None
    if source is not None:
        try:
            loaded = yaml.load(source, Loader=_Loader)  # noqa: S506 - SafeLoader subclass
        except yaml.YAMLError as exc:
            error = f"front matter is not valid YAML ({type(exc).__name__})"
        else:
            if loaded is None:
                loaded = {}
            if isinstance(loaded, dict):
                frontmatter = {str(k): v for k, v in loaded.items()}
            else:
                error = "front matter is not a mapping"

    headings: list[Heading] = []
    sections: list[Section] = []
    facts: dict[str, str] = {}
    links: list[Link] = []
    legacy = None
    current_heading, current_line, current_lines = "", body_line, []
    in_code = False

    def close_section() -> None:
        content = "\n".join(current_lines).strip()
        if current_heading or content:
            sections.append(Section(current_heading, content, current_line))

    for offset, line in enumerate(body.split("\n")):
        number = body_line + offset
        if _FENCE.match(line):
            in_code = not in_code
            current_lines.append(line)
            continue
        if in_code:
            current_lines.append(line)
            continue
        heading = _HEADING.fullmatch(line)
        if heading:
            level, title = len(heading.group(1)), heading.group(2).strip()
            headings.append(Heading(level, title, number))
            if level == 2:
                close_section()
                current_heading, current_line, current_lines = title, number, []
                continue
            if level == 1:
                continue  # the title is not section text
        if legacy is None and (match := _LEGACY_UPDATED.match(line)):
            legacy = match.group(1)
        if (fact := _FACT.match(line)) and fact.group(1).strip().rstrip(":"):
            facts.setdefault(fact.group(1).strip().rstrip(":").strip(), fact.group(2).strip())
        for match in _LINK.finditer(_INLINE_CODE.sub("", line)):
            links.append(Link(match.group(1), match.group(2), number))
        current_lines.append(line)
    close_section()

    title = next((h.text for h in headings if h.level == 1), None)
    return Page(
        path=path,
        text=text,
        body=body,
        body_line=body_line,
        frontmatter=frontmatter,
        frontmatter_error=error,
        has_frontmatter=source is not None,
        title=title,
        headings=headings,
        sections=sections,
        facts=facts,
        links=links,
        legacy_updated=legacy,
    )
````

- [ ] **Step 4: Test laufen lassen**

Run: `uv run pytest tests/sources/wiki/test_page.py -q`
Expected: `5 passed`

- [ ] **Step 5: Commit**

```bash
git add src/knowledge_proxy/sources/wiki/__init__.py src/knowledge_proxy/sources/wiki/page.py tests/sources/wiki/test_page.py
git commit -m "feat(wiki): page model parsed once for index, tools and validator" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Wiki- und TEI-Config (`config.py`)

**Files:**
- Create: `src/knowledge_proxy/sources/wiki/config.py`
- Test: `tests/sources/wiki/test_config.py`

- [ ] **Step 1: Den fehlschlagenden Test schreiben**

`tests/sources/wiki/test_config.py`:
```python
import pytest
from pydantic import ValidationError

from knowledge_proxy.core.envelope import Trust
from knowledge_proxy.sources.wiki.config import TeiConfig, WikiConfig

BASE = {
    "type": "wiki",
    "purpose": "Facts.",
    "repo_url": "https://git.example/facts.git",
    "web_url": "https://git.example/facts/src/branch/main/",
}


def test_wiki_defaults():
    cfg = WikiConfig(**BASE)
    assert (cfg.branch, cfg.trust, cfg.pull_ttl, cfg.smoke_query) == ("main", Trust.CURATED, 300.0, "ports")
    assert cfg.ignore == ["_*.md", "**/_*.md"]
    assert cfg.token_env is None and cfg.token_file is None
    assert WikiConfig(**BASE, pull_ttl="0s").pull_ttl == 0.0


@pytest.mark.parametrize(
    "override",
    [
        {"repo_url": "git@git.example:facts.git"},
        {"repo_url": "ext::sh -c touch% /tmp/x"},
        {"web_url": "git.example/facts"},
        {"branch": "-x"},
        {"branch": "main branch"},
        {"pull_ttl": "-1s"},
        {"mode": "pr_only"},
    ],
)
def test_wiki_rejects(override):
    with pytest.raises(ValidationError):
        WikiConfig(**{**BASE, **override})


def test_wiki_accepts_file_urls_for_tests():
    assert WikiConfig(**{**BASE, "repo_url": "file:///tmp/remote.git"}).repo_url.startswith("file://")


def test_tei_defaults():
    cfg = TeiConfig(embed_url="http://tei:30008", rerank_url="http://tei:30009")
    assert (cfg.batch_size, cfg.max_concurrent, cfg.rerank_candidates, cfg.rerank_max_chars) == (32, 2, 20, 1000)
    assert (cfg.query_timeout, cfg.index_timeout) == (10.0, 120.0)


@pytest.mark.parametrize(
    "override",
    [
        {"batch_size": 0},
        {"max_concurrent": 0},
        {"query_timeout": "0s"},
        {"rerank_candidates": 1},
        {"rerank_max_chars": 10},
        {"embed_url": "tei:1"},
    ],
)
def test_tei_rejects(override):
    with pytest.raises(ValidationError):
        TeiConfig(**{"embed_url": "http://e", "rerank_url": "http://r", **override})
```

- [ ] **Step 2: Test laufen lassen, er muss scheitern**

Run: `uv run pytest tests/sources/wiki/test_config.py -q`
Expected: FAIL mit `ModuleNotFoundError: No module named 'knowledge_proxy.sources.wiki.config'`

- [ ] **Step 3: Implementierung**

Kein `mode`-Feld (v1 hat keine Write-Tools; `StrictModel` lehnt es ab, ein späteres Feld bricht nichts). Das Branch-Muster verbietet ein führendes `-` (keine Option für git).

`src/knowledge_proxy/sources/wiki/config.py`:
```python
"""Config models: a `[sources.<name>]` section with `type = "wiki"` and the optional top-level `[tei]`."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from knowledge_proxy.core.config import Duration, PositiveDuration, StrictModel
from knowledge_proxy.core.envelope import Trust


class TeiConfig(StrictModel):
    embed_url: str = Field(pattern=r"^https?://")
    rerank_url: str = Field(pattern=r"^https?://")
    batch_size: int = Field(32, ge=1, le=256)  # = max_client_batch_size of both TEI instances
    max_concurrent: int = Field(2, ge=1, le=16)  # per endpoint and per wiki source
    query_timeout: PositiveDuration = 10.0
    index_timeout: PositiveDuration = 120.0
    # Defaults sized for the current CPU reranker (~0.65 ms per token): 20 x 1000 chars ≈ 3 s.
    # Raise both with a faster reranker.
    rerank_candidates: int = Field(20, ge=2, le=200)  # FTS top N/2 plus vector top N/2
    rerank_max_chars: int = Field(1000, ge=20)  # each candidate text is cut to this length


class WikiConfig(StrictModel):
    type: Literal["wiki"]
    purpose: str
    repo_url: str = Field(pattern=r"^(https?|file)://")  # file:// for tests
    web_url: str = Field(pattern=r"^https?://")  # page URL = web_url + quoted path
    branch: str = Field("main", pattern=r"^[A-Za-z0-9._][A-Za-z0-9._/-]*$")
    token_env: str | None = None  # optional: a public repo needs no token
    token_file: str | None = None
    trust: Trust = Trust.CURATED
    pull_ttl: Duration = 300.0  # 0 = fetch before every call
    smoke_query: str = "ports"
    ignore: list[str] = ["_*.md", "**/_*.md"]  # globs (PurePosixPath.full_match): not indexed, not listed
```

- [ ] **Step 4: Test laufen lassen**

Run: `uv run pytest tests/sources/wiki/test_config.py -q`
Expected: `16 passed`

- [ ] **Step 5: Commit**

```bash
git add src/knowledge_proxy/sources/wiki/config.py tests/sources/wiki/test_config.py
git commit -m "feat(wiki): config models for wiki sources and the optional [tei] section" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Git-Isolation und Rename-Helfer (`repo.py`, Teil 1) mit Fixture-Remote

**Files:**
- Create: `src/knowledge_proxy/sources/wiki/repo.py`, `tests/sources/wiki/conftest.py`
- Test: `tests/sources/wiki/test_repo.py`

- [ ] **Step 1: Fixture und fehlschlagende Tests schreiben**

Das Fixture-Remote ist ein echtes Bare-Repo mit Arbeitsklon (beide Seitenformate, Draft, Umlaut-Dateiname, ignoriertes `_template.md`, ein Symlink aus dem Repo heraus, ein Rename-Commit). Test-git läuft mit derselben isolierten Umgebung plus Identität:

`tests/sources/wiki/conftest.py`:
```python
"""Wiki fixtures: a real git remote (bare repo plus working clone), driven by isolated git."""

import subprocess
from pathlib import Path

import pytest

from knowledge_proxy.sources.wiki.repo import GIT_BASE_ARGS, git_env

IDENTITY = ("-c", "user.name=Test", "-c", "user.email=test@example.invalid")

PAGES = {
    "README.md": "# Facts\n\n> Last updated: 2026-01-01\n\n**Purpose:** Index.\n\n- [Ports](homelab/ports.md)\n",
    "homelab/ports.md": (
        "# Ports used on the Mini\n\n> Last updated: 2026-09-01\n\n**Purpose:** Port registry.\n\n"
        "## Assigned Ports\n- **30008**: TEI embed\n- **30009**: TEI rerank\n"
    ),
    "homelab/network.md": "# Network\n\n## Reverse proxy\nnginx terminates TLS for all services.\n",
    "garden/apfelbaum-goldparmäne.md": (
        "# Apfelbaum Goldparmäne\n\n> Last updated: 2026-06-03\n\n"
        "## Facts\n- **Lage**: sonnig\n\n## Schnitt\nApfelbaum schneiden im späten Winter.\n"
    ),
    "garden/lavendel.md": (
        "---\ntype: plant\nupdated: 2026-06-03\ntags: [garten, staude]\nowner: tc\n---\n# Lavendel\n\n"
        "**Purpose:** Pflege.\n\n## Facts\n- **Lage**: sonnig\n- **Boden**: mager\n"
    ),
    "kitchen/weizensauerteig.md": (
        "# Weizensauerteig\n\n## Zutaten:\n- 100 g Mehl\n\n## Zubereitung:\nSauerteig ansetzen.\n"
    ),
    "drafts/idea.md": (
        "---\ntype: fact\nupdated: 2026-10-01\nstatus: draft\n---\n# Idea\n\n## Notes\nHalf-finished thought.\n"
    ),
    "_template.md": "# Template\n\n## Facts\n- **Key**: Value\n",
    "old-name.md": "# Renamed page\n\n## Body\nThis page moves.\n",
}


class Remote:
    """`url` is a bare repo; `work` is a clone used to change it."""

    def __init__(self, tmp_path: Path):
        self.bare = tmp_path / "remote.git"
        self.work = tmp_path / "work"
        self.url = self.bare.as_uri()
        self.outside = tmp_path / "outside-secret.md"
        self._env = git_env(tmp_path / "test-home")

    def git(self, *args: str, cwd: Path | None = None) -> str:
        result = subprocess.run(
            ["git", *GIT_BASE_ARGS, *IDENTITY, *args],
            cwd=cwd or self.work,
            env=self._env,
            check=True,
            capture_output=True,
        )
        return result.stdout.decode()

    def commit(self, message: str, files: dict[str, str] | None = None) -> str:
        for path, text in (files or {}).items():
            target = self.work / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "--quiet", "-m", message)
        self.git("push", "--quiet", "origin", "main")
        return self.git("rev-parse", "HEAD").strip()

    def rename(self, old: str, new: str) -> str:
        (self.work / new).parent.mkdir(parents=True, exist_ok=True)
        self.git("mv", old, new)
        self.git("commit", "--quiet", "-m", f"move {old}")
        self.git("push", "--quiet", "origin", "main")
        return self.git("rev-parse", "HEAD").strip()


@pytest.fixture
def remote(tmp_path) -> Remote:
    """Two commits: all PAGES plus a symlink leaving the repo, then old-name.md -> kitchen/new-name.md."""
    r = Remote(tmp_path)
    r.git("init", "--quiet", "--bare", "-b", "main", str(r.bare), cwd=tmp_path)
    r.git("init", "--quiet", "-b", "main", str(r.work), cwd=tmp_path)
    r.git("remote", "add", "origin", r.url)
    r.outside.write_text("# Secret\n\n## Data\noutside the repo\n", encoding="utf-8")
    (r.work / "escape.md").symlink_to(r.outside)
    r.commit("initial pages", PAGES)
    r.rename("old-name.md", "kitchen/new-name.md")
    return r
```

Die Tests prüfen die Isolation gegen einen kleinen HTTP-Server, der `Authorization` mitschreibt und mit 401 antwortet, sowie einen feindlichen Credential-Helper (ohne Isolation läuft er, geprüft):

`tests/sources/wiki/test_repo.py`:
```python
import base64
import logging
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from knowledge_proxy.sources.wiki.repo import Git, GitError, auth_header, follow_rename, git_env, parse_renames

TOKEN = "SECRET-TOKEN-123"
BASIC = "Basic " + base64.b64encode(f"kp:{TOKEN}".encode()).decode()


# --- isolation ------------------------------------------------------------------------------


def test_auth_header_is_basic_with_kp_user():
    assert auth_header(TOKEN) == f"Authorization: {BASIC}"


def test_git_env_is_built_from_scratch(monkeypatch, tmp_path):
    monkeypatch.setenv("GIT_DIR", "/elsewhere")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/hostile")
    env = git_env(tmp_path)
    assert set(env) == {"PATH", "HOME", "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL", "GIT_TERMINAL_PROMPT", "LC_ALL"}
    assert (env["HOME"], env["GIT_CONFIG_GLOBAL"], env["GIT_TERMINAL_PROMPT"]) == (str(tmp_path), "/dev/null", "0")
    with_token = git_env(tmp_path, TOKEN)
    assert with_token["GIT_CONFIG_COUNT"] == "1"
    assert with_token["GIT_CONFIG_KEY_0"] == "http.extraHeader"
    assert with_token["GIT_CONFIG_VALUE_0"] == f"Authorization: {BASIC}"


class Recorder(BaseHTTPRequestHandler):
    seen: list[tuple[str, str | None]] = []

    def do_GET(self):
        self.seen.append((self.path, self.headers.get("Authorization")))
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="forgejo"')
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture
def http_401():
    Recorder.seen = []
    server = HTTPServer(("127.0.0.1", 0), Recorder)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/tc/facts.git", Recorder.seen
    server.shutdown()


async def test_token_arrives_as_basic_header_and_no_credential_helper_runs(http_401, tmp_path, monkeypatch):
    url, seen = http_401
    marker = tmp_path / "helper-ran"
    hostile = tmp_path / "hostile.gitconfig"
    hostile.write_text(f"[credential]\n\thelper = !touch {marker}\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(hostile))  # what the process environment might carry
    home = tmp_path / "git-home"
    home.mkdir()
    (home / ".gitconfig").write_text(hostile.read_text())
    with pytest.raises(GitError) as exc:
        await Git(home, TOKEN).run("ls-remote", url)
    assert str(exc.value) == "git ls-remote failed (exit 128)"
    assert seen[0] == ("/tc/facts.git/info/refs?service=git-upload-pack", BASIC)
    assert not marker.exists()


async def test_git_errors_are_generic_and_stderr_goes_to_the_log(remote, tmp_path, caplog):
    caplog.set_level(logging.WARNING)
    with pytest.raises(GitError) as exc:
        await Git(tmp_path / "home").run("rev-parse", "--verify", "no-such-ref", cwd=remote.work)
    assert str(exc.value) == "git rev-parse failed (exit 128)"
    assert "no-such-ref" not in str(exc.value)
    assert "fatal" in caplog.text


async def test_timeout_kills_git_and_its_http_helper(tmp_path):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()  # accepts connections, never answers
    try:
        url = f"http://127.0.0.1:{listener.getsockname()[1]}/repo.git"
        with pytest.raises(GitError) as exc:
            await Git(tmp_path / "home").run("ls-remote", url, timeout=0.5)
        assert str(exc.value) == "git ls-remote timed out"
        conn, _ = listener.accept()  # the connection of git-remote-http
        conn.settimeout(5)
        while conn.recv(4096):  # EOF only once the helper is gone too
            pass
        conn.close()
    finally:
        listener.close()


# --- renames --------------------------------------------------------------------------------


def test_parse_renames_newest_wins():
    raw = b"R100\0b.md\0c.md\0R098\0a.md\0b.md\0\nR090\0a.md\0old.md\0"
    assert parse_renames(raw) == {"b.md": "c.md", "a.md": "b.md"}
    assert parse_renames(b"") == {}


def test_follow_rename_needs_an_existing_target():
    renames = {"a.md": "b.md", "b.md": "c.md", "x.md": "gone.md", "p.md": "q.md", "q.md": "p.md"}
    assert follow_rename("a.md", renames, lambda p: p == "c.md") == "c.md"
    assert follow_rename("a.md", renames, lambda p: p in {"b.md", "c.md"}) == "b.md"
    assert follow_rename("x.md", renames, lambda p: False) is None
    assert follow_rename("p.md", renames, lambda p: False) is None  # cycle
    assert follow_rename("unknown.md", renames, lambda p: True) is None
```

- [ ] **Step 2: Tests laufen lassen, sie müssen scheitern**

Run: `uv run pytest tests/sources/wiki/test_repo.py -q`
Expected: FAIL mit `ModuleNotFoundError: No module named 'knowledge_proxy.sources.wiki.repo'`

- [ ] **Step 3: Implementierung**

`auth_header`, `git_env`, `GIT_BASE_ARGS`, `RENAME_LOG_ARGS`, `parse_renames` und `follow_rename` sind verifiziert und werden von Plan 3 (Validator, Migration) importiert: Namen, Signaturen und Semantik nicht ändern. `Git.run` startet git in einer eigenen Prozessgruppe und beendet bei Timeout oder Abbruch die ganze Gruppe (`os.killpg`, sonst liefe `git-remote-http` weiter und `wait()` hinge); Fehlertexte sind generisch, stderr steht nur im Log.

`src/knowledge_proxy/sources/wiki/repo.py`:
```python
"""Git access for a wiki: an isolated git runner and a read-only mirror (clone, fetch, hard reset).

Every git call runs with a clean environment (no system/global config, no prompts, own HOME) and
`-c credential.helper=`, so git never falls back to other credentials. The token travels only as
`http.extraHeader` through GIT_CONFIG_* variables: never in a URL, `.git/config` or the argv, and
never to another host (`http.followRedirects=false`).
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import logging
import os
import signal
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger(__name__)

FETCH_TIMEOUT = 15.0  # default for every git call except clone
MAX_STDERR = 300


def auth_header(token: str) -> str:
    """HTTP header git sends to the wiki remote. Forgejo accepts the token as Basic password."""
    return "Authorization: Basic " + base64.b64encode(f"kp:{token}".encode()).decode()


def git_env(home: Path, token: str | None = None) -> dict[str, str]:
    """A clean environment for every git call: no system/global config, no prompts, own HOME.

    The token travels only as `http.extraHeader` via GIT_CONFIG_* variables, never in a URL,
    `.git/config` or the argument list. Use together with `-c credential.helper=`.
    """
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(home),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
        "LC_ALL": "C",
    }
    if token:
        env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="http.extraHeader", GIT_CONFIG_VALUE_0=auth_header(token))
    return env


GIT_BASE_ARGS = ("-c", "credential.helper=", "-c", "core.quotePath=false", "-c", "http.followRedirects=false")
RENAME_LOG_ARGS = ("log", "-M", "--diff-filter=R", "--name-status", "-z", "--format=", "HEAD")


def parse_renames(raw: bytes) -> dict[str, str]:
    """Output of `git <RENAME_LOG_ARGS>` (newest first) -> {old path: new path}; newest wins."""
    tokens = [t for t in raw.decode("utf-8", errors="replace").split("\0") if t.strip()]
    renames: dict[str, str] = {}
    i = 0
    while i + 2 < len(tokens):
        status, old, new = tokens[i].strip(), tokens[i + 1], tokens[i + 2]
        if status.startswith("R"):
            renames.setdefault(old, new)
            i += 3
        else:
            i += 1
    return renames


def follow_rename(path: str, renames: dict[str, str], exists: Callable[[str], bool]) -> str | None:
    """Follow old -> new chains; return a path that exists at HEAD, or None."""
    seen = {path}
    current = path
    while current in renames:
        current = renames[current]
        if current in seen:
            return None
        seen.add(current)
        if exists(current):
            return current
    return None


class GitError(Exception):
    """A git command failed. The message is generic; git's stderr goes to the log only."""


class Git:
    """Runs git with the isolated environment (`git_env` plus `GIT_BASE_ARGS`)."""

    def __init__(self, home: Path, token: str | None = None):
        self.home = home
        self._env = git_env(home, token)

    async def run(self, *args: str, cwd: Path | None = None, timeout: float = FETCH_TIMEOUT) -> bytes:
        command = args[0]
        try:
            self.home.mkdir(parents=True, exist_ok=True)
            proc = await asyncio.create_subprocess_exec(
                "git",
                *GIT_BASE_ARGS,
                *args,
                cwd=cwd,
                env=self._env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True,  # own process group: a kill also reaches git-remote-http
            )
        except OSError as exc:
            log.warning("git %s could not start: %r", command, exc)
            raise GitError(f"git {command} could not start") from None
        try:
            async with asyncio.timeout(timeout):
                out, err = await proc.communicate()
        except TimeoutError:
            log.warning("git %s timed out after %g s", command, timeout)
            raise GitError(f"git {command} timed out") from None
        finally:
            if proc.returncode is None:  # timeout or cancellation: never leave git or its helpers running
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                await proc.wait()
        if proc.returncode != 0:
            detail = " ".join(err.decode("utf-8", errors="replace").split())[:MAX_STDERR]
            log.warning("git %s failed (exit %s): %s", command, proc.returncode, detail)
            raise GitError(f"git {command} failed (exit {proc.returncode})")
        return out
```

- [ ] **Step 4: Tests laufen lassen**

Run: `uv run pytest tests/sources/wiki/test_repo.py -q`
Expected: `7 passed`

- [ ] **Step 5: Commit**

```bash
git add src/knowledge_proxy/sources/wiki/repo.py tests/sources/wiki/conftest.py tests/sources/wiki/test_repo.py
git commit -m "feat(wiki): isolated git runner, auth header and rename helpers" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Lese-Spiegel (`WikiMirror`)

**Files:**
- Modify: `src/knowledge_proxy/sources/wiki/repo.py` (Imports, Anhang)
- Test: `tests/sources/wiki/test_repo.py` (Imports, Anhang)

- [ ] **Step 1: Die fehlschlagenden Tests schreiben**

In `tests/sources/wiki/test_repo.py` den Import-Block ersetzen:

Alt:
```python
import base64
import logging
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from knowledge_proxy.sources.wiki.repo import Git, GitError, auth_header, follow_rename, git_env, parse_renames
```
Neu:
```python
import asyncio
import base64
import logging
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from knowledge_proxy.sources.wiki.repo import (
    Git,
    GitError,
    WikiMirror,
    auth_header,
    follow_rename,
    git_env,
    parse_renames,
)
```

und am Dateiende anhängen (zwei Leerzeilen Abstand):

```python
# --- mirror ---------------------------------------------------------------------------------


class RecordingGit(Git):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.calls: list[str] = []

    async def run(self, *args, **kwargs):
        self.calls.append(args[0])
        return await super().run(*args, **kwargs)


def mirror(tmp_path, url, ttl=60.0, token=None, directory="mirror"):
    git = RecordingGit(tmp_path / "git-home", token)
    return WikiMirror("facts_wiki", url, "main", tmp_path / directory, git, ttl)


async def test_token_is_neither_in_argv_nor_in_git_config(remote, tmp_path, monkeypatch):
    calls = []
    original = asyncio.create_subprocess_exec

    async def spy(*args, **kwargs):
        calls.append((args, kwargs["env"]))
        return await original(*args, **kwargs)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spy)
    m = mirror(tmp_path, remote.url, token=TOKEN)
    await m.ensure()
    assert m.head is not None
    encoded = BASIC.split()[1]
    for args, env in calls:
        assert not any(TOKEN in a or encoded in a for a in args)
        assert "http.followRedirects=false" in args  # the header never follows a redirect to another host
        assert env["GIT_CONFIG_VALUE_0"] == f"Authorization: {BASIC}"
    config = (m.directory / ".git" / "config").read_text()
    assert TOKEN not in config and encoded not in config


async def test_first_ensure_clones(remote, tmp_path):
    m = mirror(tmp_path, remote.url)
    await m.ensure()
    assert m.head == remote.git("rev-parse", "HEAD").strip()
    assert (m.error, m.git.calls) == (None, ["clone", "rev-parse"])
    assert m.last_sync is not None
    assert (m.directory / "garden" / "apfelbaum-goldparmäne.md").is_file()


async def test_ttl_gates_fetches(remote, tmp_path):
    m = mirror(tmp_path, remote.url, ttl=60)
    await m.ensure()
    await m.ensure()
    assert m.git.calls.count("fetch") == 0
    m.ttl = 0
    await m.ensure()
    assert m.git.calls.count("fetch") == 1


async def test_parallel_callers_wait_for_one_fetch(remote, tmp_path):
    await mirror(tmp_path, remote.url).ensure()
    m = mirror(tmp_path, remote.url)  # a restarted process: reuses the clone, then fetches
    await asyncio.gather(*(m.ensure() for _ in range(5)))
    assert m.git.calls.count("fetch") == 1
    assert m.git.calls.count("clone") == 0


async def test_new_commits_arrive(remote, tmp_path):
    m = mirror(tmp_path, remote.url, ttl=0)
    await m.ensure()
    head = remote.commit("add a page", {"homelab/new.md": "# New\n"})
    await m.ensure()
    assert m.head == head
    assert (m.directory / "homelab" / "new.md").is_file()


async def test_dead_remote_keeps_the_last_good_state(remote, tmp_path):
    m = mirror(tmp_path, remote.url, ttl=0)
    await m.ensure()
    await m.ensure()  # a successful fetch writes FETCH_HEAD
    head, synced = m.head, m.last_sync
    remote.bare.rename(remote.bare.with_name("gone.git"))
    await m.ensure()
    assert (m.head, m.last_sync, m.error) == (head, synced, "git fetch failed (exit 128)")
    restarted = mirror(tmp_path, remote.url)
    await restarted.ensure()
    assert restarted.head == head
    assert restarted.error == "git fetch failed (exit 128)"
    assert restarted.last_sync is not None  # time of the last fetch, from FETCH_HEAD


async def test_defective_clone_is_replaced(remote, tmp_path):
    await mirror(tmp_path, remote.url).ensure()
    (tmp_path / "mirror" / ".git" / "HEAD").write_text("garbage\n")
    m = mirror(tmp_path, remote.url)
    await m.ensure()
    assert "clone" in m.git.calls
    assert (m.head, m.error) == (remote.git("rev-parse", "HEAD").strip(), None)


async def test_changed_repo_url_clones_again(remote, tmp_path):
    await mirror(tmp_path, remote.url).ensure()
    other = tmp_path / "other.git"
    remote.git("clone", "--quiet", "--bare", str(remote.bare), str(other), cwd=tmp_path)
    m = mirror(tmp_path, other.as_uri())
    await m.ensure()
    assert "clone" in m.git.calls
    assert remote.git("config", "--get", "remote.origin.url", cwd=m.directory).strip() == other.as_uri()


async def test_failed_clone_is_retried_after_the_ttl(tmp_path):
    m = mirror(tmp_path, (tmp_path / "missing.git").as_uri(), ttl=60)
    await m.ensure()
    assert (m.head, m.error) == (None, "git clone failed (exit 128)")
    await m.ensure()
    assert m.git.calls == ["clone"]
    m.ttl = 0
    await m.ensure()
    assert m.git.calls == ["clone", "clone"]


async def test_renames_come_from_history_once_per_head(remote, tmp_path):
    m = mirror(tmp_path, remote.url)
    assert await m.renames() == {}  # no clone yet
    await m.ensure()
    assert await m.renames() == {"old-name.md": "kitchen/new-name.md"}
    await m.renames()
    assert m.git.calls.count("log") == 1
```

- [ ] **Step 2: Tests laufen lassen, sie müssen scheitern**

Run: `uv run pytest tests/sources/wiki/test_repo.py -q`
Expected: FAIL mit `ImportError: cannot import name 'WikiMirror'`

- [ ] **Step 3: Implementierung**

Ablauf von `ensure()`: TTL-Prüfung ohne Lock, im Lock erneut prüfen, dann Sync; der Zeitpunkt des Versuchs wird erst am Ende gesetzt, damit Aufrufer, die während eines Pulls kommen, auf ihn warten. Ein abgebrochener Sync zählt nicht als Versuch. Das erste `ensure()` eines Prozesses übernimmt einen vorhandenen Clone nur, wenn `HEAD` und `origin/<branch>` auflösbar sind und `remote.origin.url` gleich `repo_url` ist; sonst löschen und neu klonen. `last_sync` eines übernommenen Clones kommt aus `.git/FETCH_HEAD` (letzter erfolgreicher Fetch des früheren Prozesses).

In `src/knowledge_proxy/sources/wiki/repo.py` den Import-Block ersetzen:

Alt:
```python
import asyncio
import base64
import contextlib
import logging
import os
import signal
from collections.abc import Callable
from pathlib import Path
```
Neu:
```python
import asyncio
import base64
import contextlib
import logging
import os
import shutil
import signal
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
```

und am Dateiende anhängen (zwei Leerzeilen Abstand):

```python
CLONE_TIMEOUT = 120.0


def _fetched_at(directory: Path) -> datetime | None:
    try:
        return datetime.fromtimestamp((directory / ".git" / "FETCH_HEAD").stat().st_mtime, timezone.utc)
    except OSError:
        return None


class WikiMirror:
    """Read-only mirror of one wiki repo. `ensure()` pulls at most once per `ttl` and never raises."""

    def __init__(self, name: str, repo_url: str, branch: str, directory: Path, git: Git, ttl: float):
        self.name = name
        self.repo_url = repo_url
        self.branch = branch
        self.directory = directory
        self.git = git
        self.ttl = ttl
        self.head: str | None = None  # commit served now; None until the first successful sync
        self.last_sync: datetime | None = None  # last successful fetch (UTC)
        self.error: str | None = None  # generic text of the last failed sync, None after a success
        self._lock = asyncio.Lock()
        self._attempt: float | None = None  # monotonic time of the last finished attempt
        self._renames: tuple[str, dict[str, str]] | None = None

    def _due(self) -> bool:
        return self._attempt is None or time.monotonic() - self._attempt >= self.ttl

    async def ensure(self) -> None:
        if not self._due():
            return
        async with self._lock:  # concurrent callers wait for this one pull
            if not self._due():
                return
            try:
                await self._sync()
            except GitError as exc:
                self.error = str(exc)
                log.warning("%s: wiki sync failed: %s", self.name, exc)
            else:
                self.error = None
                self.last_sync = datetime.now(timezone.utc)
            self._attempt = time.monotonic()

    async def _sync(self) -> None:
        if self.head is None and not await self._adopt():
            await self._clone()
        else:
            await self.git.run("fetch", "--quiet", "origin", cwd=self.directory)
            await self.git.run("reset", "--quiet", "--hard", f"origin/{self.branch}", cwd=self.directory)
        self.head = (await self.git.run("rev-parse", "HEAD", cwd=self.directory)).decode().strip()

    async def _adopt(self) -> bool:
        """Reuse a clone left by an earlier run if it is intact and points at `repo_url`."""
        if not (self.directory / ".git").is_dir():
            return False
        try:
            url = await self.git.run("config", "--get", "remote.origin.url", cwd=self.directory)
            head = await self.git.run("rev-parse", "--verify", "HEAD", cwd=self.directory)
            await self.git.run("rev-parse", "--verify", f"origin/{self.branch}", cwd=self.directory)
        except GitError:
            return False
        if url.decode().strip() != self.repo_url:
            log.info("%s: repo_url changed, cloning again", self.name)
            return False
        self.head = head.decode().strip()
        self.last_sync = _fetched_at(self.directory)
        return True

    async def _clone(self) -> None:
        log.info("%s: cloning %s", self.name, self.repo_url)
        shutil.rmtree(self.directory, ignore_errors=True)  # a broken or foreign mirror is disposable
        try:
            self.directory.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise GitError(f"cannot create {self.directory.parent}") from exc
        await self.git.run(
            "clone", "--quiet", "--branch", self.branch, "--single-branch", "--", self.repo_url, str(self.directory),
            timeout=CLONE_TIMEOUT,
        )

    async def renames(self) -> dict[str, str]:
        """{old path: new path} from the history of HEAD; computed once per HEAD, {} on failure."""
        head = self.head
        if head is None:
            return {}
        if self._renames is None or self._renames[0] != head:
            try:
                raw = await self.git.run(*RENAME_LOG_ARGS, cwd=self.directory)
            except GitError:
                return {}
            self._renames = (head, parse_renames(raw))
        return self._renames[1]
```

- [ ] **Step 4: Tests laufen lassen**

Run: `uv run pytest tests/sources/wiki/test_repo.py -q`
Expected: `17 passed`

- [ ] **Step 5: Commit**

```bash
git add src/knowledge_proxy/sources/wiki/repo.py tests/sources/wiki/test_repo.py
git commit -m "feat(wiki): read-only mirror with TTL, single pull under lock, stale state and re-clone" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: Seiten laden (`pages.py`)

**Files:**
- Create: `src/knowledge_proxy/sources/wiki/pages.py`
- Test: `tests/sources/wiki/test_pages.py`

- [ ] **Step 1: Den fehlschlagenden Test schreiben**

`tests/sources/wiki/test_pages.py`:
```python
import pytest

from knowledge_proxy.sources.wiki.pages import is_ignored, load_pages

DEFAULT_IGNORE = ["_*.md", "**/_*.md"]


@pytest.mark.parametrize(
    "path,patterns,ignored",
    [
        ("_template.md", ["**/_*.md"], True),
        ("kitchen/_recipe_template.md", ["**/_*.md"], True),
        ("kitchen/_recipe_template.md", ["_*.md"], False),
        ("skill/SKILL.md", ["skill/**"], True),
        ("garden/lavendel.md", DEFAULT_IGNORE, False),
    ],
)
def test_is_ignored(path, patterns, ignored):
    assert is_ignored(path, patterns) is ignored


def test_load_pages_skips_git_symlinks_ignored_and_undecodable(remote):
    (remote.work / "broken.md").write_bytes(b"# Broken \xff\n")
    (remote.work / "notes.txt").write_text("not markdown")
    pages = load_pages(remote.work, DEFAULT_IGNORE)
    assert sorted(pages) == [
        "README.md",
        "drafts/idea.md",
        "garden/apfelbaum-goldparmäne.md",
        "garden/lavendel.md",
        "homelab/network.md",
        "homelab/ports.md",
        "kitchen/new-name.md",
        "kitchen/weizensauerteig.md",
    ]
    assert pages["garden/lavendel.md"].title == "Lavendel"
    assert "escape.md" not in pages and "_template.md" not in pages
```

- [ ] **Step 2: Test laufen lassen, er muss scheitern**

Run: `uv run pytest tests/sources/wiki/test_pages.py -q`
Expected: FAIL mit `ModuleNotFoundError: No module named 'knowledge_proxy.sources.wiki.pages'`

- [ ] **Step 3: Implementierung**

`is_ignored` und `load_pages` sind verifiziert und werden von Plan 3 importiert (unverändert lassen).

`src/knowledge_proxy/sources/wiki/pages.py`:
```python
"""Load all pages of a checked-out wiki."""

from __future__ import annotations

import logging
from pathlib import Path, PurePosixPath

from knowledge_proxy.sources.wiki.page import Page, parse_page

log = logging.getLogger(__name__)


def is_ignored(path: str, ignore: list[str]) -> bool:
    pure = PurePosixPath(path)
    return any(pure.full_match(pattern) for pattern in ignore)


def load_pages(root: Path, ignore: list[str]) -> dict[str, Page]:
    """Every `*.md` below root (no .git, no symlinks, no ignored globs), parsed, keyed by path."""
    pages: dict[str, Page] = {}
    for file in sorted(root.rglob("*.md")):
        rel = file.relative_to(root).as_posix()
        if rel.startswith(".git/") or file.is_symlink() or not file.is_file() or is_ignored(rel, ignore):
            continue
        try:
            text = file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            log.warning("skipping unreadable page %s: %r", rel, exc)
            continue
        pages[rel] = parse_page(rel, text)
    return pages
```

- [ ] **Step 4: Test laufen lassen**

Run: `uv run pytest tests/sources/wiki/test_pages.py -q`
Expected: `6 passed`

- [ ] **Step 5: Commit**

```bash
git add src/knowledge_proxy/sources/wiki/pages.py tests/sources/wiki/test_pages.py
git commit -m "feat(wiki): load all pages of a checkout (no .git, no symlinks, ignore globs)" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: Lexikalischer Index (`index.py`)

**Files:**
- Create: `src/knowledge_proxy/sources/wiki/index.py`
- Test: `tests/sources/wiki/test_index.py`

- [ ] **Step 1: Den fehlschlagenden Test schreiben**

`tests/sources/wiki/test_index.py`:
```python
import pytest

from knowledge_proxy.sources.wiki.index import SectionIndex, fts_query
from knowledge_proxy.sources.wiki.page import parse_page

PAGES = {
    "kitchen/weizensauerteig.md": "# Weizensauerteig\n\n## Zutaten:\n- Mehl\n\n## Zubereitung:\nSauerteig ansetzen.\n",
    "garden/apfelbaum-goldparmäne.md": "# Apfelbaum Goldparmäne\n\n## Facts\n- **Lage**: sonnig\n",
    "garden/lavendel.md": "---\ntags: [staude]\n---\n# Lavendel\n\n## Facts\n- **Lage**: sonnig\n",
    "homelab/ports.md": "# Ports\n\nIntro text.\n\n## Assigned Ports\n- **30008**: TEI\n",
}


@pytest.fixture
def index():
    return SectionIndex({path: parse_page(path, text) for path, text in PAGES.items()})


def paths(index, ids):
    return [index.sections[i][0].path for i in ids]


def test_sections_are_the_index_units(index):
    assert [(p.path, s.heading) for p, s in index.sections] == [
        ("kitchen/weizensauerteig.md", "Zutaten:"),
        ("kitchen/weizensauerteig.md", "Zubereitung:"),
        ("garden/apfelbaum-goldparmäne.md", "Facts"),
        ("garden/lavendel.md", "Facts"),
        ("homelab/ports.md", ""),
        ("homelab/ports.md", "Assigned Ports"),
    ]


def test_trigrams_find_parts_of_words(index):
    assert set(paths(index, index.search("teig", 10))) == {"kitchen/weizensauerteig.md"}


def test_diacritics_are_folded(index):
    assert paths(index, index.search("parmane", 10)) == ["garden/apfelbaum-goldparmäne.md"]


def test_title_outranks_body(index):
    assert paths(index, index.search("ports", 10))[0] == "homelab/ports.md"
    assert paths(index, index.search("staude", 10)) == ["garden/lavendel.md"]  # tags are indexed


@pytest.mark.parametrize("query", ['AND OR NOT ( "', 'teig") OR body:*', "NEAR(a b)", "a b", ""])
def test_fts_syntax_is_neutralized(index, query):
    index.search(query, 10)  # never raises


def test_fts_query_quotes_words():
    assert fts_query('Sauer"teig NOT ab') == '"Sauer""teig" OR "NOT"'
    assert fts_query("a b") == ""


def test_limit(index):
    assert len(index.search("sonnig", 1)) == 1
```

- [ ] **Step 2: Test laufen lassen, er muss scheitern**

Run: `uv run pytest tests/sources/wiki/test_index.py -q`
Expected: FAIL mit `ModuleNotFoundError: No module named 'knowledge_proxy.sources.wiki.index'`

- [ ] **Step 3: Implementierung**

Einheit ist der H2-Abschnitt (das Intro vor dem ersten H2 hat die Überschrift `""`); die Ids sind Positionen in `sections`, `search` liefert sie in BM25-Reihenfolge.

`src/knowledge_proxy/sources/wiki/index.py`:
```python
"""Lexical index: SQLite FTS5 with the trigram tokenizer over the H2 sections of all pages."""

from __future__ import annotations

import sqlite3

from knowledge_proxy.sources.wiki.page import Page, Section


def fts_query(text: str) -> str:
    """User text -> FTS5 expression: every word (>= 3 chars, the trigram minimum) quoted, joined by OR.

    Quoting turns FTS syntax (AND, OR, NOT, parentheses, quotes, column filters) into plain text.
    """
    words = [w.replace('"', '""') for w in text.split() if len(w) >= 3]
    return " OR ".join(f'"{w}"' for w in words)


class SectionIndex:
    """In-memory and rebuilt per HEAD (milliseconds for a few hundred pages). Ids index `sections`."""

    def __init__(self, pages: dict[str, Page]):
        self.pages = pages
        self.sections: list[tuple[Page, Section]] = [(page, s) for page in pages.values() for s in page.sections]
        self._db = sqlite3.connect(":memory:")
        self._db.execute(
            "CREATE VIRTUAL TABLE sections USING fts5(path, title, heading, tags, body, "
            "tokenize='trigram remove_diacritics 1')"
        )
        self._db.executemany(
            "INSERT INTO sections (rowid, path, title, heading, tags, body) VALUES (?, ?, ?, ?, ?, ?)",
            [
                (i, page.path, page.title or "", s.heading, " ".join(page.tags), s.text)
                for i, (page, s) in enumerate(self.sections)
            ],
        )

    def search(self, query: str, limit: int) -> list[int]:
        """Section ids, best first (BM25 with weights path 1, title 5, heading 3, tags 2, body 1)."""
        expr = fts_query(query)
        if not expr:
            return []
        rows = self._db.execute(
            "SELECT rowid FROM sections WHERE sections MATCH ? "
            "ORDER BY bm25(sections, 1.0, 5.0, 3.0, 2.0, 1.0) LIMIT ?",
            (expr, limit),
        ).fetchall()
        return [row[0] for row in rows]
```

- [ ] **Step 4: Test laufen lassen**

Run: `uv run pytest tests/sources/wiki/test_index.py -q`
Expected: `11 passed`

- [ ] **Step 5: Commit**

```bash
git add src/knowledge_proxy/sources/wiki/index.py tests/sources/wiki/test_index.py
git commit -m "feat(wiki): FTS5 trigram index over sections with injection-safe queries" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 8: TEI-Client, Embedding-Cache, Vektoren (`semantic.py`) mit Fake-TEI

**Files:**
- Create: `src/knowledge_proxy/sources/wiki/semantic.py`
- Modify: `tests/sources/wiki/conftest.py` (Kopf, Anhang)
- Test: `tests/sources/wiki/test_semantic.py`

- [ ] **Step 1: Fake-TEI und fehlschlagende Tests schreiben**

Der Fake-TEI läuft über `httpx2.MockTransport` mit den Formen und Grenzen von TEI 1.9 (mehr als 32 Texte → 422). Seine Embeddings bilden Wörter eines „Konzepts“ auf denselben Vektor ab, so landen „apple tree pruning“ und „Apfelbaum schneiden“ beieinander. In `tests/sources/wiki/conftest.py` den Kopf ersetzen:

Alt:
```python
"""Wiki fixtures: a real git remote (bare repo plus working clone), driven by isolated git."""

import subprocess
from pathlib import Path

import pytest

from knowledge_proxy.sources.wiki.repo import GIT_BASE_ARGS, git_env
```
Neu:
```python
"""Wiki fixtures: a real git remote and a fake TEI (httpx2.MockTransport) with TEI's shapes and limits."""

import asyncio
import json
import math
import subprocess
from pathlib import Path

import httpx2
import pytest

from knowledge_proxy.sources.wiki.config import TeiConfig
from knowledge_proxy.sources.wiki.index import SectionIndex
from knowledge_proxy.sources.wiki.page import parse_page
from knowledge_proxy.sources.wiki.repo import GIT_BASE_ARGS, git_env
from knowledge_proxy.sources.wiki.semantic import EmbeddingCache, Semantic, TeiClient
```

und am Dateiende anhängen (zwei Leerzeilen Abstand):

```python
@pytest.fixture
def index() -> SectionIndex:
    """SectionIndex over PAGES (without the template), no git involved."""
    return SectionIndex({p: parse_page(p, t) for p, t in PAGES.items() if not p.startswith("_")})


# Words of one "concept" share a vector, so "apple tree pruning" and "Apfelbaum schneiden" match.
CONCEPTS = {"apple": 0, "apfel": 0, "pruning": 0, "schneiden": 0, "proxy": 1, "nginx": 1, "teig": 2, "bread": 2}


def concept_vector(text: str) -> list[float]:
    vector = [0.0] * 4
    for word, dim in CONCEPTS.items():
        if word in text.lower():
            vector[dim] = 1.0
    if not any(vector):
        vector[3] = 1.0
    norm = math.sqrt(sum(x * x for x in vector))
    return [x / norm for x in vector]


class FakeTei:
    """/info, /embed and /rerank like TEI 1.9 (batch limit 32 -> HTTP 422), recording every request."""

    def __init__(self):
        self.requests: list[tuple[str, int]] = []  # (endpoint, number of texts)
        self.active = self.max_active = 0
        self.delay = 0.0
        self.down: set[str] = set()  # endpoints answering 503
        self.reply = None  # if set: the JSON body of every embed/rerank answer (malformed on purpose)
        self.score = lambda query, text: math.sumprod(concept_vector(query), concept_vector(text))

    async def handler(self, request: httpx2.Request) -> httpx2.Response:
        endpoint = request.url.path.strip("/")
        if endpoint == "info":
            self.requests.append(("info", 0))
            return httpx2.Response(200, json={"model_id": "fake/bge-m3", "max_client_batch_size": 32})
        body = json.loads(request.content)
        texts = body["inputs"] if endpoint == "embed" else body["texts"]
        self.requests.append((endpoint, len(texts)))
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            await asyncio.sleep(self.delay)
        finally:
            self.active -= 1
        if endpoint in self.down:
            return httpx2.Response(503)
        if self.reply is not None:
            return httpx2.Response(200, json=self.reply)
        if len(texts) > 32:
            error = f"batch size {len(texts)} > maximum allowed batch size 32"
            return httpx2.Response(422, json={"error": error, "error_type": "Validation"})
        if endpoint == "embed":
            return httpx2.Response(200, json=[concept_vector(t) for t in texts])
        scores = [self.score(body["query"], t) for t in texts]
        order = sorted(range(len(texts)), key=lambda i: -scores[i])
        return httpx2.Response(200, json=[{"index": i, "score": scores[i]} for i in order])

    def count(self, endpoint: str) -> int:
        return sum(1 for e, _ in self.requests if e == endpoint)


@pytest.fixture
def fake_tei() -> FakeTei:
    return FakeTei()


@pytest.fixture
def make_semantic(tmp_path, fake_tei):
    """Factory: `make_semantic(**tei_overrides)` -> Semantic talking to `fake_tei`, cache in tmp_path."""
    made = []

    def make(cache=None, **overrides):
        cfg = TeiConfig(**{"embed_url": "http://tei:30008", "rerank_url": "http://tei:30009", **overrides})
        client = TeiClient(cfg, transport=httpx2.MockTransport(fake_tei.handler))
        semantic = Semantic(cfg, client, EmbeddingCache(cache or tmp_path / "embeddings.sqlite"))
        made.append(semantic)
        return semantic

    yield make
    for semantic in made:
        semantic.cache.close()
```

`tests/sources/wiki/test_semantic.py`:
```python
import asyncio
from array import array

import pytest

from knowledge_proxy.sources.wiki.semantic import EmbeddingCache, SemanticError, embed_text


async def test_embed_batches_and_concurrency(make_semantic, fake_tei):
    semantic = make_semantic(batch_size=8, max_concurrent=2)
    fake_tei.delay = 0.05
    vectors = await semantic.tei.embed([f"text {i}" for i in range(40)], timeout=5)
    assert len(vectors) == 40 and isinstance(vectors[0], array)
    assert [n for _, n in fake_tei.requests] == [8, 8, 8, 8, 8]
    assert fake_tei.max_active == 2


async def test_rerank_aligns_scores_across_batches(make_semantic, fake_tei):
    semantic = make_semantic()
    texts = ["Apfelbaum schneiden"] + ["something else"] * 39
    scores = await semantic.tei.rerank("apple tree pruning", texts, timeout=5)
    assert sorted(n for _, n in fake_tei.requests) == [8, 32]
    assert scores[0] == pytest.approx(1.0)
    assert max(scores[1:]) < 0.5


@pytest.mark.parametrize(
    "setup",
    [
        lambda fake: fake.down.add("embed"),  # 503
        lambda fake: setattr(fake, "delay", 1.0),  # slower than the timeout
    ],
)
async def test_tei_failures_become_semantic_errors(make_semantic, fake_tei, setup):
    setup(fake_tei)
    with pytest.raises(SemanticError) as exc:
        await make_semantic().tei.embed(["x"], timeout=0.2)
    assert str(exc.value) == "tei embed failed"


async def test_batch_size_above_the_server_limit_fails(make_semantic, fake_tei):
    with pytest.raises(SemanticError):
        await make_semantic(batch_size=64).tei.embed(["x"] * 40, timeout=5)
    assert fake_tei.requests == [("embed", 40)]


@pytest.mark.parametrize(
    "endpoint,reply",
    [
        ("embed", [[0.1]]),  # one vector for two texts
        ("embed", {"error": "x"}),
        ("embed", [["a", "b"], [1.0]]),
        ("rerank", [{"index": 5, "score": 1.0}]),
        ("rerank", [{"index": 0}]),
        ("rerank", "nope"),
    ],
)
async def test_unexpected_shapes_become_semantic_errors(make_semantic, fake_tei, endpoint, reply):
    fake_tei.reply = reply
    tei = make_semantic().tei
    with pytest.raises(SemanticError):
        if endpoint == "embed":
            await tei.embed(["a", "b"], 5)
        else:
            await tei.rerank("q", ["a"], 5)


async def test_model_is_fetched_once(make_semantic, fake_tei):
    semantic = make_semantic()
    assert await semantic.tei.model(5) == "fake/bge-m3"
    assert await semantic.tei.model(5) == "fake/bge-m3"
    assert fake_tei.count("info") == 1


async def test_fill_reuses_the_cache(make_semantic, fake_tei, index, tmp_path):
    first = make_semantic()
    first.use(index)
    await first.fill(index)
    assert len(first.vectors) == len(index.sections)
    embedded = sum(n for e, n in fake_tei.requests if e == "embed")
    assert embedded == len({embed_text(p, s) for p, s in index.sections})
    second = make_semantic()  # a restarted process: same cache file, new client
    second.use(index)
    await second.fill(index)
    assert len(second.vectors) == len(index.sections)
    assert fake_tei.count("embed") == 1  # no new embed request


def test_cache_key_includes_the_model(tmp_path):
    cache = EmbeddingCache(tmp_path / "c.sqlite")
    key = EmbeddingCache.key("model-a", "text")
    cache.put({key: array("f", [1.0, 0.0])})
    assert cache.get([key])[key].tolist() == [1.0, 0.0]
    assert cache.get([EmbeddingCache.key("model-b", "text")]) == {}
    cache.close()


async def test_nearest_crosses_languages(make_semantic, index):
    semantic = make_semantic()
    semantic.use(index)
    await semantic.fill(index)
    query = (await semantic.tei.embed(["apple tree pruning"], 5))[0]
    page, section = index.sections[semantic.nearest(query, 1)[0]]
    assert (page.path, section.heading) == ("garden/apfelbaum-goldparmäne.md", "Schnitt")


async def test_kick_starts_one_background_fill(make_semantic, fake_tei, index):
    semantic = make_semantic()
    semantic.use(index)
    fake_tei.delay = 0.05
    semantic.kick(60)
    task = semantic._task
    semantic.kick(60)
    assert semantic._task is task
    await task
    assert len(semantic.vectors) == len(index.sections)
    semantic.kick(0)
    assert semantic._task is task  # complete: nothing to do


async def test_failed_fill_is_retried_only_after_the_interval(make_semantic, fake_tei, index):
    semantic = make_semantic()
    semantic.use(index)
    fake_tei.down.add("embed")
    semantic.kick(60)
    await semantic._task
    failed = semantic._task
    semantic.kick(60)
    assert semantic._task is failed
    fake_tei.down.clear()
    semantic.kick(0)
    await semantic._task
    assert len(semantic.vectors) == len(index.sections)


async def test_stop_cancels_the_fill(make_semantic, fake_tei, index):
    semantic = make_semantic()
    semantic.use(index)
    fake_tei.delay = 10
    semantic.kick(60)
    await asyncio.sleep(0.05)
    await semantic.stop()
    assert semantic._task is None
    assert semantic.vectors == {}
```

- [ ] **Step 2: Tests laufen lassen, sie müssen scheitern**

Run: `uv run pytest tests/sources/wiki/test_semantic.py -q`
Expected: FAIL mit `ModuleNotFoundError: No module named 'knowledge_proxy.sources.wiki.semantic'` (beim Laden der conftest)

- [ ] **Step 3: Implementierung**

Jeder Fehler (Verbindung, HTTP-Status, Timeout, unerwartete Form) wird zu `SemanticError` mit generischem Text, Details stehen im Log. `embed`/`rerank` teilen die Texte in Batches von `batch_size`, höchstens `max_concurrent` Requests pro Endpunkt laufen gleichzeitig, ein `asyncio.timeout` begrenzt den ganzen Aufruf. Vektoren liegen als `array("f")` im Speicher (4 Byte pro Dimension); die Kosinus-Ähnlichkeit ist ein Skalarprodukt (`math.sumprod`), weil TEI normierte Vektoren liefert.

`src/knowledge_proxy/sources/wiki/semantic.py`:
```python
"""Semantic part of the wiki search: TEI client, on-disk embedding cache, section vectors.

Only active with a `[tei]` section. Embedding never blocks a query: vectors are filled in one
background task per index; a search uses the vectors that exist right now.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import heapq
import logging
import math
import sqlite3
import time
from array import array
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx2

from knowledge_proxy.sources.wiki.config import TeiConfig
from knowledge_proxy.sources.wiki.index import SectionIndex
from knowledge_proxy.sources.wiki.page import Page, Section

log = logging.getLogger(__name__)

Vector = array  # array("f"): 4 bytes per dimension instead of a Python float object


class SemanticError(Exception):
    """TEI failed. The message is generic; details go to the log. The search falls back to FTS."""


def embed_text(page: Page, section: Section) -> str:
    return "\n".join(part for part in (page.title or "", section.heading, section.text) if part)


def _vectors(data: Any, count: int) -> list[Vector]:
    if not isinstance(data, list) or len(data) != count:
        raise ValueError("unexpected embed result")
    return [array("f", row) for row in data]


def _scores(data: Any, count: int) -> list[float]:
    scores = {int(entry["index"]): float(entry["score"]) for entry in data}
    if sorted(scores) != list(range(count)):
        raise ValueError("unexpected rerank result")
    return [scores[i] for i in range(count)]


class TeiClient:
    """TEI over HTTP: batches of `batch_size`, at most `max_concurrent` requests per endpoint."""

    def __init__(self, config: TeiConfig, transport: httpx2.AsyncBaseTransport | None = None):
        self.config = config
        self._http = httpx2.AsyncClient(trust_env=False, transport=transport)
        self._slots = {name: asyncio.Semaphore(config.max_concurrent) for name in ("embed", "rerank")}
        self._model: str | None = None

    async def model(self, timeout: float) -> str:
        """`model_id` of the embedding server (part of the cache key), cached for the process."""
        if self._model is None:
            try:
                response = await self._http.get(f"{self.config.embed_url.rstrip('/')}/info", timeout=timeout)
                response.raise_for_status()
                self._model = str(response.json()["model_id"])
            except Exception as exc:
                log.warning("tei info failed: %r", exc)
                raise SemanticError("tei info failed") from exc
        return self._model

    async def embed(self, texts: list[str], timeout: float) -> list[Vector]:
        return await self._run("embed", "inputs", texts, {}, _vectors, timeout)

    async def rerank(self, query: str, texts: list[str], timeout: float) -> list[float]:
        """One score per text, aligned to `texts` (higher = more relevant)."""
        return await self._run("rerank", "texts", texts, {"query": query}, _scores, timeout)

    async def _run(
        self,
        endpoint: str,
        field: str,
        texts: list[str],
        extra: dict[str, Any],
        parse: Callable[[Any, int], list],
        timeout: float,
    ) -> list:
        base = self.config.embed_url if endpoint == "embed" else self.config.rerank_url
        url = f"{base.rstrip('/')}/{endpoint}"
        size = self.config.batch_size
        batches = [texts[i : i + size] for i in range(0, len(texts), size)]

        async def post(batch: list[str]) -> list:
            async with self._slots[endpoint]:
                response = await self._http.post(url, json={**extra, field: batch, "truncate": True}, timeout=timeout)
            response.raise_for_status()
            return parse(response.json(), len(batch))

        try:
            async with asyncio.timeout(timeout), asyncio.TaskGroup() as group:
                tasks = [group.create_task(post(batch)) for batch in batches]
        except Exception as exc:
            log.warning("tei %s failed: %r", endpoint, exc)
            raise SemanticError(f"tei {endpoint} failed") from exc
        return [value for task in tasks for value in task.result()]

    async def close(self) -> None:
        await self._http.aclose()


class EmbeddingCache:
    """SQLite file: key = sha256(model NUL embed text), data = float32 bytes. Opened on first use."""

    def __init__(self, path: Path):
        self.path = path
        self._db: sqlite3.Connection | None = None

    @staticmethod
    def key(model: str, text: str) -> str:
        return hashlib.sha256(f"{model}\0{text}".encode()).hexdigest()

    def _conn(self) -> sqlite3.Connection:
        if self._db is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._db = sqlite3.connect(self.path)
            self._db.execute("CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, data BLOB NOT NULL)")
        return self._db

    def get(self, keys: list[str]) -> dict[str, Vector]:
        found: dict[str, Vector] = {}
        db = self._conn()
        for key in set(keys):
            row = db.execute("SELECT data FROM vectors WHERE key = ?", (key,)).fetchone()
            if row is not None:
                vector = array("f")
                vector.frombytes(row[0])
                found[key] = vector
        return found

    def put(self, vectors: dict[str, Vector]) -> None:
        rows = [(key, vector.tobytes()) for key, vector in vectors.items()]
        with self._conn() as db:
            db.executemany("INSERT OR REPLACE INTO vectors VALUES (?, ?)", rows)

    def close(self) -> None:
        if self._db is not None:
            self._db.close()
            self._db = None


class Semantic:
    """Vectors of the current index, the background fill and the nearest-neighbour search."""

    def __init__(self, config: TeiConfig, tei: TeiClient, cache: EmbeddingCache):
        self.config = config
        self.tei = tei
        self.cache = cache
        self.vectors: dict[int, Vector] = {}  # section id of the current index -> vector
        self._index: SectionIndex | None = None
        self._task: asyncio.Task | None = None
        self._attempt: float | None = None  # monotonic start of the last fill

    def use(self, index: SectionIndex) -> None:
        """A new index (new HEAD): its vectors start empty; a running fill finishes and fills the cache."""
        self._index, self.vectors, self._attempt = index, {}, None

    def kick(self, interval: float) -> None:
        """Start one background fill if vectors are missing and the last attempt is `interval` old."""
        index = self._index
        if index is None or len(self.vectors) == len(index.sections):
            return
        if self._task is not None and not self._task.done():
            return
        if self._attempt is not None and time.monotonic() - self._attempt < interval:
            return
        self._attempt = time.monotonic()
        self._task = asyncio.create_task(self._fill_in_background(index))

    async def _fill_in_background(self, index: SectionIndex) -> None:
        try:
            await self.fill(index)
        except SemanticError:
            pass  # logged by the client; the next kick after the interval retries
        except Exception:
            log.exception("embedding fill failed")

    async def fill(self, index: SectionIndex) -> None:
        """Vectors for every section of `index`: cached ones from disk, the missing ones from TEI."""
        timeout = self.config.index_timeout
        model = await self.tei.model(timeout)
        texts = [embed_text(page, section) for page, section in index.sections]
        keys = [EmbeddingCache.key(model, text) for text in texts]
        known = self.cache.get(keys)
        missing = {key: text for key, text in zip(keys, texts) if key not in known}  # identical texts once
        if missing:
            fresh = dict(zip(missing, await self.tei.embed(list(missing.values()), timeout)))
            self.cache.put(fresh)
            known.update(fresh)
        if index is self._index:
            self.vectors = {i: known[key] for i, key in enumerate(keys)}
            log.info("embedded %d sections (%d new)", len(keys), len(missing))

    def nearest(self, vector: Vector, k: int) -> list[int]:
        """Section ids with the highest cosine similarity (TEI vectors are normalized: dot product)."""
        scored = ((math.sumprod(vector, v), i) for i, v in self.vectors.items() if len(v) == len(vector))
        return [i for _, i in heapq.nlargest(k, scored)]

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        await self.tei.close()
        self.cache.close()
```

- [ ] **Step 4: Tests laufen lassen**

Run: `uv run pytest tests/sources/wiki/test_semantic.py -q`
Expected: `18 passed`

- [ ] **Step 5: Alle Wiki-Tests laufen lassen**

Run: `uv run pytest tests/sources/wiki -q`
Expected: `73 passed`

- [ ] **Step 6: Commit**

```bash
git add src/knowledge_proxy/sources/wiki/semantic.py tests/sources/wiki/conftest.py tests/sources/wiki/test_semantic.py
git commit -m "feat(wiki): TEI client with batching and limits, embedding cache, section vectors" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 9: Hybride Suche (`search.py`)

**Files:**
- Create: `src/knowledge_proxy/sources/wiki/search.py`
- Test: `tests/sources/wiki/test_search.py`

- [ ] **Step 1: Den fehlschlagenden Test schreiben**

`tests/sources/wiki/test_search.py`:
```python
from knowledge_proxy.sources.wiki.search import hybrid_search, snippet


def paths(hits):
    return [hit.page.path for hit in hits]


async def filled(make_semantic, index, **overrides):
    semantic = make_semantic(**overrides)
    semantic.use(index)
    await semantic.fill(index)
    return semantic


async def test_without_tei_fts_only_and_no_notice(index):
    hits, notices = await hybrid_search("sonnig", 10, index, None)
    assert set(paths(hits)) == {"garden/lavendel.md", "garden/apfelbaum-goldparmäne.md"}
    assert notices == []


async def test_one_hit_per_page_with_its_best_section(index):
    hits, _ = await hybrid_search("Sauerteig", 10, index, None)
    assert paths(hits) == ["kitchen/weizensauerteig.md"]
    assert hits[0].section.heading == "Zubereitung:"


async def test_limit_counts_pages(index):
    hits, _ = await hybrid_search("sonnig", 1, index, None)
    assert len(hits) == 1


async def test_cross_language_hit(make_semantic, index, fake_tei):
    semantic = await filled(make_semantic, index)
    hits, notices = await hybrid_search("apple tree pruning", 10, index, semantic)
    assert paths(hits)[0] == "garden/apfelbaum-goldparmäne.md"
    assert hits[0].section.heading == "Schnitt"
    assert notices == []
    assert fake_tei.count("rerank") == 1


async def test_the_reranker_decides_the_order(make_semantic, index, fake_tei):
    # 40 candidates: with the default 20 (vector top 10), network.md is not among the vector candidates
    semantic = await filled(make_semantic, index, rerank_candidates=40)
    fake_tei.score = lambda query, text: 1.0 if text.startswith("Network") else 0.0
    hits, _ = await hybrid_search("sonnig", 10, index, semantic)
    assert paths(hits)[0] == "homelab/network.md"  # no lexical match: a vector candidate, put first by rerank


async def test_candidates_are_split_between_fts_and_vectors(make_semantic, index, fake_tei):
    semantic = await filled(make_semantic, index, rerank_candidates=4)
    await hybrid_search("sonnig", 10, index, semantic)
    assert fake_tei.requests[-1] == ("rerank", 4)  # 2 FTS + 2 vector candidates, none shared


async def test_rerank_texts_are_cut_to_rerank_max_chars(make_semantic, index, fake_tei):
    semantic = await filled(make_semantic, index, rerank_max_chars=20)
    lengths = []
    fake_tei.score = lambda query, text: lengths.append(len(text)) or 0.0
    await hybrid_search("sonnig", 10, index, semantic)
    assert lengths and max(lengths) == 20  # longer section texts were cut


async def test_tei_timeout_falls_back_to_fts(make_semantic, index, fake_tei):
    semantic = await filled(make_semantic, index, query_timeout="200ms")
    fake_tei.delay = 1.0
    hits, notices = await hybrid_search("sonnig", 10, index, semantic)
    assert [n.code for n in notices] == ["semantic_unavailable"]
    assert set(paths(hits)) == {"garden/lavendel.md", "garden/apfelbaum-goldparmäne.md"}
    assert fake_tei.count("rerank") == 0  # no query vector: rerank is not attempted


async def test_rerank_failure_keeps_vector_hits(make_semantic, index, fake_tei):
    semantic = await filled(make_semantic, index)
    fake_tei.down.add("rerank")
    hits, notices = await hybrid_search("apple tree pruning", 10, index, semantic)
    assert [n.code for n in notices] == ["semantic_unavailable"]
    assert paths(hits)[0] == "garden/apfelbaum-goldparmäne.md"  # vector-only hit after the (empty) FTS hits


async def test_blank_query_finds_nothing(make_semantic, index, fake_tei):
    semantic = await filled(make_semantic, index)
    before = len(fake_tei.requests)
    assert await hybrid_search("  ", 10, index, semantic) == ([], [])
    assert len(fake_tei.requests) == before


def test_snippet_centers_on_the_first_query_word():
    text = "Intro.\n\n" + "x " * 100 + "Sauerteig   ansetzen und\nruhen lassen. " + "y " * 100
    result = snippet(text, "ab sauerteig")
    assert result.startswith("…") and result.endswith("…")
    assert "Sauerteig ansetzen und ruhen lassen." in result
    assert len(result) <= 2 * 100 + 2


def test_snippet_without_match_starts_at_the_beginning():
    assert snippet("Short   text\nhere.", "nothing") == "Short text here."
```

- [ ] **Step 2: Test laufen lassen, er muss scheitern**

Run: `uv run pytest tests/sources/wiki/test_search.py -q`
Expected: FAIL mit `ModuleNotFoundError: No module named 'knowledge_proxy.sources.wiki.search'`

- [ ] **Step 3: Implementierung**

Der Reranker ist die Zusammenführung, es gibt keine Gewichte. Schlägt das Query-Embedding fehl, wird kein Rerank versucht (spart einen zweiten Timeout). Das Snippet ist eine eigene Funktion statt FTS5-`snippet()`, weil Vektor-Treffer kein FTS-Match haben.

`src/knowledge_proxy/sources/wiki/search.py`:
```python
"""Hybrid search: FTS and vector candidates, reranked by TEI, one hit per page."""

from __future__ import annotations

from dataclasses import dataclass

from knowledge_proxy.core.envelope import Notice
from knowledge_proxy.sources.wiki.index import SectionIndex
from knowledge_proxy.sources.wiki.page import Page, Section
from knowledge_proxy.sources.wiki.semantic import Semantic, SemanticError, embed_text

SNIPPET_RADIUS = 100
UNAVAILABLE = "semantic search unavailable (TEI); lexical results only"


@dataclass(frozen=True)
class PageHit:
    page: Page
    section: Section  # the best-matching section of the page


async def hybrid_search(
    query: str, limit: int, index: SectionIndex, semantic: Semantic | None
) -> tuple[list[PageHit], list[Notice]]:
    """Without TEI: FTS order. With TEI: FTS top N/2 plus vector top N/2, reranked by TEI.

    If TEI fails, the order is FTS (plus vector-only hits if the query vector exists) and the
    notice `semantic_unavailable` is added.
    """
    if not query.strip():
        return [], []
    lexical = index.search(query, len(index.sections))
    if semantic is None:
        return _by_page(index, lexical, limit), []
    cfg = semantic.config
    half = cfg.rerank_candidates // 2
    try:
        vector = (await semantic.tei.embed([query], cfg.query_timeout))[0]
    except SemanticError:
        return _by_page(index, lexical, limit), [Notice("semantic_unavailable", UNAVAILABLE)]
    candidates = list(dict.fromkeys(lexical[:half] + semantic.nearest(vector, half)))
    texts = [embed_text(*index.sections[i])[: cfg.rerank_max_chars] for i in candidates]
    try:
        scores = await semantic.tei.rerank(query, texts, cfg.query_timeout)
    except SemanticError:
        fallback = list(dict.fromkeys(lexical + candidates))
        return _by_page(index, fallback, limit), [Notice("semantic_unavailable", UNAVAILABLE)]
    ranked = [i for _, i in sorted(zip(scores, candidates), key=lambda pair: -pair[0])]
    return _by_page(index, ranked, limit), []


def _by_page(index: SectionIndex, ids: list[int], limit: int) -> list[PageHit]:
    hits: dict[str, PageHit] = {}
    for i in ids:
        page, section = index.sections[i]
        if page.path not in hits:
            hits[page.path] = PageHit(page, section)
            if len(hits) == limit:
                break
    return list(hits.values())


def snippet(text: str, query: str) -> str:
    """About 2 * SNIPPET_RADIUS characters around the first query word in `text`, else its start."""
    flat = " ".join(text.split())
    lower = flat.lower()
    found = [pos for word in query.lower().split() if len(word) >= 3 and (pos := lower.find(word)) >= 0]
    start = max(0, min(found) - SNIPPET_RADIUS) if found else 0
    end = start + 2 * SNIPPET_RADIUS
    return ("…" if start else "") + flat[start:end] + ("…" if end < len(flat) else "")
```

- [ ] **Step 4: Test laufen lassen**

Run: `uv run pytest tests/sources/wiki/test_search.py -q`
Expected: `12 passed`

- [ ] **Step 5: Commit**

```bash
git add src/knowledge_proxy/sources/wiki/search.py tests/sources/wiki/test_search.py
git commit -m "feat(wiki): hybrid search (FTS + vectors, TEI rerank, one hit per page) with FTS fallback" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 10: Tools `search`, `read`, `list` (`capabilities.py`)

**Files:**
- Create: `src/knowledge_proxy/sources/wiki/capabilities.py`
- Test: `tests/sources/wiki/test_capabilities.py`

- [ ] **Step 1: Den fehlschlagenden Test schreiben**

`WikiTools` bekommt eine `refresh`-Funktion (Pull falls fällig, Index des aktuellen HEAD). Die `WikiSource` aus Task 11 liefert sie; hier baut der Test eine schlichte Variante:

`tests/sources/wiki/test_capabilities.py`:
```python
import pytest

from knowledge_proxy.core.envelope import Trust
from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.wiki.capabilities import WikiTools, page_path
from knowledge_proxy.sources.wiki.config import WikiConfig
from knowledge_proxy.sources.wiki.index import SectionIndex
from knowledge_proxy.sources.wiki.pages import load_pages
from knowledge_proxy.sources.wiki.repo import Git, WikiMirror

WEB = "https://git.example/tc/facts/src/branch/main/"


def make_tools(remote, tmp_path, semantic=None, **overrides):
    config = WikiConfig(type="wiki", purpose="Facts.", repo_url=remote.url, web_url=WEB, **overrides)
    mirror = WikiMirror("facts_wiki", remote.url, "main", tmp_path / "mirror", Git(tmp_path / "home"), config.pull_ttl)

    async def refresh():  # what WikiSource.refresh does, minus caching and the background fill
        await mirror.ensure()
        index = SectionIndex(load_pages(mirror.directory, config.ignore))
        if semantic is not None:
            semantic.use(index)
            await semantic.fill(index)
        return index

    return WikiTools("facts_wiki", config, mirror, refresh, semantic)


@pytest.fixture
def tools(remote, tmp_path):
    return make_tools(remote, tmp_path)


async def test_search_returns_one_item_per_page(tools):
    env = await tools.search("parmane", 10)
    item = env.items[0]
    assert item.ref == "garden/apfelbaum-goldparmäne.md"
    assert item.title == "Apfelbaum Goldparmäne"
    assert item.url == WEB + "garden/apfelbaum-goldparm%C3%A4ne.md"
    assert (item.meta["updated"], item.meta["commit"]) == ("2026-06-03", tools.mirror.head[:10])
    assert "type" not in item.meta and "status" not in item.meta  # v1 page: no front matter
    assert (env.source, env.trust, env.stale, env.warnings) == ("facts_wiki", Trust.CURATED, False, [])
    assert env.as_of == tools.mirror.last_sync


async def test_search_snippet_and_section(tools):
    env = await tools.search("Sauerteig", 10)
    item = env.items[0]
    assert item.ref == "kitchen/weizensauerteig.md"
    assert item.content == "Sauerteig ansetzen."
    assert item.meta["section"] == "Zubereitung:"


async def test_drafts_are_downgraded(tools):
    for env in (await tools.search("Half-finished", 10), await tools.read("drafts/idea.md")):
        item = env.to_dict()["items"][0]
        assert item["trust"] == {"level": "unverified", "rank": 4}
        assert item["trust_reason"] == "draft"
        assert item["meta"]["status"] == "draft"


async def test_read_v2_page(tools):
    env = await tools.read("garden/lavendel.md")
    item = env.items[0]
    assert item.content.startswith("# Lavendel")
    assert "type: plant" not in item.content
    assert item.meta == {
        "type": "plant",
        "updated": "2026-06-03",
        "owner": "tc",
        "facts": {"Lage": "sonnig", "Boden": "mager"},
        "commit": tools.mirror.head[:10],
    }
    assert item.url == WEB + "garden/lavendel.md"


async def test_read_v1_page_and_absolute_path(tools):
    item = (await tools.read("/garden/apfelbaum-goldparmäne.md")).items[0]
    assert item.ref == "garden/apfelbaum-goldparmäne.md"
    assert item.meta["updated"] == "2026-06-03"
    assert item.meta["facts"] == {"Lage": "sonnig"}
    assert "type" not in item.meta


async def test_ignored_pages_can_still_be_read(tools):
    assert (await tools.read("_template.md")).items[0].title == "Template"


@pytest.mark.parametrize(
    "path",
    [
        "../outside-secret.md",
        "/../../etc/passwd",
        ".git/config",
        "kitchen/../../x.md",
        "notes.txt",
        "",
        "a\0.md",
        "x/.git/y.md",
    ],
)
async def test_read_rejects_unsafe_paths(tools, path):
    with pytest.raises(SourceError) as exc:
        await tools.read(path)
    assert "invalid page path" in str(exc.value)


async def test_symlinks_out_of_the_repo_or_into_git_are_not_served(remote, tmp_path):
    (remote.work / "gitconfig.md").symlink_to(".git/config")
    remote.commit("add a link into .git")
    tools = make_tools(remote, tmp_path)
    for path in ("escape.md", "gitconfig.md"):
        with pytest.raises(SourceError) as exc:
            await tools.read(path)
        assert str(exc.value) == f"page not found: {path}"


async def test_read_follows_renames(tools):
    env = await tools.read("old-name.md")
    assert env.items[0].ref == "kitchen/new-name.md"
    assert [(w.code, w.message) for w in env.warnings] == [("moved", "old-name.md → kitchen/new-name.md")]


async def test_read_missing_page(tools):
    with pytest.raises(SourceError) as exc:
        await tools.read("nope.md")
    assert str(exc.value) == "page not found: nope.md"


async def test_list_pages(tools):
    env = await tools.list_pages("")
    assert [i.ref for i in env.items] == [
        "README.md",
        "drafts/idea.md",
        "garden/apfelbaum-goldparmäne.md",
        "garden/lavendel.md",
        "homelab/network.md",
        "homelab/ports.md",
        "kitchen/new-name.md",
        "kitchen/weizensauerteig.md",
    ]
    garden = (await tools.list_pages("/garden/")).items
    assert [(i.ref, i.title, i.meta, i.content) for i in garden] == [
        ("garden/apfelbaum-goldparmäne.md", "Apfelbaum Goldparmäne", {}, ""),
        ("garden/lavendel.md", "Lavendel", {"type": "plant"}, ""),
    ]


async def test_failed_sync_serves_the_last_good_state(remote, tmp_path):
    tools = make_tools(remote, tmp_path, pull_ttl="0s")
    first = await tools.search("sonnig", 10)
    remote.bare.rename(remote.bare.with_name("gone.git"))
    env = await tools.search("sonnig", 10)
    assert env.stale
    assert [w.code for w in env.warnings] == ["sync_failed"]
    assert [i.ref for i in env.items] == [i.ref for i in first.items]
    assert env.as_of == first.as_of


async def test_semantic_notice_only_with_tei(remote, tmp_path, make_semantic, fake_tei):
    assert (await make_tools(remote, tmp_path).search("sonnig", 10)).warnings == []
    semantic = make_semantic(query_timeout="200ms")
    tools = make_tools(remote, tmp_path / "t", semantic)
    fake_tei.delay = 1.0
    env = await tools.search("sonnig", 10)
    assert [w.code for w in env.warnings] == ["semantic_unavailable"]
    assert env.items


def test_page_path_normalizes():
    assert page_path("/garden//lavendel.md") == "garden/lavendel.md"
    assert page_path("./README.md") == "README.md"


def test_capabilities(remote, tmp_path, make_semantic):
    plain = {c.name: c for c in make_tools(remote, tmp_path).capabilities()}
    assert list(plain) == ["facts_wiki_search", "facts_wiki_read", "facts_wiki_list"]
    assert {c.scope for c in plain.values()} == {"facts_wiki:read"}
    assert [c.timeout for c in plain.values()] == [20, 35, 20]
    hybrid = make_tools(remote, tmp_path, make_semantic()).capabilities()
    assert hybrid[0].timeout == 15 + 2 * 10 + 5
    assert "semantic" in hybrid[0].description and "semantic" not in plain["facts_wiki_search"].description
```

- [ ] **Step 2: Test laufen lassen, er muss scheitern**

Run: `uv run pytest tests/sources/wiki/test_capabilities.py -q`
Expected: FAIL mit `ModuleNotFoundError: No module named 'knowledge_proxy.sources.wiki.capabilities'`

- [ ] **Step 3: Implementierung**

Pfadsicherheit in zwei Stufen: `page_path` prüft den Text (kein `..`, kein `.git`, nur `.md`, kein NUL), `_file` prüft das Ziel nach `resolve()` (innerhalb des Clones, nicht in `.git`, `.md`). Jede `.md` im Repo ist lesbar, auch ignorierte. `status: draft` stuft das Item auf `unverified` herab. Die Tool-Timeouts liegen deutlich unter 60 s.

`src/knowledge_proxy/sources/wiki/capabilities.py`:
```python
"""Facade tools of one wiki: <name>_search, <name>_read, <name>_list. Tool texts live here."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Annotated, Any
from urllib.parse import quote

from pydantic import Field

from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.envelope import Envelope, Item, Notice, Trust
from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.wiki.config import WikiConfig
from knowledge_proxy.sources.wiki.index import SectionIndex
from knowledge_proxy.sources.wiki.page import Page, parse_page
from knowledge_proxy.sources.wiki.repo import FETCH_TIMEOUT, WikiMirror, follow_rename
from knowledge_proxy.sources.wiki.search import hybrid_search, snippet
from knowledge_proxy.sources.wiki.semantic import Semantic

SYNC_FAILED = "wiki sync failed; serving the last good state"


def page_path(path: str) -> str:
    """Client path -> repo-relative POSIX path of a .md file; SourceError for anything else."""
    rel = PurePosixPath(path.strip().lstrip("/"))
    if "\0" in path or ".." in rel.parts or ".git" in rel.parts or rel.suffix != ".md":
        raise SourceError(f"invalid page path: {path!r} (expected a .md path inside the wiki)")
    return rel.as_posix()


def _scalars(frontmatter: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in frontmatter.items() if isinstance(v, (str, int, float, bool))}


class WikiTools:
    def __init__(
        self,
        name: str,
        config: WikiConfig,
        mirror: WikiMirror,
        refresh: Callable[[], Awaitable[SectionIndex]],
        semantic: Semantic | None,
    ):
        self.name = name
        self.config = config
        self.mirror = mirror
        self.refresh = refresh  # pulls if due and returns the index of the current HEAD
        self.semantic = semantic

    def _url(self, path: str) -> str:
        return f"{self.config.web_url.rstrip('/')}/{quote(path)}"

    def _envelope(self, items: list[Item], notices: list[Notice] | None = None) -> Envelope:
        stale = self.mirror.error is not None
        warnings = ([Notice("sync_failed", SYNC_FAILED)] if stale else []) + (notices or [])
        as_of = self.mirror.last_sync or datetime.now(timezone.utc)
        return Envelope(
            source=self.name, trust=self.config.trust, items=items, warnings=warnings, stale=stale, as_of=as_of
        )

    def _item(self, page: Page, content: str, meta: dict[str, Any]) -> Item:
        draft = page.status == "draft"
        meta = {**meta, "commit": (self.mirror.head or "")[:10]}
        return Item(
            ref=page.path,
            title=page.title,
            content=content,
            url=self._url(page.path),
            trust=Trust.UNVERIFIED if draft else None,
            trust_reason="draft" if draft else None,
            meta={k: v for k, v in meta.items() if v not in (None, "", {})},
        )

    def _file(self, rel: str) -> Path | None:
        """The page file inside the clone; None if missing or if a symlink leads outside or into .git."""
        root = self.mirror.directory.resolve()
        file = (root / rel).resolve()
        if not file.is_relative_to(root) or not file.is_file():
            return None
        inner = PurePosixPath(file.relative_to(root).as_posix())
        return None if ".git" in inner.parts or inner.suffix != ".md" else file

    async def search(self, query: str, limit: int) -> Envelope:
        index = await self.refresh()
        hits, notices = await hybrid_search(query, limit, index, self.semantic)
        items = [
            self._item(
                hit.page,
                snippet(hit.section.text, query),
                {
                    "type": hit.page.type,
                    "status": hit.page.status if hit.page.status != "stable" else None,
                    "updated": hit.page.updated,
                    "section": hit.section.heading,
                },
            )
            for hit in hits
        ]
        return self._envelope(items, notices)

    async def read(self, path: str) -> Envelope:
        rel = page_path(path)
        await self.refresh()
        notices = []
        file = self._file(rel)
        if file is None:
            target = follow_rename(rel, await self.mirror.renames(), lambda p: self._file(p) is not None)
            if target is None:
                raise SourceError(f"page not found: {rel}")
            notices.append(Notice("moved", f"{rel} → {target}"))
            rel, file = target, self._file(target)
        try:
            page = parse_page(rel, file.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            raise SourceError(f"page not readable: {rel}") from None
        meta = {**_scalars(page.frontmatter), "updated": page.updated, "facts": page.facts}
        return self._envelope([self._item(page, page.body, meta)], notices)

    async def list_pages(self, prefix: str) -> Envelope:
        index = await self.refresh()
        start = prefix.strip().lstrip("/")
        items = [
            Item(ref=path, title=page.title, content="", meta={"type": page.type} if page.type else {})
            for path, page in sorted(index.pages.items())
            if path.startswith(start)
        ]
        return self._envelope(items)

    def capabilities(self) -> list[Capability]:
        n = self.name
        tei = self.semantic.config if self.semantic is not None else None

        async def search(query: str, limit: Annotated[int, Field(ge=1, le=50)] = 10) -> Envelope:
            return await self.search(query, limit)

        async def read(path: str) -> Envelope:
            return await self.read(path)

        async def list_pages(prefix: str = "") -> Envelope:
            return await self.list_pages(prefix)

        how = "lexical (trigram, finds parts of words)" + (" and semantic, reranked" if tei else "")
        return [
            Capability(
                f"{n}_search",
                f"Search the wiki pages ({how}). Returns one hit per page: path, title, the best-matching "
                f"section as snippet, URL, and type/status/updated when known. Read the full page with {n}_read.",
                f"{n}:read",
                search,
                timeout=FETCH_TIMEOUT + (2 * tei.query_timeout if tei else 0) + 5,
            ),
            Capability(
                f"{n}_read",
                f"Full page by path (from {n}_search or {n}_list): text without front matter, front matter "
                "fields, structured facts (meta.facts), commit, URL. Old paths of moved pages are followed "
                "(warning 'moved').",
                f"{n}:read",
                read,
                timeout=FETCH_TIMEOUT + 15 + 5,
            ),
            Capability(
                f"{n}_list",
                f"Compact list of all pages (path, title, type), optionally only below a path prefix such as "
                f"'garden/'. For browsing; to find content use {n}_search.",
                f"{n}:read",
                list_pages,
                timeout=FETCH_TIMEOUT + 5,
            ),
        ]
```

- [ ] **Step 4: Test laufen lassen**

Run: `uv run pytest tests/sources/wiki/test_capabilities.py -q`
Expected: `22 passed`

- [ ] **Step 5: Commit**

```bash
git add src/knowledge_proxy/sources/wiki/capabilities.py tests/sources/wiki/test_capabilities.py
git commit -m "feat(wiki): search, read and list tools with path safety, renames and draft downgrade" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 11: `WikiSource`, `build`, Registry, End-to-End

**Files:**
- Modify: `src/knowledge_proxy/sources/wiki/__init__.py` (komplett ersetzen), `src/knowledge_proxy/core/registry.py`
- Test: `tests/sources/wiki/test_source.py`

- [ ] **Step 1: Den fehlschlagenden Test schreiben**

`tests/sources/wiki/test_source.py`:
```python
import pytest
from fastmcp.utilities.tests import asgi_client

from knowledge_proxy.core.auth import ClientRegistry, hash_token
from knowledge_proxy.core.config import AppConfig, ClientConfig, ConfigError, ServerConfig
from knowledge_proxy.core.drift import HasContract
from knowledge_proxy.core.observability import CallLog
from knowledge_proxy.core.registry import build_sources
from knowledge_proxy.core.source import Source, SourceError
from knowledge_proxy.interfaces.mcp.server import build_server
from knowledge_proxy.sources.wiki import WikiSource, build
from knowledge_proxy.sources.wiki.repo import auth_header

WEB = "https://git.example/tc/facts/src/branch/main/"


def section(url, **extra):
    return {"type": "wiki", "purpose": "Curated facts.", "repo_url": url, "web_url": WEB, **extra}


def app(tmp_path, sources, tei=None):
    return AppConfig(server=ServerConfig(), clients={}, sources=sources, data_dir=tmp_path / "data", tei=tei)


def make_source(remote, tmp_path, url=None, tei=None, **extra) -> WikiSource:
    raw = section(url or remote.url, **extra)
    return build("facts_wiki", raw, app(tmp_path, {"facts_wiki": raw}, tei))


def with_fake_tei(remote, tmp_path, make_semantic, **extra) -> WikiSource:
    built = make_source(remote, tmp_path, **extra)
    return WikiSource(built.name, built.config, built.mirror, make_semantic())


def test_protocols(remote, tmp_path):
    source = make_source(remote, tmp_path)
    assert isinstance(source, Source)
    assert not isinstance(source, HasContract)
    assert (source.name, source.purpose, source.trust.value) == ("facts_wiki", "Curated facts.", "curated")


def test_build_places_data_under_kp_data_dir(remote, tmp_path):
    source = make_source(remote, tmp_path, tei={"embed_url": "http://tei:1", "rerank_url": "http://tei:2"})
    data = (tmp_path / "data").absolute()
    assert source.mirror.directory == data / "wikis" / "facts_wiki"
    assert source.mirror.git.home == data / "git-home"
    assert source.semantic.cache.path == data / "wikis" / "facts_wiki.embeddings.sqlite"
    assert not data.exists()  # building does no I/O


def test_build_token_is_optional(remote, tmp_path, monkeypatch):
    assert "GIT_CONFIG_VALUE_0" not in make_source(remote, tmp_path).mirror.git._env
    monkeypatch.setenv("KP_TEST_WIKI_TOKEN", "tok")
    source = make_source(remote, tmp_path, token_env="KP_TEST_WIKI_TOKEN")
    assert source.mirror.git._env["GIT_CONFIG_VALUE_0"] == auth_header("tok")
    monkeypatch.delenv("KP_TEST_WIKI_TOKEN")
    with pytest.raises(ConfigError) as exc:
        make_source(remote, tmp_path, token_env="KP_TEST_WIKI_TOKEN")
    assert "source 'facts_wiki'" in str(exc.value)


def test_build_rejects_invalid_sections(remote, tmp_path):
    with pytest.raises(ConfigError) as exc:
        make_source(remote, tmp_path, web_url="nope")
    assert "source 'facts_wiki'" in str(exc.value) and "web_url" in str(exc.value)
    with pytest.raises(ConfigError) as exc:
        make_source(remote, tmp_path, tei={"embed_url": "http://tei:1"})
    assert "[tei]" in str(exc.value) and "rerank_url" in str(exc.value)


def test_registry_knows_wiki(remote, tmp_path):
    raw = section(remote.url)
    assert [type(s).__name__ for s in build_sources(app(tmp_path, {"facts_wiki": raw}))] == ["WikiSource"]


async def test_refresh_rebuilds_only_on_a_new_head(remote, tmp_path):
    source = make_source(remote, tmp_path, pull_ttl="0s")
    first = await source.refresh()
    assert await source.refresh() is first
    remote.commit("add a page", {"homelab/dns.md": "# DNS\n\n## Resolver\nunbound\n"})
    second = await source.refresh()
    assert second is not first
    assert "homelab/dns.md" in source._pages
    assert (await source.capabilities()[0].handler(query="unbound")).items[0].ref == "homelab/dns.md"


async def test_tools_fail_cleanly_without_a_clone(tmp_path, remote):
    source = make_source(remote, tmp_path, url=(tmp_path / "missing.git").as_uri())
    with pytest.raises(SourceError) as exc:
        await source.capabilities()[0].handler(query="ports")
    assert str(exc.value) == "facts_wiki is unavailable (no successful sync yet)"


async def test_start_returns_at_once_and_warms_up(remote, tmp_path):
    source = make_source(remote, tmp_path)
    await source.start()
    assert source.mirror.head is None  # the clone runs in the background
    await source._task
    assert source.mirror.head is not None and source._index is not None
    await source.stop()
    assert source._task is None


async def test_start_kicks_the_embedding_fill(remote, tmp_path, make_semantic):
    source = with_fake_tei(remote, tmp_path, make_semantic)
    await source.start()
    await source._task
    await source.semantic._task
    assert len(source.semantic.vectors) == len(source._index.sections)
    await source.stop()


async def test_smoke_ok_without_start(remote, tmp_path, make_semantic):
    source = with_fake_tei(remote, tmp_path, make_semantic, smoke_query="sonnig")
    result = await source.smoke()
    assert result.ok, result.detail
    assert result.detail.startswith("search ok (2 hits) at ")
    assert result.warnings == []
    assert source.semantic._task is None  # no background work outside the server


async def test_smoke_fails_without_a_clone(remote, tmp_path):
    result = await make_source(remote, tmp_path, url=(tmp_path / "missing.git").as_uri()).smoke()
    assert not result.ok
    assert "unavailable" in result.detail and "git clone failed (exit 128)" in result.detail


async def test_smoke_warns_about_a_failed_sync(remote, tmp_path):
    source = make_source(remote, tmp_path, pull_ttl="0s")
    await source.refresh()
    remote.bare.rename(remote.bare.with_name("gone.git"))
    result = await source.smoke()
    assert result.ok
    assert result.warnings == ["sync failed (git fetch failed (exit 128)); serving the last good state"]


async def test_smoke_warns_when_tei_is_unreachable(remote, tmp_path):
    tei = {"embed_url": "http://127.0.0.1:9", "rerank_url": "http://127.0.0.1:9", "query_timeout": "2s"}
    result = await make_source(remote, tmp_path, tei=tei).smoke()
    assert result.ok
    assert result.warnings == ["semantic unavailable: TEI unreachable or failing, search is lexical only"]


async def test_end_to_end_through_the_mcp_server(remote, tmp_path):
    source = make_source(remote, tmp_path)
    registry = ClientRegistry(
        {
            "hermes": ClientConfig(token_sha256=hash_token("tok-hermes"), scopes=["facts_wiki:read"]),
            "other": ClientConfig(token_sha256=hash_token("tok-other"), scopes=[]),
        }
    )
    mcp = build_server([source], registry, CallLog(tmp_path / "calls.jsonl"))
    async with asgi_client(mcp, auth="tok-other") as client:
        assert await client.list_tools() == []
    async with asgi_client(mcp, auth="tok-hermes") as client:
        tools = {t.name: t for t in await client.list_tools()}
        result = await client.call_tool("facts_wiki_search", {"query": "Sauerteig"})
    assert sorted(tools) == ["facts_wiki_list", "facts_wiki_read", "facts_wiki_search"]
    assert tools["facts_wiki_search"].input_schema["properties"]["limit"]["maximum"] == 50
    assert tools["facts_wiki_search"].description.startswith("Curated facts.")
    assert result.structured_content["items"][0]["ref"] == "kitchen/weizensauerteig.md"
    assert '<source name="facts_wiki" trust="curated"' in result.content[0].text
```

- [ ] **Step 2: Test laufen lassen, er muss scheitern**

Run: `uv run pytest tests/sources/wiki/test_source.py -q`
Expected: FAIL mit `ImportError: cannot import name 'WikiSource'`

- [ ] **Step 3: Implementierung**

`refresh()` baut Seiten und Index nur bei neuem HEAD neu (`self._pages` nutzt Plan 3) und stößt danach die Embedding-Füllung an, aber nur nach `start()`: `smoke()` (CLI, ohne Start) startet nie Hintergrundarbeit. `start()` kehrt sofort zurück, der Warm-up (Clone, Index, Füllung) läuft als Task.

`src/knowledge_proxy/sources/wiki/__init__.py` (komplett ersetzen):
```python
"""Git-backed wikis as read-only sources with hybrid search."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from typing import Any

from pydantic import ValidationError

from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.config import AppConfig, ConfigError, resolve_secret
from knowledge_proxy.core.source import SmokeResult, SourceError
from knowledge_proxy.sources.wiki.capabilities import WikiTools
from knowledge_proxy.sources.wiki.config import TeiConfig, WikiConfig
from knowledge_proxy.sources.wiki.index import SectionIndex
from knowledge_proxy.sources.wiki.page import Page
from knowledge_proxy.sources.wiki.pages import load_pages
from knowledge_proxy.sources.wiki.repo import Git, WikiMirror
from knowledge_proxy.sources.wiki.search import hybrid_search
from knowledge_proxy.sources.wiki.semantic import EmbeddingCache, Semantic, TeiClient

log = logging.getLogger(__name__)

MIN_FILL_INTERVAL = 60.0


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


class WikiSource:
    def __init__(self, name: str, config: WikiConfig, mirror: WikiMirror, semantic: Semantic | None = None):
        self.name = name
        self.config = config
        self.trust = config.trust
        self.purpose = config.purpose
        self.mirror = mirror
        self.semantic = semantic
        self._pages: dict[str, Page] = {}
        self._index: SectionIndex | None = None
        self._head: str | None = None  # HEAD that _pages and _index were built from
        self._started = False
        self._task: asyncio.Task | None = None
        self._tools = WikiTools(name, config, mirror, self.refresh, semantic)

    def capabilities(self) -> list[Capability]:
        return self._tools.capabilities()

    async def refresh(self) -> SectionIndex:
        """Pull if due; rebuild pages and index on a new HEAD; start the embedding fill if needed."""
        await self.mirror.ensure()
        head = self.mirror.head
        if head is None:
            raise SourceError(f"{self.name} is unavailable (no successful sync yet)")
        if self._index is None or head != self._head:
            self._pages = load_pages(self.mirror.directory, self.config.ignore)
            self._index = SectionIndex(self._pages)
            self._head = head
            sections = len(self._index.sections)
            log.info("%s: indexed %d pages (%d sections) at %s", self.name, len(self._pages), sections, head[:10])
            if self.semantic is not None:
                self.semantic.use(self._index)
        if self._started and self.semantic is not None:
            self.semantic.kick(max(self.config.pull_ttl, MIN_FILL_INTERVAL))
        return self._index

    async def start(self) -> None:
        self._started = True
        self._task = asyncio.create_task(self._warm_up())

    async def _warm_up(self) -> None:
        try:
            await self.refresh()
        except Exception as exc:  # tools retry on their own after pull_ttl
            log.warning("%s: warm-up failed: %s", self.name, exc)

    async def stop(self) -> None:
        self._started = False
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        if self.semantic is not None:
            await self.semantic.stop()

    async def smoke(self) -> SmokeResult:
        started = time.perf_counter()
        try:
            index = await self.refresh()
            hits, notices = await hybrid_search(self.config.smoke_query, 10, index, self.semantic)
        except Exception as exc:
            reason = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
            if self.mirror.error:
                reason += f" ({self.mirror.error})"
            return SmokeResult(self.name, False, reason, _ms(started))
        warnings = []
        if self.mirror.error:
            warnings.append(f"sync failed ({self.mirror.error}); serving the last good state")
        if notices:
            warnings.append("semantic unavailable: TEI unreachable or failing, search is lexical only")
        detail = f"search ok ({len(hits)} hits) at {self.mirror.head[:10]}"
        return SmokeResult(self.name, True, detail, _ms(started), warnings)


def build(name: str, section: dict[str, Any], app: AppConfig) -> WikiSource:
    try:
        config = WikiConfig(**section)
    except ValidationError as exc:
        raise ConfigError(f"source {name!r}: {exc}") from None
    try:
        tei = TeiConfig(**app.tei) if app.tei is not None else None
    except ValidationError as exc:
        raise ConfigError(f"[tei]: {exc}") from None
    token = None
    if config.token_env or config.token_file:
        try:
            token = resolve_secret(section, "token")
        except ConfigError as exc:
            raise ConfigError(f"source {name!r}: {exc}") from None
    data = app.data_dir.absolute()
    git = Git(data / "git-home", token)
    mirror = WikiMirror(name, config.repo_url, config.branch, data / "wikis" / name, git, config.pull_ttl)
    semantic = None
    if tei is not None:
        cache = EmbeddingCache(data / "wikis" / f"{name}.embeddings.sqlite")
        semantic = Semantic(tei, TeiClient(tei), cache)
    return WikiSource(name, config, mirror, semantic)
```

In `src/knowledge_proxy/core/registry.py` die Funktion `_builders` ersetzen:

Alt:
```python
def _builders() -> dict[str, SourceBuilder]:
    from knowledge_proxy.sources import hindsight

    return {"hindsight": hindsight.build}
```
Neu:
```python
def _builders() -> dict[str, SourceBuilder]:
    from knowledge_proxy.sources import hindsight, wiki

    return {"hindsight": hindsight.build, "wiki": wiki.build}
```

- [ ] **Step 4: Test laufen lassen**

Run: `uv run pytest tests/sources/wiki/test_source.py -q`
Expected: `14 passed`

- [ ] **Step 5: Alle Tests laufen lassen**

Run: `uv run pytest -q`
Expected: `351 passed` (knapp 30 s: die Wiki-Tests nutzen echtes git; nachgespielt 349 vor den Review-Fixes von Plan 1b)

- [ ] **Step 6: Commit**

```bash
git add src/knowledge_proxy/sources/wiki/__init__.py src/knowledge_proxy/core/registry.py tests/sources/wiki/test_source.py
git commit -m "feat(wiki): wiki source with warm-up, smoke test and registry entry; end-to-end test" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 12: Beispiel-Config, Doku, Containerfile

**Files:**
- Create: `src/knowledge_proxy/sources/wiki/README.md`
- Modify: `config.example.toml` (komplett ersetzen), `README.md`, `Containerfile`, `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md`
- Test: `tests/test_example_config.py` (komplett ersetzen)

- [ ] **Step 1: Den fehlschlagenden Test schreiben**

`tests/test_example_config.py` (komplett ersetzen):
```python
import tomllib
from pathlib import Path

from knowledge_proxy.core.config import ClientConfig, ServerConfig
from knowledge_proxy.sources.hindsight.config import HindsightConfig
from knowledge_proxy.sources.wiki.config import TeiConfig, WikiConfig

EXAMPLE = Path(__file__).parents[1] / "config.example.toml"


def test_example_config_sections_are_valid():
    raw = tomllib.loads(EXAMPLE.read_text(encoding="utf-8"))
    assert set(raw) <= {"server", "clients", "sources", "tei"}
    ServerConfig(**raw["server"])
    HindsightConfig(**raw["sources"]["hindsight"])
    WikiConfig(**raw["sources"]["facts_wiki"])
    TeiConfig(**raw["tei"])
    assert all(c["scopes"] for c in raw["clients"].values())
    for c in raw["clients"].values():
        # the placeholder hash is rejected on purpose; check the rest of the section
        ClientConfig(**{**c, "token_sha256": "0" * 64})
```

- [ ] **Step 2: Test laufen lassen, er muss scheitern**

Run: `uv run pytest tests/test_example_config.py -q`
Expected: FAIL mit `KeyError: 'facts_wiki'`

- [ ] **Step 3: Dateien anlegen und ändern**

`config.example.toml` (komplett ersetzen):
```toml
# knowledge-proxy configuration.
# Secrets never go into this file: reference them with *_env (environment variable) or *_file.
# Durations are strings with a unit: "250ms", "30s", "5m", "1h".
# The data directory (call log, wiki clones, embedding caches) comes from $KP_DATA_DIR (default ./data).

[server]
host = "0.0.0.0"   # the container needs 0.0.0.0; use 127.0.0.1 for local runs
port = 8000
# Slow tools: a client with `wait` gets a job ticket instead of a timeout (README: Clients and slow tools).
job_ttl = "1h"          # a finished result stays fetchable this long
max_running_jobs = 3    # calls running at once per client with `wait`; more fail until one has ended
max_jobs = 20           # stored jobs per client; above it the oldest finished job is dropped

# Optional: semantic wiki search through TEI. Without this section the wiki search is lexical only.
[tei]
embed_url = "http://192.0.2.10:30008"    # BAAI/bge-m3
rerank_url = "http://192.0.2.10:30009"   # BAAI/bge-reranker-v2-m3
batch_size = 32                               # = max_client_batch_size of both TEI instances
max_concurrent = 2                            # per endpoint and per wiki; TEI is shared with Hindsight
query_timeout = "10s"                         # live search; afterwards lexical order
index_timeout = "120s"                        # background embedding of the sections
rerank_candidates = 20                        # FTS top 10 plus vector top 10 (sized for the current CPU reranker)
rerank_max_chars = 1000                       # each candidate text is cut to this; raise both with a faster reranker

# One section per client. Create a token with `kp token new <client>` and paste the hash here.
# Scopes: "<source>:read". v1 offers no write scopes; unknown scopes stop the server.
[clients.hermes]
token_sha256 = "replace-with-the-hash-from-kp-token-new"
scopes = ["hindsight:read", "facts_wiki:read"]

[clients.laptop]
token_sha256 = "replace-with-the-hash-from-kp-token-new"
scopes = ["hindsight:read", "facts_wiki:read"]

# Claude Desktop cancels every request after 60 s: give it its own token and a `wait` below that.
# Claude Code and Hermes get a long per-server timeout instead (README) and need no `wait`.
[clients.desktop]
token_sha256 = "replace-with-the-hash-from-kp-token-new"
scopes = ["hindsight:read", "facts_wiki:read"]
wait = "40s"            # calls still running after 40 s return a job ticket for fetch_result

[sources.hindsight]
type = "hindsight"
purpose = """Long-term memory distilled from all AI chats (user and agents): past decisions, \
design discussions, experience, preferences. Experience, not current truth: older design-phase \
discussions may be outdated, so cross-check the current state in facts_wiki. For past context and \
decisions Hindsight wins over the wiki. Start with hindsight_explore; use hindsight_recall for \
specifics and hindsight_reflect for analysis."""
url = "http://hindsight:8888/mcp/knowledge/"
token_file = "/run/secrets/hindsight_token"
trust = "conversational"
smoke_query = "Which projects are currently active?"
timeout = "60s"                # recall takes ~30 s on the current CPU reranker
reflect_timeout = "120s"
drift_check_interval = "1h"
explore = { reflect_budget = "low", reflect_max_tokens = 800, max_followups = 3, followup_budget = "mid", timeout = "90s" }

[sources.facts_wiki]
type = "wiki"
purpose = """Authoritative, human-curated current facts: ports, configs, paths, host setups, \
recipes, plant care. Check here first before stating any hard current fact; on conflict with \
Hindsight the wiki wins for current facts. Pages marked draft or review_overdue are incomplete or \
old: say so and never fill gaps by inventing."""
repo_url = "https://git.example.com/tcgoellnitz/facts.git"
web_url = "https://git.example.com/tcgoellnitz/facts/src/branch/main/"
branch = "main"
token_file = "/run/secrets/facts_wiki_token"   # read-only token (read:repository); omit for a public repo
trust = "curated"
pull_ttl = "5m"
smoke_query = "ports"
ignore = ["skill/**", "_*.md", "**/_*.md"]     # not indexed, not listed (still readable by path)
```

`src/knowledge_proxy/sources/wiki/README.md`:
```markdown
# Source: Wiki

Read-only adapter for a Markdown wiki in a git repository (e.g. Forgejo). One `[sources.<name>]`
section with `type = "wiki"` per wiki.

| Facade tool | Returns |
|---|---|
| `<name>_search(query, limit=10)` | one hit per page: path, title, snippet of the best section, URL, `type`/`status`/`updated`/`section`, commit |
| `<name>_read(path)` | the page without front matter, scalar front matter fields, `facts` (structured content only), `updated`, commit, URL; follows renames (`moved`) |
| `<name>_list(prefix="")` | path, title and `type` of every page (sorted) |

Pages with `status: draft` are served as `unverified` (`trust_reason: "draft"`). Pages matching
`ignore` (default `_*.md`, `**/_*.md`) are neither indexed nor listed but can be read by path.

## Sync

- Full clone into `$KP_DATA_DIR/wikis/<name>` (git `HOME` is `$KP_DATA_DIR/git-home`). Before a
  tool call: if the last attempt is older than `pull_ttl`, `git fetch` (15 s) and
  `git reset --hard origin/<branch>` under a lock; concurrent calls wait for that one pull.
- A failed pull serves the last good state with `stale: true` and the warning `sync_failed`; the
  next attempt follows after `pull_ttl`. A broken clone or a changed `repo_url` is deleted and
  cloned again. Without any successful clone the tools fail with "<name> is unavailable".
- Git runs isolated: no system/global config, no prompts, `-c credential.helper=`, no redirects
  (`http.followRedirects=false`). The token (`token_env`/`token_file`, optional) travels only as
  `http.extraHeader` (`Authorization: Basic base64("kp:" + token)`, see `repo.auth_header`), never
  in a URL, `.git/config` or the process list.

## Search

- Lexical: SQLite FTS5 (trigram, diacritics folded) over the H2 sections; BM25 weights path 1,
  title 5, heading 3, tags 2, body 1. Rebuilt in memory on every new HEAD.
- Semantic (only with `[tei]`): section vectors from TEI `/embed`, cached in
  `$KP_DATA_DIR/wikis/<name>.embeddings.sqlite` (key = model + text, so only changed sections are
  embedded again). One background task fills them after a new HEAD; a search never waits for it.
- A search takes the FTS top `rerank_candidates/2` plus the vector top `rerank_candidates/2`
  sections (texts cut to `rerank_max_chars`), lets TEI `/rerank` order them and keeps the best
  section per page. Rerank cost grows with candidates × text length (the current CPU reranker needs
  ~0.65 ms per token; the defaults 20 × 1000 chars take ~3 s). If TEI fails or is
  too slow (`query_timeout`), the order is lexical and the warning `semantic_unavailable` is added.
- Each wiki has its own TEI client: `max_concurrent` applies per wiki and endpoint.
- After a model change in TEI restart the proxy (the model id is read once per process).
```

In `README.md` sieben Stellen ersetzen (kurz gehalten; Container-Betrieb regelt der User):

Alt:
```markdown
v1 sources: Hindsight (`explore`, `recall`, `reflect`). Wikis follow.
```
Neu:
```markdown
v1 sources: Hindsight (`explore`, `recall`, `reflect`) and git wikis (`search`, `read`, `list`; hybrid
search with optional TEI, see `src/knowledge_proxy/sources/wiki/README.md`).
```

Alt:
```markdown
replace `token_file` with `token_env = "KP_HINDSIGHT_TOKEN"`.
```
Neu:
```markdown
replace `token_file` with `token_env = "KP_HINDSIGHT_TOKEN"`; in `[sources.facts_wiki]` replace `token_file` with `token_env = "KP_FACTS_WIKI_TOKEN"` (a read-only Forgejo token).
```

Alt:
```markdown
export KP_CONFIG=knowledge-proxy.local.toml KP_HINDSIGHT_TOKEN=<hindsight token>
```
Neu:
```markdown
export KP_CONFIG=knowledge-proxy.local.toml KP_HINDSIGHT_TOKEN=<hindsight token> KP_FACTS_WIKI_TOKEN=<forgejo token>
```

Alt:
```markdown
container run -d --name knowledge-proxy \
```
Neu:
```markdown
container run -d --init --name knowledge-proxy \
```

Alt:
```markdown
- **Mounted files.** `/path/to/config/knowledge-proxy.toml` (a copy of `config.example.toml` with
  real hashes and `url`) and `/path/to/secrets/hindsight_token` (the Hindsight API key). Both must
  be readable by uid 10001 (`kp`, the user the image runs as). Alternative to the secrets mount:
  pass the token with `-e KP_HINDSIGHT_TOKEN=…` and use `token_env = "KP_HINDSIGHT_TOKEN"` instead
  of `token_file`.
```
Neu:
```markdown
- **`--init`.** `kp serve` runs git subprocesses; an init process reaps them (PID 1 would not).
- **Mounted files.** `/path/to/config/knowledge-proxy.toml` (a copy of `config.example.toml` with
  real hashes and `url`), `/path/to/secrets/hindsight_token` (the Hindsight API key) and
  `/path/to/secrets/facts_wiki_token` (read-only Forgejo token). All must be readable by uid 10001
  (`kp`, the user the image runs as). Alternative to the secrets mount: pass a token with
  `-e KP_HINDSIGHT_TOKEN=…` and use `token_env = "KP_HINDSIGHT_TOKEN"` instead of `token_file`
  (likewise for the wiki).
```

Alt:
```markdown
v1 has only the Hindsight source: do the Hindsight, Hermes (Hindsight key only), Clients, Rotation
and Verify items now; the LightRAG/Forgejo items and removing Hermes' LightRAG key, Forgejo token
and wiki skill follow when those sources exist in the proxy.
```
Neu:
```markdown
v1 has the Hindsight and wiki sources: do the Hindsight, Forgejo, Hermes, Clients, Rotation and
Verify items now; the LightRAG items and removing Hermes' LightRAG key follow when that source exists
in the proxy.
```

Alt:
```markdown
- **Egress dies after container churn.**
```
Neu:
```markdown
- **Wikis.** Pulled at most every `pull_ttl`; a failed pull serves the last good state (`stale`,
  warning `sync_failed`). Without `[tei]` or when TEI fails, the search is lexical only (warning
  `semantic_unavailable` when `[tei]` is configured). After a TEI model change restart the proxy.
  Details: `src/knowledge_proxy/sources/wiki/README.md`.
- **Egress dies after container churn.**
```

In `Containerfile` die Laufzeit-Stage ergänzen:

Alt:
```dockerfile
# Runtime stage: only the virtualenv, no uv, no sources. Runs as uid 10001.
FROM python:3.13-alpine
RUN adduser -D -u 10001 kp \
```
Neu:
```dockerfile
# Runtime stage: the virtualenv plus git (wiki mirrors), no uv, no sources. Runs as uid 10001.
FROM python:3.13-alpine
RUN apk add --no-cache git \
 && adduser -D -u 10001 kp \
```

- [ ] **Step 4: Spec nachziehen**

Die Spec folgt dem Code wie nach Plan 1 (lokale Ersetzungen, sonst nichts). In `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md` vierzehn Stellen ersetzen: Status, §4 (Dateibaum `sources/wiki/`, Abhängigkeiten), §6 (`[tei]`, `[sources.facts_wiki]`), §9.1, §9.2, §9.3, §14, §16.12, §17. `schema/` fällt aus dem Baum, Plan 3 trägt es wieder ein.

Alt:
```markdown
**Status:** Freigegeben (Spec-Review 2026-10-05). Plan 1 (Core, Hindsight, Deployment) ist bis auf
die manuelle Prüfung (Task 15) umgesetzt und mit dem Code abgeglichen; Wiki (§9, §10) folgt mit den
Plänen 2 und 3.
```
Neu:
```markdown
**Status:** Freigegeben (Spec-Review 2026-10-05). Plan 1 (Core, Hindsight, Deployment) ist bis auf
die manuelle Prüfung (Task 15) umgesetzt und mit dem Code abgeglichen, ebenso Plan 2 (Wiki-Quelle,
§9) bis auf die manuelle Prüfung (Task 13). Wiki-Format v2 und Validator (§10) folgen mit Plan 3.
```

Alt:
```markdown
    wiki/
      __init__.py, config.py, capabilities.py
      sync.py               Clone/Pull, Lock, TTL, Git-Isolation
      page.py               Seitenmodell (Parse einmal, nutzen für Index + Validator)
      index.py              SQLite FTS5
      semantic.py           TEI-Client (embed, rerank), Embedding-Cache, Vektorsuche
      schema/               Validator + `wiki-schema.toml`-Modell
```
Neu:
```markdown
    wiki/
      __init__.py           build(name, section, app) -> Source; Seiten und Index pro HEAD, Warm-up, Smoke
      config.py             Modelle der Quell-Sektion und von [tei]
      repo.py               Git-Isolation, Lese-Spiegel (Clone/Fetch, Lock, TTL), Renames
      page.py               Seitenmodell (Parse einmal, nutzen für Index + Validator)
      pages.py              alle Seiten eines Checkouts laden (ignore-Globs)
      index.py              SQLite FTS5 (Trigram) über die H2-Abschnitte
      semantic.py           TEI-Client (embed, rerank), Embedding-Cache, Vektorsuche
      search.py             hybride Suche (FTS + Vektoren, TEI-Rerank), Snippet
      capabilities.py       Tools search/read/list, Pfadsicherheit
```

Alt:
```markdown
**Abhängigkeiten:** Plan 1 deklariert nur `fastmcp>=4.0.11,<4.1` und `pydantic>=2.12`
(`pyproject.toml`; pydantic kommt mit FastMCP, `core/config.py` importiert es direkt). Die übrigen
Pakete kommen mit den Plänen 2 und 3: `markdown-it-py`, `jsonschema`, `pyyaml`, `httpx`.
`markdown-it-py` (über `rich`) und `jsonschema` (über das MCP-SDK) kommen ohnehin mit FastMCP und
werden nur explizit deklariert; `httpx` ist für TEI und später LightRAG. Rest stdlib
(`tomllib`, `sqlite3`, `asyncio`-Subprozess für git). Python 3.13, `uv`.
```
Neu:
```markdown
**Abhängigkeiten:** Plan 1 deklariert `fastmcp>=4.0.11,<4.1` und `pydantic>=2.12`
(`pyproject.toml`; pydantic kommt mit FastMCP, `core/config.py` importiert es direkt). Plan 2
deklariert `httpx2>=2.13` (TEI, später LightRAG; FastMCP 4 bringt httpx2 mit, `httpx` ist nicht im
Lock) und `pyyaml>=6.0` (Front Matter), Plan 3 `jsonschema` (über das MCP-SDK). Alle drei kommen
ohnehin mit FastMCP und werden nur explizit deklariert. Kein `markdown-it-py`: der Seitenparser ist
zeilenbasiert. Rest stdlib (`tomllib`, `sqlite3`, `asyncio`-Subprozess für git). Python 3.13, `uv`.
```

Alt:
```markdown
max_concurrent = 2                        # pro Endpunkt; TEI wird mit Hindsight geteilt
```
Neu:
```markdown
max_concurrent = 2                        # pro Endpunkt und Wiki-Quelle; TEI wird mit Hindsight geteilt
```

Alt:
```markdown
rerank_candidates = 40                    # FTS-Top-20 ∪ Vektor-Top-20
```
Neu:
```markdown
rerank_candidates = 20                    # FTS-Top-10 ∪ Vektor-Top-10 (für den heutigen CPU-Reranker)
rerank_max_chars  = 1000                  # Kandidaten-Text gekürzt; mit schnellerem Reranker beide erhöhen
```

Alt:
```markdown
branch      = "main"
token_file  = "/run/secrets/facts_wiki_token"
mode        = "pr_only"            # read | pr_only | direct_write; v1 baut keine Write-Tools
trust       = "curated"
pull_ttl    = "5m"
smoke_query = "ports"
```
Neu:
```markdown
branch      = "main"                            # Default
token_file  = "/run/secrets/facts_wiki_token"   # optional (öffentliches Repo: kein Token); read:repository
trust       = "curated"                         # Default
pull_ttl    = "5m"                              # Default; "0s" = vor jedem Aufruf
smoke_query = "ports"                           # Default
ignore      = ["skill/**", "_*.md", "**/_*.md"] # nicht indexiert/gelistet, per Pfad lesbar; Default ["_*.md", "**/_*.md"]
# mode (read | pr_only | direct_write) kommt erst mit den Write-Tools (§9.6); v1 lehnt das Feld ab
```

Alt:
```markdown
- Fehlschlag: lokalen Stand ausliefern, `freshness.stale = true` plus kurze Fehlermeldung;
  nächster Versuch erst nach der nächsten TTL.
- Defekter Clone (git-Fehler beim Start): löschen und neu klonen, der Spiegel ist wegwerfbar.
  Scheitert auch das, ist nur dieses Wiki `unavailable`; der Server startet trotzdem.
- Jeder Treffer trägt Wiki-Name, Trust, `last_sync` (letzter erfolgreicher Fetch) und den
  Commit-SHA.
```
Neu:
```markdown
- Fehlschlag: lokalen Stand ausliefern, `freshness.stale = true` plus Warnung `sync_failed`;
  nächster Versuch erst nach der nächsten TTL.
- Defekter oder fremder Clone: Das erste `ensure()` jedes Prozesses übernimmt einen vorhandenen
  Clone nur, wenn `HEAD` und `origin/<branch>` auflösbar sind und `remote.origin.url` gleich
  `repo_url` ist; sonst löschen und neu klonen, der Spiegel ist wegwerfbar. Scheitert auch das, ist
  nur dieses Wiki `unavailable`; der Server startet trotzdem (`start()` klont im Hintergrund).
- Jeder Treffer (`search`, `read`) trägt Wiki-Name, Trust, `last_sync` (letzter erfolgreicher
  Fetch; nach einem Neustart die Zeit von `.git/FETCH_HEAD`) und den Commit-SHA.
```

Alt:
```markdown
Jeder git-Aufruf läuft mit `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null`, eigenem
`HOME` unter `$KP_DATA_DIR`, `GIT_TERMINAL_PROMPT=0` und `-c credential.helper=`. Das Token
wird nur über `GIT_CONFIG_COUNT/KEY/VALUE` als `http.extraHeader` gesetzt, steht also nie in
URL, `.git/config` oder `ps`.
```
Neu:
```markdown
Jeder git-Aufruf läuft mit einer neu gebauten Umgebung (nur `PATH` wird übernommen):
`GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null`, eigenes `HOME` unter `$KP_DATA_DIR`,
`GIT_TERMINAL_PROMPT=0`, dazu `-c credential.helper=` und `-c http.followRedirects=false` (der
Token-Header folgt keiner Umleitung). Das Token wird nur über `GIT_CONFIG_COUNT/KEY/VALUE` als
`http.extraHeader` gesetzt (`Authorization: Basic base64("kp:" + token)`), steht also nie in
URL, `.git/config` oder `ps`.
```

Alt:
```markdown
**Lexikalisch:** SQLite FTS5 im Speicher mit **Trigram-Tokenizer** (Teilwörter: „teig“ findet
„Sauerteig“). Indexiert: Pfad, Titel, Überschriften, Tags, Text; BM25 mit höherem Gewicht für
Titel und Überschriften; Ausschnitte per `snippet()`. Die Query wird bereinigt (Wörter gequotet,
mit OR verknüpft), damit FTS-Syntax weder Fehler noch Injection erzeugt. Bei einem neuen HEAD
wird der Index komplett neu gebaut (Millisekunden bei ~100 Seiten).
```
Neu:
```markdown
**Lexikalisch:** SQLite FTS5 im Speicher mit **Trigram-Tokenizer** und `remove_diacritics`
(Teilwörter: „teig“ findet „Sauerteig“, „parmane“ findet „Goldparmäne“). Einheit ist der
H2-Abschnitt; indexiert: Pfad, Titel, Überschrift, Tags, Text; BM25-Gewichte 1, 5, 3, 2, 1.
Ausschnitte per eigener Funktion (Fenster um das erste Query-Wort, gleich für Vektor-Treffer). Die
Query wird bereinigt (Wörter ab 3 Zeichen gequotet, mit OR verknüpft), damit FTS-Syntax weder
Fehler noch Injection erzeugt. Bei einem neuen HEAD wird der Index komplett neu gebaut
(Millisekunden bei ~100 Seiten).
```

Alt:
```markdown
- Einheit ist der H2-Abschnitt (liefert der Parser). Vektoren über TEI `/embed`.
- Embedding-Cache in SQLite unter `$KP_DATA_DIR`, Schlüssel = Hash aus Abschnittstext und
  Modellname; nach einem Pull werden nur geänderte Abschnitte neu eingebettet.
- Vektorsuche als Kosinus-Ähnlichkeit in reinem Python (bei 300–2.000 Abschnitten 30–200 ms;
  numpy erst bei deutlich mehr Inhalt).
```
Neu:
```markdown
- Einheit ist der H2-Abschnitt (liefert der Parser). Vektoren über TEI `/embed`, in Batches von
  `batch_size` mit `truncate: true`, höchstens `max_concurrent` Requests gleichzeitig pro Endpunkt
  und Wiki-Quelle (ein TEI-Client pro Wiki).
- Embedding-Cache in SQLite (`$KP_DATA_DIR/wikis/<instanz>.embeddings.sqlite`), Schlüssel = Hash
  aus Modellname und Abschnittstext; nach einem Pull werden nur geänderte Abschnitte neu
  eingebettet. Das übernimmt ein Hintergrund-Task pro neuem HEAD (Frist `index_timeout`); eine
  Suche wartet nie darauf und nutzt die Vektoren, die schon da sind.
- Vektorsuche als Skalarprodukt der normierten Vektoren (`math.sumprod` über `array("f")`, stdlib;
  numpy erst bei deutlich mehr Inhalt).
```

Alt:
```markdown
**Ablauf einer Suche:** Top 20 aus FTS ∪ Top 20 aus der Vektorsuche → TEI `/rerank` bestimmt die
Reihenfolge → `limit` Treffer, pro Seite zusammengefasst. Der Reranker ist die Zusammenführung;
es gibt keine Gewichte zu tunen. Ist TEI nicht erreichbar: nur FTS, Warnung
`semantic_unavailable`. Ohne `[tei]`: nur FTS, ohne Warnung.
```
Neu:
```markdown
**Ablauf einer Suche:** FTS-Top `rerank_candidates/2` ∪ Vektor-Top `rerank_candidates/2` (Default
10 + 10, Texte auf `rerank_max_chars` gekürzt) → TEI `/rerank` bestimmt die Reihenfolge → `limit`
Treffer, pro Seite der beste Abschnitt. Der Reranker
ist die Zusammenführung; es gibt keine Gewichte zu tunen. Scheitert TEI (Fehler oder
`query_timeout`): FTS-Reihenfolge, nach einem Rerank-Fehler gefolgt von reinen Vektor-Treffern;
ein gescheitertes Query-Embedding überspringt den Rerank. Dazu die Warnung `semantic_unavailable`.
Ohne `[tei]`: nur FTS, ohne Warnung.
```

Alt:
```markdown
- **Container:** zweistufiges Alpine-Image (Python 3.13); die Laufzeit-Stage enthält nur das venv,
  kein uv und keine Repo-Quellen. Start `kp serve` als `kp` (uid 10001), ohne Root; Speicherlimit z. B.
  `-m 512M`. `git` kommt mit der Wiki-Quelle (Plan 2) ins Image.
```
Neu:
```markdown
- **Container:** zweistufiges Alpine-Image (Python 3.13); die Laufzeit-Stage enthält nur das venv
  und `git` (Wiki-Spiegel), kein uv und keine Repo-Quellen. Start `kp serve` als `kp` (uid 10001),
  ohne Root, mit `container run --init` (räumt git-Kindprozesse ab); Speicherlimit z. B. `-m 512M`.
```

Alt:
```markdown
    zurück (§9.3); ein Modellwechsel in TEI macht den Embedding-Cache ungültig (Modellname im
    Schlüssel), der Neuaufbau läuft automatisch.
```
Neu:
```markdown
    zurück (§9.3); ein Modellwechsel in TEI macht den Embedding-Cache ungültig (Modellname im
    Schlüssel), der Neuaufbau läuft nach einem Neustart automatisch (die `model_id` wird einmal
    pro Prozess gelesen).
```

Alt:
```markdown
(`httpx.MockTransport`)
```
Neu:
```markdown
(`httpx2.MockTransport`)
```

- [ ] **Step 5: Test laufen lassen**

Run: `uv run pytest tests/test_example_config.py -q`
Expected: `1 passed`

- [ ] **Step 6: Paket-Build prüfen (lokal, ohne Container-Runtime)**

Run: `uv build && unzip -l dist/knowledge_proxy-0.1.0-py3-none-any.whl | grep -E "wiki/(repo|semantic|README)"`
Expected: `repo.py`, `semantic.py` und `README.md` unter `knowledge_proxy/sources/wiki/` sind gelistet.

- [ ] **Step 7: Alle Tests laufen lassen**

Run: `uv run pytest -q`
Expected: `351 passed`

- [ ] **Step 8: Commit**

```bash
git add config.example.toml README.md Containerfile src/knowledge_proxy/sources/wiki/README.md tests/test_example_config.py docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md
git commit -m "docs: wiki source README, example config with [tei] and facts_wiki, spec follows plan 2; git in the image" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 13: Manuelle Verifikation gegen Forgejo und TEI (User)

Dieser Task braucht ein Forgejo-Token und das echte Wiki und läuft deshalb durch den User, nicht durch einen Agenten. Er bestätigt die Header-Form gegen Forgejo und die TEI-Anbindung.

- [ ] **Step 1: Read-only-Token anlegen**

In Forgejo unter Einstellungen → Anwendungen einen Token anlegen, Name z. B. `knowledge-proxy-facts`, Berechtigung nur `repository: read` (`read:repository`). Der Token wird einmal angezeigt.

- [ ] **Step 2: Lokale Config erweitern**

In `knowledge-proxy.local.toml` (git-ignoriert, aus Plan 1) `[tei]` und `[sources.facts_wiki]` wie in `config.example.toml` übernehmen, aber in `[sources.facts_wiki]` statt `token_file`:
```toml
token_env = "KP_FACTS_WIKI_TOKEN"
```
und beim Client `laptop` den Scope `"facts_wiki:read"` ergänzen.

- [ ] **Step 3: Smoke-Test (bestätigt die Header-Form)**

```bash
export KP_CONFIG=knowledge-proxy.local.toml KP_FACTS_WIKI_TOKEN=<forgejo token>
uv run kp smoke
```
Expected: `OK   facts_wiki … search ok (N hits) at <commit>` ohne Warnung (die Hindsight-Zeile wie in Plan 1). Der erste Lauf klont nach `data/wikis/facts_wiki`.

Falls `FAIL … (git clone failed (exit 128))` und im Log `terminal prompts disabled` oder `Authentication failed` steht, nimmt Forgejo die Basic-Form nicht an. Dann in `src/knowledge_proxy/sources/wiki/repo.py` die Rückgabe von `auth_header` ersetzen durch
```python
    return f"Authorization: token {token}"
```
(Docstring anpassen), in `tests/sources/wiki/test_repo.py` `BASIC = f"token {TOKEN}"` setzen, `uv run pytest tests/sources/wiki -q` (grün) und `kp smoke` wiederholen (der halbe Clone wird automatisch ersetzt).

- [ ] **Step 4: Suchen, Rename und Embeddings prüfen**

Ein altes Pfadpaar aus der Rename-Historie suchen:
```bash
git -C data/wikis/facts_wiki log -M --diff-filter=R --name-status --format= HEAD
```
Einen alten Pfad wählen, dessen Ziel noch existiert (z. B. das alte Rezept direkt unter `kitchen/`, heute unter `kitchen/mains/`).

Prüfskript als `/tmp/wiki_check.py` speichern (nicht committen):
```python
"""Manual check of the wiki source against the real Forgejo and TEI (not committed)."""

import asyncio
import sys

from knowledge_proxy.core.config import load_config
from knowledge_proxy.core.registry import build_sources


async def main(old_path: str) -> None:
    source = next(s for s in build_sources(load_config()) if s.name == "facts_wiki")
    await source.start()
    await source._task  # warm-up: fetch or clone, index, start the embedding fill
    if source.semantic is not None and source.semantic._task is not None:
        await source.semantic._task  # the first fill embeds every section once; later runs use the cache
    tools = {c.name: c.handler for c in source.capabilities()}
    for query in ("apple tree pruning", "reverse proxy", "teig"):
        env = await tools["facts_wiki_search"](query=query, limit=5)
        print(f"{query!r}: {[i.ref for i in env.items]} warnings={[w.code for w in env.warnings]}")
    env = await tools["facts_wiki_read"](path=old_path)
    print(f"read {old_path!r}: {env.items[0].ref} warnings={[(w.code, w.message) for w in env.warnings]}")
    await source.stop()


asyncio.run(main(sys.argv[1]))
```

Run: `uv run python /tmp/wiki_check.py "<alter Pfad>"`
Expected (ohne `semantic_unavailable`; der erste Lauf bettet alle Abschnitte ein und dauert länger):
- `'apple tree pruning'` → Apfelbaum-Seiten unter `garden/` vorne;
- `'reverse proxy'` → die Netzwerk-/nginx-Seite unter `homelab/`;
- `'teig'` → die Sauerteig-Seiten unter `kitchen/`;
- `read` → die neue Seite und die Warnung `('moved', '<alt> → <neu>')`.
Danach existiert `data/wikis/facts_wiki.embeddings.sqlite`; ein zweiter Lauf ist deutlich schneller (Vektoren aus dem Cache). Ein alter Pfad ohne existierendes Ziel (z. B. `baking.md`) bricht mit `SourceError: page not found: baking.md` ab.

- [ ] **Step 5: Server mit Claude Code ausprobieren**

`uv run kp serve`, dann in Claude Code (mit dem Laptop-Token aus Plan 1) prüfen: `facts_wiki_search`, `facts_wiki_read` und `facts_wiki_list` sind sichtbar; eine Suche liefert `<source name="facts_wiki" trust="curated" …>`; `data/logs/calls.jsonl` enthält den Aufruf.

- [ ] **Step 6: Smoke-Test im Container**

Image neu bauen und wie in der README starten (jetzt mit `--init` und `/path/to/secrets/facts_wiki_token`, lesbar für uid 10001), dann:
```bash
container exec knowledge-proxy kp smoke
container exec knowledge-proxy python -c "import sqlite3; print(sqlite3.sqlite_version)"
```
Expected: `OK   facts_wiki …` (beweist git und FTS5-Trigram mit `remove_diacritics` im Alpine-Image); die SQLite-Version notieren.

- [ ] **Step 7: Nur falls `auth_header` geändert wurde: Commit**

```bash
git add src/knowledge_proxy/sources/wiki/repo.py tests/sources/wiki/test_repo.py
git commit -m "fix(wiki): Forgejo expects the token header form" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```
Header-Form und SQLite-Version im Image in der Übergabe notieren.

---

## Abweichungen nach Review (Umsetzung 2026-10-07)

Umgesetzt auf `feat/plan-2-wiki-source` wie unter „Arbeitsweise“ in der Übergabe: pro Task Implementer,
Spec-Review (mechanischer Diff gegen den Plan-Text) und Code-Review (Opus für git, Spiegel, TEI, Pfade, Quelle),
Review-Funde als Folge-Commits, am Ende ein Abschluss-Review des ganzen Branches („ready to merge“). Der Code im
Branch ist maßgeblich, nicht der Plan-Text oben; Spec, Wiki-README und README folgen dem Code. Testzahlen: Basis
218 (nach dem Test-Aufräumen), Ende **395 passed** (~21 s); die „Expected“-Zahlen oben stimmen
deshalb nicht.

**Beschlossene Abweichungen:**
- **Reranker über llama.cpp** (Entscheidung des Users): `POST {rerank_url}/v1/rerank` im Cohere/Jina-Format
  (`query`, `documents` → `results[{index, relevance_score}]`), kein `truncate`; optionaler API-Key aus
  `[tei]` `rerank_token_env`/`rerank_token_file`, nur als Bearer an `rerank_url`. Embeddings bleiben bei TEI.
  llama-server braucht `--rerank --embedding --pooling rank` und `-ub/-b` ≥ 1024.
- **git-Fixture der Tests:** Remote einmal pro Modul gebaut, pro Test kopiert (`set-url` auf die Kopie).

**Aus den Reviews (Auswahl; Details in den Commits):**
- Seitenparser: YAML-Aliase abgelehnt (Alias-/Merge-Key-Bomben), auch `ValueError`/`KeyError`/`RecursionError`
  aus dem Front Matter gemeldet statt geworfen, Längengrenzen gegen Regex-Backtracking.
- Config: keine Zugangsdaten in `repo_url`/`web_url`, URL-Muster bis zum Ende verankert, leere Token-Verweise und
  leeres `smoke_query` abgelehnt. Core: Secrets müssen druckbares ASCII sein (sonst landete der `Bearer`-Header über
  httpx2/h11-Fehlertexte im Log; betrifft auch den Hindsight-Key).
- git und Spiegel: `GIT_CEILING_DIRECTORIES` (git sucht nie oberhalb des Spiegels); Clone erst nach
  `<name>.clone`, dann an seinen Platz (ein abgebrochener Clone wird nie übernommen); Frische eines übernommenen
  Clones aus der Marke `.git/kp-synced` statt `.git/FETCH_HEAD` (auch ein gescheiterter Fetch schreibt
  `FETCH_HEAD`; der Plan-Kopf oben ist hier überholt); `refs/remotes/origin/<branch>` statt `origin/<branch>`; der
  Sync läuft per `asyncio.shield` zu Ende, auch wenn der Tool-Aufruf abbricht (vorher konnte ein Abbruch git mitten
  im Update töten und einen Lock hinterlassen).
- Index und Suche: `SectionIndex` schließt seine SQLite-Verbindung (sonst wuchs der Speicher pro neuem HEAD);
  Query aus höchstens 32 verschiedenen Wörtern, Satzzeichen am Rand entfernt, NUL/Surrogates bereinigt
  (`query_words`, gemeinsam für FTS und Snippet); lexikalische Kandidaten je Seite nur der beste Abschnitt; Query
  für Embedding und Rerank auf `rerank_max_chars` gekürzt.
- Embeddings: Füllung in Stücken von `batch_size × max_concurrent`, jedes Stück sofort im Cache (vorher
  alles-oder-nichts, und Suchen warteten hinter der Füllung); `nearest(index, …)` liefert für einen ersetzten
  Index nichts; Cache-Fehler nur geloggt.
- Tools und Quelle: `list` stuft Entwürfe herab; überlange Pfade → „page not found“; Fehlertexte kürzen den Pfad;
  Suchtreffer tragen den Commit ihres Index; Warm-up-Fehler mit Ausnahmetyp im Log.
- Core (Abschluss-Review): `_call` setzt `Capability.timeout` selbst per `asyncio.timeout` durch, auch für direkte
  Clients (lesbares „… timed out after N s“ statt eines maskierten Fehlers, z. B. bei einem langen ersten Clone);
  FastMCPs `timeout=` bleibt mit `TIMEOUT_GRACE` (2 s) dahinter die harte Grenze (anyio bricht wiederholt ab,
  `asyncio.timeout` nur einmal; Test mit einem Handler, der den Abbruch schluckt).

**Bewusst nicht umgesetzt** (geprüft, Ertrag zu klein): SIGTERM vor SIGKILL bei git-Timeouts (ein SIGKILL im
kurzen Lock-Fenster kann einen Lock hinterlassen; dann `sync_failed` bis zum Löschen von Hand), `flock` gegen zwei
Prozesse auf einem Spiegel (README: `kp smoke` erst nach `indexed`), Größengrenze pro Seite, Obergrenze für
`list`, Vektor-Prüfung auf NaN/Dimension, Snippet-Position bei Diakritika, `## C#`/Fence-Paarung/BOM im Parser.

**Umfang:** `sources/wiki` 1230 Zeilen (mit Docstrings und Leerzeilen); die Review-Fixes trugen netto etwa +126
Zeilen bei, der Rest ist Plan-Code. Der Abschluss-Review fand nichts, das sich ohne Verlust einer Garantie
streichen ließe.

**Task 13 (User):** Schritt für Schritt in `2026-10-07-plan-2-task-13-anleitung.md` (inklusive llama-server und
Container); sie ersetzt die Schritte oben.
