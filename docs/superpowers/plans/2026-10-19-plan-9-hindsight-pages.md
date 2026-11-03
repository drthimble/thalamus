# knowledge-proxy Plan 9: Hindsight Knowledge Pages

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Die Hindsight-Quelle bekommt drei lesende Tools für Hindsights Knowledge Pages: `hindsight_pages_tree`, `hindsight_pages_search`, `hindsight_pages_read`. Sie sind immer da, laufen unter `hindsight:read`, haben keinen Schalter und liefern leere Listen, solange es keine Seiten gibt.

**Architecture:** Ein neues Modul `sources/hindsight/pages.py` macht aus den drei Upstream-Ergebnissen Items: den Baum flach mit Ordnerpfad, Treffer und Seite als `synthesized`. `capabilities.py` verdrahtet die drei Tools wie `recall`/`reflect` über `HindsightUpstream.call`. `USED_BY` nimmt die drei Upstream-Tools auf; das Lock entsteht mit `kp upstream accept` gegen die laufende Instanz. Core, Envelope, Render und Server bleiben unverändert.

**Tech Stack:** Python 3.13, uv, FastMCP 4.0.11, pydantic, pytest (asyncio auto, `--import-mode=importlib`). Keine neue Abhängigkeit, kein `uv lock`.

**Spec:** `docs/superpowers/specs/2026-10-19-hindsight-pages-design.md` (dazu Haupt-Design `2026-10-05-knowledge-proxy-design.md` §5, §8). Mit dem User entworfen am 2026-10-19.

**Voraussetzung:** Basis `2cd6c5c` (738 passed, ~45 s). Unverändert genutzt: `core.envelope` (`Envelope`, `Item`), `core.source.SourceError`, `core.capability.Capability`, `HindsightUpstream.call(tool, arguments, timeout)`, `HindsightTools._envelope`, die Fixture `hindsight_server` (`tests/sources/hindsight/conftest.py`).

**Umgebung (für jeden Task):** nur im Worktree arbeiten; git immer als `/usr/bin/git …` (der RTK-Hook schreibt `git` zu `rtk git` um, das blockt der Worktree-Schutz); echte pytest-Ausgabe mit `rtk proxy uv run pytest -q …`; ein Befehl pro Shell-Aufruf; Dateien mit dem Write- oder Edit-Tool. Commit-Trailer: der des eigenen Modells. Keine Proben, die einen Key oder Token ausgeben. Tests laufen nur gegen Fakes; nur Task 1 (Probe) und Task 3 (`accept`) sprechen die echte Instanz an.

**Zugang zur echten Instanz (Task 1 Step 5, Task 3 Step 5–6):** Seit Etappe 4 lauscht Hindsight nur auf `127.0.0.1:30007` des Mac Mini (am 2026-10-19 vom Laptop aus: `curl` exit 7). Für diese drei Schritte gibt der User Hindsight direkt für den Laptop frei, ohne Proxy (Task 1 Step 1); die Befehle laufen dann mit `knowledge-proxy.local.toml` (URL `http://192.0.2.10:30007/mcp/knowledge/`). Erreichbarkeit vorher prüfen: `curl -s -o /dev/null -w '%{http_code}\n' --max-time 4 http://192.0.2.10:30007/health` liefert einen HTTP-Code statt `000`. Code und Tests brauchen die Instanz nicht.

**Reihenfolge:** Task 1 ist Sache des Users und kann parallel zu Task 2 laufen. Task 3 braucht Task 1. Ist Task 1 nicht erledigt, endet die Arbeit nach Task 2; der Zweig wird nicht gemergt, bevor Task 3 gelaufen ist (Spec §6a).

**Bewusst nicht im Plan** (Spec §2): REST-API, schreibende Knowledge-Base-Tools, Pages in `memory_search_all` (`search_hits` bleibt `recall`), `tags`-Filter, Pages in `explore`, ein Config-Schalter oder eigener Scope, eine eigene Zeile in `kp smoke` (der Drift-Check deckt fehlende Upstream-Tools ab).

## Global Constraints

- Scope der drei Tools: `<name>:read`, derselbe wie `explore`/`recall`/`reflect`; kein neuer Config-Schlüssel in `HindsightConfig` (Spec §2, §4).
- Trust der Quelle (`conversational`), keine Herabstufung pro Item. `synthesized: true` an Suchtreffern und an der gelesenen Seite, nicht an Baum-Items (Spec §5).
- Pro Aufruf das Limit `cfg.timeout`, `Capability.timeout = cfg.timeout + 5` (Spec §5).
- `meta`-Datumsfelder als `YYYY-MM-DD` (die ersten 10 Zeichen), Name `updated` wie bei Observations; leere Felder fallen weg (Spec §5).
- `SourceError`-Texte bleiben generisch; Upstream-Text (z. B. „not found in bank …“) erreicht nie den Client (Haupt-Design §8).
- Nur MCP, kein REST-Client (Spec §2).
- Code, Kommentare, Tool-Texte und Commit-Messages Englisch; Testinhalte erfunden.

