# Plan 23: Quellen-Reihenfolge und Wiki-Index — Implementierungsplan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Jeder Client bekommt in den MCP-Instructions eine erzeugte Standard-Reihenfolge über seine lesbaren Quellen, und `<wiki>_list` zeigt pro Seite Beschreibung, Datum, Status und Quellenzahl, filterbar nach Typ.

**Architecture:** Ein neues Modul `core/routing.py` beschreibt die Reihenfolge (`Route`, Sortierung, Text). `Stand.routes()` baut die Routen aus Trust, Art (aus `specs`) und den tatsächlich angebotenen Lese-Tools jeder Quelle; `build_instructions` hängt den Text an. Die Werkzeug-Hinweise werden aus den vorhandenen Tool-Namen abgeleitet statt aus einer Tabelle je Art (so laufen Umbenennungen und optionale Tools nie auseinander). `list_pages` liest die Zusatzfelder generisch aus dem Front Matter.

**Tech Stack:** Python 3.14, FastMCP, pytest (`rtk proxy uv run pytest -q`).

**Spec:** `docs/superpowers/specs/2026-11-30-source-routing-design.md`

## Global Constraints

- Code, Kommentare, Tool-Texte, Commit-Messages auf Englisch; Spec und Plan auf Deutsch.
- Die Reihenfolge ist ein Rat, kein Zwang; Überschrift wörtlich `How to choose (unless the user names a source):`.
- Nur Quellen, die der Client lesen darf; Namen echt eingesetzt; die Zeile zu memory_search_all nur, wenn der Client das Tool hat.
- `purpose`-Texte und ihr Standard bleiben unverändert.
- Jeder `meta`-Wert der Wiki-Liste ist ein String.
- Basis: 1747 Tests grün. Merge und Push nur auf Wort des Users. Nach dem Deploy Claude-Apps neu starten (Tool-Schemas werden gecacht).

## Review Focus

1. Client ohne lesbare Quellen (oder ohne `memory:read`): kein „How to choose“-Abschnitt, keine kaputte Liste. → Task 2, `test_no_routes_no_section`.
2. Quelle ohne eines der bekannten Lese-Tools (z. B. eine fremde Art): erscheint nicht in Schritt 2, der Rest bleibt. → Task 2, `test_source_without_known_tools_is_left_out`.
3. Gleicher Trust, verschiedene Art (Spine-Wiki und Hindsight-Bank, beide conversational): Wiki vor Bank, sonst Quellreihenfolge. → Task 2, `test_routes_sorted_by_trust_then_kind`.
4. Front-Matter-Werte, die keine Strings sind (Zahl bei `sources`, Datum-Objekt bei `updated`, sehr lange `description`): als String, `description` auf 200 Zeichen gekürzt mit `…`. → Task 1, `test_list_meta_strings_and_truncation`.
5. `type`-Filter zusammen mit `prefix` und auf Seiten ohne Typ: beide Filter gelten, Seiten ohne Typ fallen bei gesetztem Filter heraus. → Task 1, `test_list_pages_type_filter`.

---

### Task 1: Wiki-Liste mit Zusatzfeldern und Typ-Filter

**Files:**
- Modify: `src/thalamus/sources/wiki/capabilities.py` (`list_pages` ~Z. 275, Tool `list_pages`/`{n}_list` ~Z. 315 und ~Z. 345)
- Test: `tests/sources/wiki/test_capabilities.py`

**Interfaces:**
- Produces: `WikiTools.list_pages(prefix: str, type: str = "") -> Envelope`; Hilfsfunktion `list_meta(page: Page) -> dict[str, str]` (modulweit, testbar).

- [ ] **Step 1: Tests schreiben**

```python
def test_list_meta_strings_and_truncation():
    page = parse_page("a.md", "---\ntype: topic\nupdated: 2026-11-19\nstatus: active\nsources: 28\n"
                      f"description: {'x' * 250}\n---\n# A\n")
    meta = list_meta(page)
    assert meta["type"] == "topic" and meta["updated"] == "2026-11-19"
    assert meta["status"] == "active" and meta["sources"] == "28"
    assert len(meta["description"]) == 200 and meta["description"].endswith("…")

async def test_list_pages_type_filter(tools):
    assert [i.ref for i in (await tools.list_pages("", type="plant")).items] == ["garden/lavendel.md"]
    assert [i.ref for i in (await tools.list_pages("homelab/", type="plant")).items] == []
```

