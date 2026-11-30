# Plan 25: Reihenfolge auch ohne Instructions — Implementierungsplan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Clients, die die Server-Instructions nicht weitergeben, bekommen die Reihenfolge trotzdem: als Tool `memory_guide`, als Resource `thalamus://guide` und als Einstiegs-Hinweis in den Wiki-Tool-Texten; dazu eine Zeitregel für Widersprüche bei gleichem Trust in Schritt 3 und in den Standard-Purposes der Gesprächsquellen.

**Architecture:** `build_instructions` bleibt die einzige Quelle des Textes; Tool und Resource rufen es beim Abruf für den anfragenden Principal auf. Beide entstehen im bestehenden `LiveTools`-Provider neben `fetch_result`. Die Zeitregel ist eine Konstante, die drei Standard-Purposes hängen sie an; sonst bleiben deren Texte gleich.

**Tech Stack:** Python 3.14, FastMCP 4.0.11, pytest (`uv run pytest -q`).

**Spec:** `docs/superpowers/specs/2026-11-30-routing-ohne-instructions-design.md`. Baut auf Plan 23 und 24 auf. Low hanging fruit: nichts darüber hinaus.

## Global Constraints

- Code, Kommentare, Tool-Texte, Commit-Messages englisch; Plan deutsch.
- Eine Quelle der Wahrheit: Tool und Resource liefern exakt `build_instructions(...)` für den Aufrufer, kein eigener Text.
- Eigene Purposes werden nicht verändert; Standard-Purposes bekommen nur den angehängten Satz `NEWER_WINS`, kein Wort fällt weg, keine Ausnahme für eine Art.
- Kein `ruff format` übers Repo; nur `uvx ruff check` auf geänderte Dateien.
- Merge und Push nur auf Wort des Users.

## Review Focus

1. Token ohne Leserecht: kein `memory_guide` in der Tool-Liste, keine Resource gelistet, Lesen von `thalamus://guide` scheitert wie bei einer unbekannten Resource. → Task 2, `test_guide_needs_a_read_right`.
2. Token mit `wait`: `memory_guide` antwortet direkt mit dem Text, nie mit einem Ticket. → Task 2, `test_guide_answers_without_ticket`.
3. Ohne konfiguriertes `memory_search_all`: `memory_guide` wird trotzdem angeboten. → Task 2, `test_guide_tool_returns_the_instructions` (Fixture ohne search_all).
4. Quelle ohne `<name>_read` (fremde Art): der Einstiegs-Hinweis betrifft nur Wiki-Tools, andere Tool-Texte bleiben gleich. → Task 1, `test_search_and_list_name_the_entry_pages` (nur Wiki-Capabilities geändert).
5. Vor dem Handshake / ohne Token: `_list_resources` liefert eine leere Liste, keine Ausnahme. → Task 2, im selben Test wie 1 über einen Aufruf ohne Principal (`LiveTools._list_resources` direkt).

---

### Task 1: Zeitregel, Einstiegs-Hinweis in Wiki-Tools (A)

**Files:**
- Modify: `src/thalamus/core/routing.py` (Schritt 3, Konstante), `src/thalamus/sources/hindsight/config.py` (`DEFAULT_PURPOSE`), `src/thalamus/core/resolve.py` (`WIKI_PURPOSE`, `HINDSIGHT_PURPOSE`), `src/thalamus/sources/wiki/capabilities.py` (Texte von `_search`, `_list`)
- Test: `tests/core/test_routing.py`, `tests/core/test_resolve.py`, `tests/sources/hindsight/test_config.py`, `tests/sources/wiki/test_capabilities.py`
- Doku: `docs/tools.md` (Absatz „How to choose“, Wiki-Tools)

**Interfaces:**
- Produces: `routing.NEWER_WINS: str` = `"At the same trust, the newer statement wins for decisions and preferences, so compare dates."`; als letzter Satz angehängt an `DEFAULT_PURPOSE` (Hindsight), `WIKI_PURPOSE` und `HINDSIGHT_PURPOSE` (per Import, nicht abgeschrieben; bei Importzyklus nach `thalamus.core.envelope` neben `Trust`).
- Schritt 3 (exakt): `"3. Sources disagree: say so; for current facts the more trustworthy source wins; at the same trust, for decisions and preferences the newer one wins (compare dates)."`
- Hinweis in `_search` und `_list` (exakt, ans Ende des jeweiligen Textes): `f"For an overview read the wiki's INDEX.md or README.md with {n}_read, if it has one."`

- [ ] **Step 1: Tests schreiben/anpassen**

```python
# tests/core/test_routing.py — test_routing_text_exact: letzte Zeile auf den neuen Schritt 3
assert text.splitlines()[-1] == (
    "3. Sources disagree: say so; for current facts the more trustworthy source wins; "
    "at the same trust, for decisions and preferences the newer one wins (compare dates).")

# tests/sources/hindsight/test_config.py
def test_default_purpose_ends_with_the_newer_rule():
    assert DEFAULT_PURPOSE.endswith(NEWER_WINS)
    assert "for past context and decisions this memory wins" in DEFAULT_PURPOSE  # nichts fällt weg

# tests/core/test_resolve.py — die Gleichheits-Asserts für WIKI_PURPOSE und HINDSIGHT_PURPOSE um " " + NEWER_WINS am Ende ergänzen

# tests/sources/wiki/test_capabilities.py
def test_search_and_list_name_the_entry_pages(...):
    texts = {c.name: c.description for c in source.capabilities()}
    hint = "For an overview read the wiki's INDEX.md or README.md with wiki_read, if it has one."
    assert texts["wiki_search"].endswith(hint) and texts["wiki_list"].endswith(hint)
```