## Review Focus

- **Leere Knowledge Base** (`{"roots": []}`, Normalfall bis Seiten angelegt sind): leere Item-Liste, kein Fehler; die Beschreibung von `pages_tree` verweist dann auf `explore`. Test: `test_pages_tree_of_an_empty_base_is_empty` (Task 2).
- **Frisch angelegte Seite ohne Refresh** (`timestamp`, `tags`, `description` = `None`): Item ohne diese Felder, kein Absturz. Test: `test_tree_items_tolerate_a_page_without_refresh` (Task 2).
- **Unbekannte oder veraltete `page_id`**: generischer `SourceError`, kein Upstream-Text. Test: `test_pages_read_of_an_unknown_page_is_a_generic_error` (Task 2).
- **`limit` außerhalb 1–50**: wird vor dem Upstream abgewiesen, nicht still geklemmt. Test: `test_pages_search_rejects_a_limit_out_of_range` (Task 2).
- **Hindsight mit Allowlist ohne die drei Tools**: Smoke rot mit den drei Namen, `recall` läuft weiter (mit `upstream_drift`). Test: `test_smoke_fails_without_the_knowledge_base_tools` (Task 3).

---

### Task 1: Hindsight vorbereiten und Live-Probe (User, manuell)

**Files:**
- Create (nur Scratchpad, nicht im Repo): `probe_pages.py`

**Interfaces:**
- Consumes: `core.config.load_config(path) -> AppConfig`, `core.registry.build_sources(config) -> list[Source]`, `HindsightSource.upstream`.
- Produces: bestätigte Formen von Baum, Treffer und Seite (Spec §3) für Task 2; eine Instanz, gegen die Task 3 `accept` laufen kann.

- [ ] **Step 1 (User): Allowlist und Zugang.** In Hindsights `HINDSIGHT_API_MCP_ENABLED_TOOLS` `get_knowledge_base_tree,search_knowledge_base,get_knowledge_page` ergänzen, Hindsight direkt für den Laptop freigeben (siehe „Zugang zur echten Instanz“), Hindsight neu starten.
- [ ] **Step 2 (User, optional zuerst): Refresh-Default.** Wer der Empfehlung aus Spec §1.1 folgt, setzt `knowledge_page_default_trigger` der Bank vor dem Anlegen (er gilt beim Anlegen), z. B. `{"refresh_after_consolidation": false, "refresh_cron": "0 3 * * *", "full_refresh_cron": "0 4 * * 0"}`.
- [ ] **Step 3 (User): Zwei Seiten anlegen** (Control Plane oder `hindsight` CLI), eine davon in einem Ordner. Warten, bis beide nach dem ersten Refresh Inhalt zeigen.
- [ ] **Step 4: Probe-Skript ins Scratchpad schreiben.**

```python
"""One-off probe (plan 9, Task 1): shapes of the live knowledge-base tools. Not part of the repository."""

import asyncio
import os

from knowledge_proxy.core.config import load_config
from knowledge_proxy.core.registry import build_sources


def first_page(nodes):
    for node in nodes:
        if node.get("kind") == "page":
            return node
        found = first_page(node.get("children") or [])
        if found:
            return found
    return None


async def main():
    source = next(s for s in build_sources(load_config(os.environ["KP_CONFIG"])) if s.name == "hindsight")
    up = source.upstream
    tree = await up.call("get_knowledge_base_tree", {})
    roots = tree["roots"]
    print("tree keys:", sorted(tree), "roots:", len(roots))
    folder = next((n for n in roots if n.get("kind") == "folder"), None)
    print("folder node:", folder and {k: v for k, v in folder.items() if k != "children"})
    page = first_page(roots)
    print("page node:", page)
    search = await up.call("search_knowledge_base", {"query": page["name"], "limit": 3})
    print("search keys:", sorted(search), "first hit:", search["results"][:1])
    read = await up.call("get_knowledge_page", {"page_id": page["id"]})
    print("page keys:", sorted(read), "timestamp:", repr(read.get("timestamp")))
    print("markdown head:", str(read.get("markdown"))[:300])


asyncio.run(main())
```