`test_list_pages` anpassen: Lavendel hat jetzt `{"type": "plant", "updated": "2026-06-03"}`; zusätzlich `drafts/idea.md` mit `{"type": "fact", "updated": "2026-10-01", "status": "draft"}` prüfen.

- [ ] **Step 2: Tests laufen lassen, sie schlagen fehl**

Run: `rtk proxy uv run pytest -q tests/sources/wiki/test_capabilities.py`
Expected: FAIL (`list_meta` unbekannt, `type` unbekanntes Argument, Lavendel-Meta ohne `updated`)

- [ ] **Step 3: Implementieren**

`list_meta`: Felder in dieser Reihenfolge, nur wenn vorhanden und nicht leer: `type` (Page.type), `updated` (Page.updated), `status`, `sources`, `description` (`str(...)`, Whitespace zu einem Leerzeichen, > 200 Zeichen → 199 + `…`). `list_pages` nutzt `list_meta` statt `{"type": ...}` und filtert `page.type == type`, wenn `type` gesetzt ist. Tool-Handler bekommt `type: str = ""`. Tool-Text `{n}_list`:
„Compact list of all pages: path, title and, when the page has them, type, updated, status, sources (number of source chats) and description. Optionally only below a path prefix such as 'garden/' and only of one `type` such as 'topic'. Use it to see which pages exist and how recent they are; to find content use {n}_search.“

- [ ] **Step 4: Tests grün**

Run: `rtk proxy uv run pytest -q tests/sources/wiki`
Expected: PASS (andere Tests, die `{"type": "plant"}` erwarten, mit anpassen)

- [ ] **Step 5: Commit**

```bash
git add src/thalamus/sources/wiki/capabilities.py tests/sources/wiki/test_capabilities.py
git commit -m "feat(wiki): list shows updated, status, sources, description; filter by type"
```

### Task 2: Erzeugte Reihenfolge in den Instructions

**Files:**
- Create: `src/thalamus/core/routing.py`
- Modify: `src/thalamus/core/stand.py` (neben `purposes`), `src/thalamus/interfaces/mcp/server.py` (`build_instructions` Z. 188, `_instructions` Z. 203)
- Test: `tests/core/test_routing.py` (neu), `tests/core/test_stand.py`, `tests/interfaces/test_server.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Route: name: str; trust: Trust; kind: str | None; tools: tuple[str, ...]`
  - `VERB_HINTS: tuple[tuple[str, str], ...]` in dieser Reihenfolge: `("list", "see which pages exist and how recent they are")`, `("search", "find passages")`, `("read", "read a whole page")`, `("explore", "get an overview")`, `("ask", "get a synthesized answer")`, `("recall", "find specifics")`, `("reflect", "analyze")`
  - `KIND_ORDER = {"wiki": 0, "lightrag": 1, "hindsight": 2}` (unbekannt: 3)
  - `ordered(routes: Sequence[Route]) -> list[Route]` — Schlüssel `(trust.rank, KIND_ORDER.get(kind, 3), Eingangsposition)`
  - `routing_text(routes: Sequence[Route], search_all_tool: str | None) -> str` — `""` ohne Route mit bekanntem Tool
  - `Stand.routes(readable: Collection[str]) -> list[Route]` — Quellen in `readable`, `kind` aus `self.specs[name].kind` (fehlt: None), `tools` = Namen der Capabilities mit Scope `<name>:read`
  - `build_instructions(sources, search_all=None, routes: Sequence[Route] = ()) -> str`

- [ ] **Step 1: Tests schreiben** (`tests/core/test_routing.py`)