- [ ] **Step 2: Laufen lassen, schlägt fehl** — `uv run pytest -q tests/core/test_routing.py tests/core/test_resolve.py tests/sources/hindsight/test_config.py tests/sources/wiki/test_capabilities.py` → FAIL.

- [ ] **Step 3: Implementieren** wie unter Interfaces. Absatz in `docs/tools.md` ergänzen.

- [ ] **Step 4: Grün** — ganze Suite `uv run pytest -q` → PASS (weitere Erwartungen, die die alten Texte wörtlich prüfen, anpassen); `uvx ruff check` auf die geänderten Dateien.

- [ ] **Step 5: Commit** — `feat(mcp): newer statement wins at equal trust; wiki tools name their entry page`
### Task 2: Tool `memory_guide` und Resource `thalamus://guide` (B, C)

**Files:**
- Modify: `src/thalamus/interfaces/mcp/server.py` (`_instructions`, `LiveTools`)
- Test: `tests/interfaces/test_server.py`
- Doku: `docs/tools.md` (neues Tool, Resource), `docs/architecture.md` (Satz zu den vier Wegen)

**Interfaces:**
- Consumes: `build_instructions`, `_principal()`, `resolve_rights`, `Stand.purposes/routes/search_all` (alle vorhanden).
- Produces in `server.py`:
  - `GUIDE = f"{NAME}_guide"` (= `"memory_guide"`, `NAME` aus `thalamus.core.search_all`), `GUIDE_URI = "thalamus://guide"`.
  - `GUIDE_DESCRIPTION` (exakt): `"Which of your memory sources fits a question and in which order to use them: every source you may read with its trust and purpose, and the suggested order. Call it first when unsure where to look."`
  - `_guide(live: Live, principal: Principal | None) -> str | None`: None ohne Principal oder ohne Leserecht, sonst der Text wie heute `_instructions`. `_instructions` nutzt es (ohne Principal/Recht weiter `build_instructions([])`).
  - `LiveTools._tools`: hängt das Guide-Tool an, wenn `grant.read` nicht leer ist (vor `fetch_result`). Das Tool ist ein `FunctionTool` ohne Argumente wie `self._fetch`; es läuft nicht über `_run`/`_ticket`, also nie als Ticket.
  - `LiveTools._list_resources()` / `_get_resource(uri, version=None)`: eine Resource (Name `guide`, `mime_type="text/plain"`, Beschreibung `GUIDE_DESCRIPTION`), deren Inhalt beim Lesen `_guide(...)` ist; ohne Recht leere Liste bzw. None.

- [ ] **Step 1: Tests schreiben**

```python
async def test_guide_tool_returns_the_instructions(log_path):
    async with server([SearchSource("alpha")], log_path) as mcp, asgi_client(mcp, auth="tok-hermes") as client:
        names = [t.name for t in await client.list_tools()]
        result = await client.call_tool("memory_guide", {})
        assert "memory_guide" in names
        assert result.content[0].text == client.instructions

async def test_guide_resource_returns_the_instructions(log_path):
    async with server([SearchSource("alpha")], log_path) as mcp, asgi_client(mcp, auth="tok-hermes") as client:
        listed = await client.list_resources()
        assert [str(r.uri) for r in listed] == ["thalamus://guide"]
        assert (await client.read_resource("thalamus://guide"))[0].text == client.instructions

async def test_guide_needs_a_read_right(log_path):
    # Token ohne Leserecht (Fixture-Token ohne read, oder eines anlegen nach dem Muster der Rechte-Tests)
    # → "memory_guide" nicht in list_tools, list_resources == [], read_resource("thalamus://guide") wirft
    # Außerdem: LiveTools._list_resources() ohne Principal → []

async def test_guide_answers_without_ticket(log_path):
    # Token mit wait (Muster der fetch_result-Tests): call_tool("memory_guide") liefert den Text, kein Ticket
```

- [ ] **Step 2: Laufen lassen, schlägt fehl** — `uv run pytest -q tests/interfaces/test_server.py -k guide` → FAIL.

- [ ] **Step 3: Implementieren** wie unter Interfaces. Die Resource als `FunctionResource` (oder `TextResource`, neu gebaut je Abruf), damit der Text beim Lesen für den aktuellen Principal und den aktuellen Stand entsteht. Doku nachziehen.

- [ ] **Step 4: Grün** — ganze Suite `uv run pytest -q` → PASS (Tests, die die Tool-Liste wörtlich vergleichen, um `memory_guide` erweitern); `uvx ruff check` auf die geänderten Dateien.

- [ ] **Step 5: Commit** — `feat(mcp): memory_guide tool and thalamus://guide resource carry the instructions`