- [ ] **Step 5: Probe laufen lassen** (im Worktree, damit `knowledge_proxy` aus dem Worktree kommt):

Run: `KP_CONFIG=/Users/me/PycharmProjects/knowledge-proxy/knowledge-proxy.local.toml rtk proxy uv run python <scratchpad>/probe_pages.py`
Expected: Ausgabe ohne Traceback. Prüfen gegen Spec §3:
- Seiten-Knoten mit `id` (`kp-…`), `kind`, `name`, `description`, `tags`, `timestamp`, dazu `is_stale` und/oder `trigger`, wenn 0.10.2 sie schon hat.
- Der Treffer trägt dieselbe `id` wie der Knoten und hat `snippet`, `source_query`, `updated_at`.
- Die Seite hat `markdown` mit Frontmatter.
- `timestamp`/`updated_at` sind ISO-Strings (die ersten 10 Zeichen sind das Datum).

- [ ] **Step 6: Abweichungen festhalten.** Weicht etwas ab, eine Notiz unter diesem Task ergänzen („Probe 2026-…: …“) und die Testdaten bzw. die Abbildung in Task 2 daran anpassen. Abweichungen gehen vor Spec §3.

**Ergebnis 2026-10-19 (Steps 1, 3, 5, 6 erledigt; Step 2 nicht gesetzt, die Seiten haben den Default-Trigger).** Der User hat Hindsight direkt für den Laptop freigegeben und als MCP-Server `hindsight-dev` in Claude eingetragen; die Probe lief über dessen Tools statt über das Skript aus Step 4. Zwei Seiten: „Home Architecture“ auf oberster Ebene (mit Inhalt), „Thimo's Engineering Process“ im Ordner `testfolder` (noch ohne Inhalt). Alle Formen wie in Spec §3; für Task 2 relevant:
- Baum: Wurzeln in Hindsights Reihenfolge (hier Seite vor Ordner). Seiten-IDs `kp-<32 hex>`, Ordner-IDs `kf-<32 hex>`. Seiten-Knoten haben `trigger` (Dict) und `is_stale` (bool); `tags` ist `[]`.
- Zeitstempel sind ISO mit Mikrosekunden (`2026-10-19T19:42:33.148943+00:00`), die ersten 10 Zeichen sind das Datum.
- Treffer-`id` = Knoten-ID = `page_id` von `get_knowledge_page`; `score` kommt auch als Ganzzahl (`1`).
- Seite ohne Inhalt: `markdown` = Frontmatter plus `No content yet.`, `snippet` = `No content yet.`; `timestamp` ist dann die Anlagezeit.
- Seite: `type` ist `"knowledge-page"`; leere `tags` fehlen im Frontmatter.
- Leere Knowledge Base: `{"roots": []}` bzw. `{"results": [], "total": 0}`; unbekannte ID: `{"error": "Knowledge page '<id>' not found in bank 'knowledge'"}`.

---

### Task 2: Die drei Page-Tools

**Files:**
- Create: `src/knowledge_proxy/sources/hindsight/pages.py`
- Modify: `src/knowledge_proxy/sources/hindsight/capabilities.py` (Import, drei Capabilities am Ende der Liste von `capabilities()`)
- Modify: `tests/sources/hindsight/conftest.py` (Fake bekommt die drei Upstream-Tools)
- Create: `tests/sources/hindsight/test_pages.py`
- Modify: `tests/sources/hindsight/test_capabilities.py`, `tests/sources/hindsight/test_isolation.py`, `tests/sources/hindsight/test_source.py` (Tool-Liste in `test_missing_upstream_tool_adds_a_warning_and_hides_no_tool`)
- Modify (Doku): `src/knowledge_proxy/sources/hindsight/README.md`, `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md` (§6 Purpose, §8 Tabelle), `config.example.toml` (Purpose)

**Interfaces:**
- Produces in `pages.py`:
  - `day(value: Any) -> str | None`: die ersten 10 Zeichen von `str(value)`, `None` für leere Werte.
  - `tree_items(data: dict[str, Any]) -> list[Item]`: aus `{"roots": [...]}`.
  - `hit_items(data: dict[str, Any]) -> list[Item]`: aus `{"results": [...], "total": n}`.
  - `page_item(data: dict[str, Any]) -> Item`: aus dem Ergebnis von `get_knowledge_page`.