```python
WIKI = Route("facts", Trust.CURATED, "wiki", ("facts_search", "facts_read", "facts_list", "facts_check"))
BANK = Route("mem", Trust.CONVERSATIONAL, "hindsight", ("mem_recall", "mem_explore", "mem_reflect", "mem_pages_tree"))
TOPICS = Route("topics", Trust.CONVERSATIONAL, "wiki", ("topics_list", "topics_read"))

def test_routing_text_exact():
    assert routing_text([BANK, WIKI], "kp_search_all") == (
        "How to choose (unless the user names a source):\n"
        "1. Pick the sources whose purpose fits the question (list above).\n"
        "   None clearly fits: kp_search_all, then follow up in the sources it hits.\n"
        "2. Among fitting sources, go from most to least trustworthy, overview before detail:\n"
        "   - facts (curated): facts_list to see which pages exist and how recent they are, "
        "facts_search to find passages, facts_read to read a whole page\n"
        "   - mem (conversational): mem_explore to get an overview, mem_recall to find specifics, mem_reflect to analyze\n"
        "3. Sources disagree: say so; for current facts the more trustworthy source wins."
    )

def test_without_search_all_no_fallback_line():
    assert "None clearly fits" not in routing_text([WIKI], None)

def test_routes_sorted_by_trust_then_kind():
    assert [r.name for r in ordered([BANK, TOPICS, WIKI])] == ["facts", "topics", "mem"]

def test_source_without_known_tools_is_left_out():
    odd = Route("odd", Trust.CURATED, None, ("odd_whoami",))
    assert "odd" not in routing_text([odd, WIKI], None)

def test_no_routes_no_section():
    assert routing_text([], "kp_search_all") == ""
    assert routing_text([Route("odd", Trust.CURATED, None, ("odd_whoami",))], None) == ""
```

Dazu in `tests/core/test_stand.py` ein Test, dass `stand.routes({"alpha"})` nur alpha liefert, mit `kind` aus der Spec und nur Read-Tools; in `tests/interfaces/test_server.py` ein Test, dass `client.instructions` „How to choose“ enthält, wenn die FakeSource ein Tool `alpha_search` anbietet, und nicht, wenn sie nur `alpha_echo` hat.

- [ ] **Step 2: Tests laufen lassen, sie schlagen fehl**

Run: `rtk proxy uv run pytest -q tests/core/test_routing.py tests/core/test_stand.py tests/interfaces/test_server.py`
Expected: FAIL (ImportError `thalamus.core.routing`)

- [ ] **Step 3: Implementieren**

`routing_text`: pro Route in `ordered`-Reihenfolge die Tools nach `VERB_HINTS` sortiert, Treffer nur bei exakt `f"{name}_{verb}"` (so fällt `mem_pages_search` nicht unter `search`); Teile mit `", "` verbunden. `build_instructions` hängt den Text mit einer Leerzeile an, wenn er nicht leer ist. `_instructions` übergibt `stand.routes(grant.read)`, und `SEARCH_ALL_TOOL` nur, wenn `stand.search_all` und `grant.read`.

- [ ] **Step 4: Tests grün, ganze Suite**

Run: `rtk proxy uv run pytest -q`
Expected: alle grün (bestehende Instructions-Tests bleiben, sie prüfen nur enthaltene Zeilen)

- [ ] **Step 5: Commit**

```bash
git add src/thalamus/core/routing.py src/thalamus/core/stand.py src/thalamus/interfaces/mcp/server.py tests/core tests/interfaces/test_server.py
git commit -m "feat(mcp): instructions suggest an order over the readable sources"
```

### Task 3: Doku und Messskript

**Files:**
- Modify: `docs/tools.md` (Abschnitt `<wiki>_list`, Abschnitt Instructions), `docs/architecture.md` (Instructions)
- Create: `scripts/probe_routing.py`

- [ ] **Step 1: Doku nachziehen.** `<wiki>_list`: neue Felder und `type`. Instructions: Abschnitt „How to choose“, wie er entsteht (Trust, Art, vorhandene Tools), dass Nutzer ihn nicht konfigurieren.
- [ ] **Step 2: Doku-Tests**

Run: `rtk proxy uv run pytest -q tests/test_docs.py`
Expected: PASS

- [ ] **Step 3: Messskript.** `scripts/probe_routing.py --url URL --token-env VAR questions.txt`: verbindet sich per FastMCP-Client, gibt die Instructions aus, ruft pro Frage `<wiki>_list` jedes Wikis, `<wiki>_search` und `<bank>_explore` auf (Namen aus `list_tools`) und schreibt eine Tabelle Frage × Tool × Bytes × Sekunden. Kein Paket-Code, keine Tests; der Token kommt nur aus der Umgebung.
- [ ] **Step 4: Commit**

```bash
git add docs/tools.md docs/architecture.md scripts/probe_routing.py
git commit -m "docs: source order in instructions, richer wiki list; add routing probe"
```
