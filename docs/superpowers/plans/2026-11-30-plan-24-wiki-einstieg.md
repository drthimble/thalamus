# Plan 24: Wiki-Einstieg über die Indexseite — Implementierungsplan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Die erzeugte Reihenfolge („How to choose“) nennt bei jedem Wiki mit `INDEX.md` oder `README.md` als ersten Schritt `<wiki>_read '<datei>'`; `_list` wird als eingrenzbar beschrieben.

**Architecture:** `WikiSource` bekommt die Eigenschaft `entry_page` aus dem zuletzt geladenen Index. `Route` bekommt `entry`, `Stand.routes` füllt es per `getattr` (der Guard reicht Attribute durch). `routing_text` setzt den Lese-Hinweis vor die übrigen.

**Tech Stack:** Python 3.14, pytest (`uv run pytest -q`).

**Spec:** `docs/superpowers/specs/2026-11-30-wiki-einstieg-index-design.md` (Abschnitt „Design: Thalamus“). Baut auf Plan 23 auf. Low hanging fruit: nichts darüber hinaus.

## Global Constraints

- Code, Kommentare, Tool-Texte, Commit-Messages englisch; Plan deutsch.
- Reihenfolge der Einstiegsseiten: `INDEX.md`, dann `README.md` (an der Wurzel des Wikis), sonst keine.
- Der Lese-Hinweis erscheint nur, wenn die Quelle `<name>_read` anbietet.
- Kein `ruff format` übers Repo (nicht festgelegt, formatiert fremde Dateien); nur `uvx ruff check` auf geänderte Dateien.
- Basis: 1757 Tests grün. Merge und Push nur auf Wort des Users.

## Review Focus

1. Wiki vor dem ersten Abgleich (kein Index): `entry_page` ist None, keine Ausnahme beim Aufbau der Instructions. → Task 1, `test_entry_page_before_first_sync_is_none`.
2. `README.md` nur in einem Unterordner (`garden/README.md`): kein Einstieg. → Task 1, `test_entry_page_only_at_the_root`.
3. Quelle mit `entry`, aber ohne `<name>_read` (fremde Art): kein Lese-Hinweis, Rest bleibt. → Task 1, `test_entry_without_read_tool_is_ignored`.
4. `INDEX.md` in `ignore` der Wiki-Konfiguration: nicht geladen, also kein Einstieg; README greift. → Task 1, `test_ignored_index_is_no_entry`.

---

### Task 1: Einstiegsseite in der Reihenfolge

**Files:**
- Modify: `src/thalamus/sources/wiki/__init__.py` (`WikiSource`), `src/thalamus/core/routing.py` (`Route`, `VERB_HINTS`, `_hints`), `src/thalamus/core/stand.py` (`routes`)
- Test: `tests/sources/wiki/test_source.py`, `tests/core/test_routing.py`, `tests/core/test_stand.py`
- Doku: `docs/tools.md` (Absatz „How to choose“)

**Interfaces:**
- Consumes (Plan 23): `Route(name, trust, kind, tools)`, `routing_text(routes, search_all_tool)`, `Stand.routes(readable)`.
- Produces:
  - `WikiSource.entry_page -> str | None` (Property): `"INDEX.md"`, wenn im geladenen Index, sonst `"README.md"`, sonst None; None ohne Index.
  - `Route.entry: str | None = None` (letztes Feld, Default None).
  - `VERB_HINTS`: `("list", "list pages (narrow with prefix or type)")` statt bisher.
  - Lese-Hinweis-Text: `f"{name}_read '{entry}' to see what the wiki holds and how recent it is"`.

- [ ] **Step 1: Tests schreiben**

```python
# tests/core/test_routing.py
def test_entry_page_comes_first():
    wiki = Route("facts", Trust.CURATED, "wiki", ("facts_search", "facts_read", "facts_list"), "INDEX.md")
    assert routing_text([wiki], None).splitlines()[4] == (
        "   - facts (curated): facts_read 'INDEX.md' to see what the wiki holds and how recent it is, "
        "facts_list to list pages (narrow with prefix or type), facts_search to find passages, "
        "facts_read to read a whole page")

def test_entry_without_read_tool_is_ignored():
    odd = Route("odd", Trust.CURATED, None, ("odd_search",), "INDEX.md")
    assert "INDEX.md" not in routing_text([odd], None)

# tests/sources/wiki/test_source.py (Fixture-Remote hat README.md an der Wurzel)
async def test_entry_page_before_first_sync_is_none(remote, tmp_path):
    assert make_source(remote, tmp_path).entry_page is None

async def test_entry_page_prefers_index(remote, tmp_path):
    source = make_source(remote, tmp_path)
    await source.refresh()
    assert source.entry_page == "README.md"
    # INDEX.md an der Wurzel committen (Muster der übrigen Tests, neuer HEAD), refresh → "INDEX.md"

async def test_entry_page_only_at_the_root(...):  # nur garden/README.md → None
async def test_ignored_index_is_no_entry(...):     # ignore=["INDEX.md"] → "README.md"
```

`test_routing_text_exact` auf den neuen `list`-Text umstellen; in `tests/core/test_stand.py` prüfen, dass `stand.routes` `entry` aus einem Attribut `entry_page` der Quelle übernimmt (Test-Instanz mit gesetztem Attribut) und ohne Attribut None ist.

- [ ] **Step 2: Laufen lassen, schlägt fehl** — `uv run pytest -q tests/core/test_routing.py tests/core/test_stand.py tests/sources/wiki/test_source.py` → FAIL.

- [ ] **Step 3: Implementieren.** `entry_page` liest `self._index.pages` (Pfade relativ zur Wurzel). `_hints`: wenn `route.entry` und `f"{name}_read"` angeboten, den Lese-Hinweis vor die Verb-Hinweise. `Stand.routes`: `entry=getattr(source, "entry_page", None)`, nur wenn `str`. `docs/tools.md` um einen Satz ergänzen.

- [ ] **Step 4: Grün** — ganze Suite `uv run pytest -q` → PASS; `uvx ruff check` auf die geänderten Dateien.

- [ ] **Step 5: Commit** — `feat(mcp): suggest a wiki's INDEX.md or README.md as its entry`