- Produces in `capabilities()`: `{n}_pages_tree()`, `{n}_pages_search(query: str, limit: Annotated[int, Field(ge=1, le=50)] = 10)`, `{n}_pages_read(page_id: Annotated[str, Field(min_length=1)])`, alle mit Scope `{n}:read` und `timeout=cfg.timeout + 5`.
- Produces in `make_fake_hindsight`: Parameter `include_pages=True`, `pages_tree=None` (Liste der Wurzeln; `None` = Default-Baum), `pages_hits=None` (Callable `query -> list`; `None` = Default-Treffer), `pages=None` (Dict `id -> Seite`; `None` = Default-Seiten). Aufrufe landen in `state["calls"]` als `("get_knowledge_base_tree", None, None)`, `("search_knowledge_base", query, limit)`, `("get_knowledge_page", page_id, None)`. Eine unbekannte `page_id` liefert `{"error": f"Knowledge page '{page_id}' not found in bank 'knowledge'"}`.

- [ ] **Step 1: Fake erweitern** (`conftest.py`). Die drei Tools nur bei `include_pages` registrieren, `annotations={"readOnlyHint": True}`, Signaturen wie upstream: `get_knowledge_base_tree() -> dict`, `search_knowledge_base(query: str, limit: int = 10) -> dict` (gibt `hits(query)[:limit]` und `total` zurück), `get_knowledge_page(page_id: str) -> dict`. Default-Baum (Formen aus Spec §3):

```python
DEFAULT_TREE = [
    {"id": "kf-homelab", "kind": "folder", "name": "Homelab", "parent_id": None, "managed": False,
     "timestamp": "2026-10-01T08:00:00+00:00", "children": [
         {"id": "kf-net", "kind": "folder", "name": "Network", "parent_id": "kf-homelab", "managed": False,
          "timestamp": "2026-10-01T08:00:00+00:00", "children": [
              {"id": "kp-ports", "kind": "page", "name": "Ports", "parent_id": "kf-net", "managed": False,
               "mental_model_id": "mm-1", "description": "Which ports do the services use?", "tags": ["homelab"],
               "timestamp": "2026-10-18T03:00:00.148943+00:00", "is_stale": True,
               "trigger": {"mode": "delta", "refresh_after_consolidation": True}},
          ]},
         {"id": "kf-empty", "kind": "folder", "name": "Empty", "parent_id": "kf-homelab", "managed": False,
          "timestamp": "2026-10-01T08:00:00+00:00", "children": []},
     ]},
    {"id": "kp-stack", "kind": "page", "name": "Stack", "parent_id": None, "managed": False,
     "mental_model_id": "mm-2", "description": "What runs where?", "tags": [],
     "timestamp": "2026-10-17T03:00:00+00:00", "is_stale": False},
]
```

Default-Treffer: eine Liste mit `{"id": "kp-ports", "name": "Ports", "mental_model_id": "mm-1", "source_query": "Which ports do the services use?", "snippet": f"Ports about {query}", "score": 1.0, "updated_at": "2026-10-18T03:00:00+00:00"}`. Default-Seiten: `{"kp-ports": {"id": "kp-ports", "name": "Ports", "type": "knowledge-page", "description": "Which ports do the services use?", "tags": ["homelab"], "timestamp": "2026-10-18T03:00:00+00:00", "markdown": "---\nid: kp-ports\ntitle: Ports\n---\n\n# Ports\n\nHindsight listens on 8888."}}`.

- [ ] **Step 2: Failing Tests für die Abbildung** (`test_pages.py`). `TREE`, `HIT` und `PAGE` sind Modulkonstanten in `test_pages.py`: Kopien von Default-Baum, Default-Treffer (mit `query = "q"`) und Default-Seite aus Step 1, nicht aus `conftest.py` importiert.

```python
def test_tree_items_flatten_pages_with_folder_path():
    items = tree_items({"roots": TREE})  # TREE: Homelab/Network/Ports (stale), leerer Ordner, Stack oben
    assert [i.ref for i in items] == ["kp-ports", "kp-stack"]
    ports, stack = items
    assert (ports.title, ports.content) == ("Ports", "Which ports do the services use?")
    assert ports.meta == {"path": "Homelab / Network", "tags": "homelab", "updated": "2026-10-18", "stale": True}
    assert stack.meta == {"updated": "2026-10-17"}  # top level, no tags, is_stale false: nothing else
    assert not ports.synthesized

def test_tree_items_skip_unknown_kinds_and_non_dicts():
    roots = [{"id": "x", "kind": "link", "name": "X"}, "junk", {"id": "kp-a", "kind": "page", "name": "A"}]
    assert [i.ref for i in tree_items({"roots": roots})] == ["kp-a"]

def test_tree_items_tolerate_a_page_without_refresh():
    page = {"id": "kp-new", "kind": "page", "name": "New", "description": None, "tags": None, "timestamp": None}
    [item] = tree_items({"roots": [page]})
    assert (item.content, item.meta) == ("", {})

def test_tree_items_of_an_empty_base():
    assert tree_items({"roots": []}) == []

@pytest.mark.parametrize("data", [{}, {"roots": None}, {"roots": "x"}])
def test_tree_items_reject_a_missing_tree(data):
    with pytest.raises(SourceError, match="hindsight get_knowledge_base_tree returned no tree"):
        tree_items(data)

def test_hit_items_map_snippet_question_and_date():
    [item] = hit_items({"results": [HIT], "total": 1})  # HIT wie der Default-Treffer, snippet "Ports about q"
    assert (item.ref, item.title, item.content) == ("kp-ports", "Ports", "Ports about q")
    assert item.synthesized
    assert item.meta == {"question": "Which ports do the services use?", "updated": "2026-10-18"}  # no score

@pytest.mark.parametrize("data", [{}, {"results": None}])
def test_hit_items_reject_a_missing_list(data):
    with pytest.raises(SourceError, match="hindsight search_knowledge_base returned no result list"):
        hit_items(data)

def test_page_item_keeps_the_markdown():
    item = page_item(PAGE)  # PAGE wie die Default-Seite
    assert (item.ref, item.title) == ("kp-ports", "Ports")
    assert item.content.startswith("---\nid: kp-ports")
    assert item.synthesized
    assert item.meta == {"updated": "2026-10-18"}

@pytest.mark.parametrize("data", [{}, {"id": "kp-a", "markdown": None}, {"markdown": "x"}])
def test_page_item_rejects_a_result_without_page(data):
    with pytest.raises(SourceError, match="hindsight get_knowledge_page returned no page"):
        page_item(data)
```

- [ ] **Step 3: Rot prüfen.**

Run: `rtk proxy uv run pytest -q tests/sources/hindsight/test_pages.py`
Expected: Fehler beim Sammeln (`ModuleNotFoundError: knowledge_proxy.sources.hindsight.pages`).

- [ ] **Step 4: `pages.py` schreiben.** Modul-Docstring: `"""Hindsight knowledge pages (>= 0.9.2): upstream results -> envelope items."""`. `tree_items` geht die Wurzeln in Tiefensuche durch, trägt die Namen der Ordner als Pfad mit (`" / ".join`), macht aus `kind == "page"` ein Item und überspringt andere Arten und Nicht-Dicts. `tags` kommagetrennt wie `memory_item` (`", ".join(str(t) for t in tags if t)`), `stale` nur bei `is_stale is True`, leere Werte raus wie in `memory_item`. `ref` ist `str(node["id"])` bzw. `str(data["id"])`; Knoten und Treffer ohne `id` fallen weg; fehlt der Seite `id` oder ist `markdown` kein String, wirft `page_item`.

- [ ] **Step 5: Grün prüfen.**

Run: `rtk proxy uv run pytest -q tests/sources/hindsight/test_pages.py`
Expected: alle bestanden.

- [ ] **Step 6: Failing Tests für die Tools.** In `test_capabilities.py` `test_names_scopes_and_descriptions` ändern und neue Tests:

```python
def test_names_scopes_and_descriptions():
    caps = tools("http://unused/mcp")
    assert set(caps) == {"explore", "recall", "reflect", "pages_tree", "pages_search", "pages_read"}
    assert {cap.scope for cap in caps.values()} == {"hindsight:read"}
    assert "hindsight_recall" in caps["explore"].description
    assert "hindsight_explore" in caps["pages_tree"].description  # empty base: where to go instead
    assert "hindsight_pages_tree" in caps["pages_read"].description  # where page ids come from

async def test_pages_tree_lists_pages(hindsight_server):
    url, state = await hindsight_server()
    env = await tools(url)["pages_tree"].handler()
    assert env.trust is Trust.CONVERSATIONAL
    assert [i.ref for i in env.items] == ["kp-ports", "kp-stack"]
    assert state["calls"][-1] == ("get_knowledge_base_tree", None, None)

async def test_pages_tree_of_an_empty_base_is_empty(hindsight_server):
    url, _ = await hindsight_server(pages_tree=[])
    assert (await tools(url)["pages_tree"].handler()).items == []

async def test_pages_search_passes_query_and_limit(hindsight_server):
    url, state = await hindsight_server()
    env = await tools(url)["pages_search"].handler(query="ports", limit=5)
    assert state["calls"][-1] == ("search_knowledge_base", "ports", 5)
    assert env.items[0].content == "Ports about ports"
    assert env.items[0].synthesized

async def test_pages_read_returns_the_page(hindsight_server):
    url, state = await hindsight_server()
    env = await tools(url)["pages_read"].handler(page_id="kp-ports")
    assert state["calls"][-1] == ("get_knowledge_page", "kp-ports", None)
    assert env.items[0].content.startswith("---")
    assert env.items[0].synthesized

async def test_pages_read_of_an_unknown_page_is_a_generic_error(hindsight_server):
    url, _ = await hindsight_server()
    with pytest.raises(SourceError) as exc:
        await tools(url)["pages_read"].handler(page_id="kp-gone")
    assert str(exc.value) == "hindsight get_knowledge_page failed (upstream error)"
    assert "not found" not in str(exc.value)
```

In `test_isolation.py`:

```python
@pytest.mark.parametrize("limit", [0, 51])
async def test_pages_search_rejects_a_limit_out_of_range(hindsight_server, tmp_path, limit):
    url, state = await hindsight_server()
    async with asgi_client(facade(url, tmp_path), auth="client-token") as client:
        result = await client.call_tool(
            "hindsight_pages_search", {"query": "q", "limit": limit}, raise_on_error=False
        )
    assert result.is_error
    assert not [c for c in state["calls"] if c[0] == "search_knowledge_base"]  # rejected before the upstream
```

In `test_source.py` `test_missing_upstream_tool_adds_a_warning_and_hides_no_tool`: `listed` wird
`["hindsight_explore", "hindsight_pages_read", "hindsight_pages_search", "hindsight_pages_tree", "hindsight_recall", "hindsight_reflect"]`.

- [ ] **Step 7: Rot prüfen.**

Run: `rtk proxy uv run pytest -q tests/sources/hindsight`
Expected: Fehlschläge in den neuen bzw. geänderten Tests (`KeyError: 'pages_tree'`, Tool-Liste, `hindsight_pages_search` unbekannt); alle übrigen bestehen.

- [ ] **Step 8: Die drei Capabilities in `capabilities.py`.** Nach `reflect` in `capabilities()` drei Closures, je ein `self.upstream.call(<upstream-tool>, <args>, timeout=cfg.timeout)` und die Abbildung aus `pages.py` in `self._envelope(...)`. `USED_BY` bleibt in diesem Task unverändert (Task 3). Die Beschreibungen wörtlich:
  - `pages_tree`: `"Prepared overviews (knowledge pages) that Hindsight keeps on chosen topics, synthesized from memory. Lists every page with its folder path, the question it answers, tags and updated (its last refresh); stale means memories arrived since then. An empty list means no overviews exist: use {n}_explore instead. Read a page with {n}_pages_read, find one with {n}_pages_search."`
  - `pages_search`: `"Find knowledge pages (prepared overviews) by keyword and meaning; fast, no LLM. Returns ranked pages with a short snippet, the question each answers and updated (last refresh). limit 1-50. Read a hit in full with {n}_pages_read."`
  - `pages_read`: `"Read one knowledge page in full: a markdown overview Hindsight synthesized from memory on a chosen topic and refreshes as memories arrive (synthesized, not a stored fact). updated is the last refresh; for the latest individual facts use {n}_recall. page_id comes from {n}_pages_tree or {n}_pages_search."`

- [ ] **Step 9: Grün prüfen.**

Run: `rtk proxy uv run pytest -q`
Expected: 738 + 21 neue = 759 passed (test_pages 14 inkl. Parametrisierung, test_capabilities 5 neue, test_isolation 2).

- [ ] **Step 10: Doku.**
  - `sources/hindsight/README.md`, Tool-Tabelle, drei Zeilen:
    `| <name>_pages_tree | get_knowledge_base_tree | pages of the knowledge base, flat with meta.path (folders), question, tags, updated (last refresh), stale; empty = none created |`,
    `| <name>_pages_search | search_knowledge_base | ranked pages with snippet (synthesized), question, updated; limit 1-50, no tags filter (not in the MCP tool) |`,
    `| <name>_pages_read | get_knowledge_page | one page as markdown with frontmatter (synthesized), updated |`.
  - Haupt-Design §8: dieselben drei Zeilen in der Tabelle (deutsch, im Stil der Tabelle); der Satz „Die Knowledge-Base-Tools (…) kommen später: Die Knowledge Base der Bank `knowledge` ist derzeit leer (Stand 2026-10-05).“ wird zu „Knowledge Pages: `2026-10-19-hindsight-pages-design.md`.“
  - Purpose in `config.example.toml` `[sources.hindsight]` und im Config-Beispiel von Haupt-Design §6: am Ende anhängen `Prepared overviews on chosen topics, if any were created: hindsight_pages_tree.`

- [ ] **Step 11: Grün prüfen** (Beispiel-Config bleibt gültig).

Run: `rtk proxy uv run pytest -q tests/test_example_config.py`
Expected: bestanden.

- [ ] **Step 12: Commit.**

```bash
/usr/bin/git add src/knowledge_proxy/sources/hindsight tests/sources/hindsight config.example.toml docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md
/usr/bin/git commit -m "feat(hindsight): knowledge page tools (pages_tree, pages_search, pages_read)"
```

---

### Task 3: Upstream-Tools pinnen (braucht Task 1)

**Files:**
- Modify: `src/knowledge_proxy/sources/hindsight/capabilities.py` (`USED_BY`)
- Modify: `src/knowledge_proxy/sources/hindsight/contract.lock.json` (nur über `kp upstream accept`)
- Modify: `tests/sources/hindsight/test_source.py`
- Modify (Doku): `README.md` (Checkliste, Zeile mit `HINDSIGHT_API_MCP_ENABLED_TOOLS`), `src/knowledge_proxy/sources/hindsight/README.md`, `config.example.toml`

**Interfaces:**
- Consumes: die Tools aus Task 2, die Instanz aus Task 1.
- Produces: `USED_BY` mit fünf Einträgen; ein Lock mit fünf Tools.

- [ ] **Step 1: Failing Tests** in `test_source.py`: `test_source_satisfies_protocols` erwartet zusätzlich

```python
        "get_knowledge_base_tree": ["hindsight_pages_tree"],
        "search_knowledge_base": ["hindsight_pages_search"],
        "get_knowledge_page": ["hindsight_pages_read"],
```

und neu:

```python
async def test_smoke_fails_without_the_knowledge_base_tools(hindsight_server, tmp_path):
    url, _ = await hindsight_server(include_pages=False)
    source = make_source(url, tmp_path)
    result = await source.smoke()
    assert not result.ok
    assert (
        "upstream tools missing: ['get_knowledge_base_tree', 'get_knowledge_page', 'search_knowledge_base']"
        in result.detail
    )
    await source.drift.check()
    recall = next(c for c in source.capabilities() if c.name == "hindsight_recall")
    env = await recall.handler(query="q")
    assert env.items and env.warnings[0].code == "upstream_drift"  # recall keeps working
```

- [ ] **Step 2: Rot prüfen.**

Run: `rtk proxy uv run pytest -q tests/sources/hindsight/test_source.py`
Expected: 2 Fehlschläge (`used_by`, Smoke ist ok statt rot).

- [ ] **Step 3: `USED_BY` erweitern** um `"get_knowledge_base_tree": ("pages_tree",)`, `"search_knowledge_base": ("pages_search",)`, `"get_knowledge_page": ("pages_read",)`.

- [ ] **Step 4: Rot an der richtigen Stelle prüfen.**

Run: `rtk proxy uv run pytest -q tests/sources/hindsight/test_source.py`
Expected: nur `test_the_shipped_lock_pins_the_used_tools` schlägt fehl (das Lock pinnt erst `recall` und `reflect`).

- [ ] **Step 5: Vertrag ansehen.**

Run: `KP_CONFIG=/Users/me/PycharmProjects/knowledge-proxy/knowledge-proxy.local.toml rtk proxy uv run kp upstream diff hindsight`
Expected: Exit 2. Gemeldet werden nur die drei neuen Tools; `recall` und `reflect` sind unverändert. Meldet der Diff auch an `recall`/`reflect` Änderungen, anhalten und den User fragen (das ist ein Hindsight-Upgrade, nicht dieser Plan).

- [ ] **Step 6: Lock schreiben.**

Run: `KP_CONFIG=/Users/me/PycharmProjects/knowledge-proxy/knowledge-proxy.local.toml rtk proxy uv run kp upstream accept hindsight`
Expected: `wrote …/sources/hindsight/contract.lock.json`; `/usr/bin/git diff --stat` zeigt nur diese Datei. Das Lock nie von Hand bearbeiten (Spec §6).

- [ ] **Step 7: Grün prüfen.**

Run: `rtk proxy uv run pytest -q`
Expected: 760 passed.

- [ ] **Step 8: Doku zur Voraussetzung.**
  - `README.md`, Checkliste: `` - [ ] `HINDSIGHT_API_MCP_ENABLED_TOOLS` limited to read tools; the proxy needs `recall`, `reflect`, `get_knowledge_base_tree`, `search_knowledge_base` and `get_knowledge_page` (the exact upstream tool definitions are pinned in `contract.lock.json`). ``
  - `sources/hindsight/README.md`, unter der Tabelle: `Needs Hindsight >= 0.9.2. Without HINDSIGHT_API_MCP_ENABLED_TOOLS Hindsight offers every tool; with an allowlist the three knowledge-base tools must be on it, otherwise every result of the source carries upstream_drift and kp smoke fails (upstream tools missing).`
  - `config.example.toml` `[sources.hindsight]`, Kommentar über `url`: `# Hindsight >= 0.9.2; an allowlist (HINDSIGHT_API_MCP_ENABLED_TOOLS) needs recall, reflect, get_knowledge_base_tree, search_knowledge_base, get_knowledge_page`

- [ ] **Step 9: Commit.**

```bash
/usr/bin/git add src/knowledge_proxy/sources/hindsight tests/sources/hindsight README.md config.example.toml
/usr/bin/git commit -m "feat(hindsight): pin the knowledge-base tools in the contract lock"
```

- [ ] **Step 10 (User): Betrieb.** Image bauen, Container `knowledge` neu starten, `kp smoke` im Container grün; in einem Client `hindsight_pages_tree` aufrufen und die zwei Seiten aus Task 1 sehen.

**Ergebnis 2026-10-19 (Steps 1–9 erledigt, Commit `39ab6b8`; Step 10 ist Sache des Users).** `kp upstream diff hindsight` meldete gegen die laufende Instanz nur die drei neuen Tools (`get_knowledge_base_tree`, `get_knowledge_page`, `search_knowledge_base`); `recall` und `reflect` waren unverändert. Der Lock änderte dabei `server_version` von 0.10.2 auf 1.0.0 (Hindsight war inzwischen aktualisiert worden). `kp upstream accept hindsight` lief, danach 760 Tests grün. Der Fix-Wave des Abschluss-Reviews (dieser Commit) ändert die Beschreibung von `pages_read` (`page_id` ist die `ref` eines Items aus `pages_tree` oder `pages_search`) und hängt an den Fehler von `pages_read` einen Hinweis auf unbekannte IDs.

**Nachtrag 2026-10-28 (Hindsight 1.1.0).** `kp smoke` auf dem Mini meldete Drift bei `recall` und `reflect`; `kp upstream diff hindsight` (lokal mit `knowledge-proxy.local.toml`) zeigte `server_version` 1.0.0 → 1.1.0. `recall`: sechs neue optionale Parameter (`include_chunks`, `include_entities`, `include_source_facts` mit Default `false`, dazu `max_chunk_tokens`, `max_entity_tokens`, `max_source_facts_tokens`), `tags_match` mit Enum (`any`, `all`, `any_strict`, `all_strict`, `exact`), und `prefer_observations` hat jetzt Default `null` statt `false`: ein weggelassener Wert nimmt die Bank-Einstellung `recall_prefer_observations` (laut Quellcode `hindsight_api/mcp_tools.py` und `engine/memory_engine.py` von v1.1.0; `false`, solange nicht gesetzt). `reflect`: nur das `tags_match`-Enum und dessen Beschreibung. Die drei Knowledge-Base-Tools und die Ergebnisformen blieben gleich. Anpassung: der Proxy schickt `prefer_observations` jetzt immer mit (`hindsight_recall` und `memory_search_all` `false`, explore der Config-Wert), damit eine Bank-Einstellung die Facade nicht still ändert; der Fake-Server bildet den neuen Default nach. Danach `kp upstream accept hindsight`, 760 Tests grün.

**Nachtrag 2026-11-03 (Hindsight 1.2.0).** Nach dem Deploy von Plan 12 trug jedes Hindsight-Ergebnis `upstream_drift` für `recall`, `reflect`, `get_knowledge_page` und `search_knowledge_base`; `server_version` 1.1.0 → 1.2.0. `recall` hat den optionalen Parameter `rerank` (`{prune, dedup}`, Default `null`) für den Decision-Model-Reranker; ohne Decision Model (auf dem Mini keins) wirkungslos, sonst per Bank-Config steuerbar (`recall_decision_model_prune`/`_dedup`). Bei `reflect`, `get_knowledge_page` und `search_knowledge_base` wanderten nur die Parameterhilfen aus der Beschreibung in die Parameter-Schemas. Keine Adapter-Änderung; `kp upstream accept hindsight`, Tests grün.
