# Hindsight Knowledge Pages im Proxy — Design

**Datum:** 2026-10-19
**Status:** Mit dem User abgestimmt und freigegeben (Brainstorming 2026-10-19); umgesetzt mit Plan 9 (2026-10-19,
`docs/superpowers/plans/2026-10-19-plan-9-hindsight-pages.md`). Ergänzt
`2026-10-05-knowledge-proxy-design.md` (§5 Trust, §8 Hindsight).

## 1. Worum es geht

Hindsight (ab 0.9.0) pflegt **Knowledge Pages**: lebende Markdown-Dokumente, die die Engine zu vorher
angelegten Themen aus den Memories der Bank synthetisiert und auffrischt (ein Wrapper um Mental Models mit
Baumstruktur und Hybrid-Suche). Seit 0.9.2 gibt es sie als native MCP-Tools. Der User nutzt sie noch nicht aktiv,
will sie aber ausprobieren; andere Nutzer des Proxys sollen sie später auch nutzen können.

**Zweck:** zu einigen Themen fertige Übersichten haben, statt sie bei jeder Frage neu synthetisieren zu lassen.
Inhaltlich bringen Pages nichts, was `reflect` und `recall` nicht auch liefern könnten; sie sind eine vorgefertigte,
thematisch geordnete Sicht darauf. Die Hindsight-Quelle bekommt dafür drei lesende Tools, immer, unter
`<name>:read`. Gibt es keine Seiten, liefern sie leere Listen.

### 1.1 Nutzen und Grenzen

Geprüft am Hindsight-Quellcode (§3); der Default-Trigger einer neuen Seite ist
`{"mode": "delta", "fact_types": ["observation"], "exclude_mental_models": true, "refresh_after_consolidation": true}`.

**Was sie bringen**
- **Tempo:** Lesen ist eine DB-Abfrage ohne LLM, etwa eine Sekunde. `explore` braucht bis zu 150 s, `reflect` mit
  Budget `low` über 60 s. Das zählt vor allem für Claude Desktop (60-s-Limit, sonst Abholschein).
- **Stabilität:** Bei jeder Frage dieselbe Übersicht statt einer neuen Synthese. Der User kann eine Seite in Hindsights
  Control Plane lesen und beurteilen, eine einmalige `reflect`-Antwort nicht.
- **Kosten zur Refresh-Zeit:** Die LLM-Arbeit fällt einmal pro Refresh an, nicht pro Frage.
- **Orientierung:** Der Baum zeigt einem Agenten, zu welchen Themen es fertige Übersichten gibt.
- **Nebeneffekt ohne Proxy-Änderung:** Hindsights `reflect` sucht zuerst in den Mental Models („highest quality“)
  und liest sie. Angelegte Seiten fließen damit schon in `hindsight_reflect` und den Orientierungsschritt von
  `hindsight_explore` ein. Die Proxy-Tools fügen den direkten, schnellen Lesepfad hinzu.

**Grenzen**
- Nur für vorher angelegte Themen; für spontane Fragen bleibt `explore`.
- Gleiche Qualität wie `reflect`: LLM-Synthese, per Default nur aus Observations. Die können veraltet sein (§8 des
  Haupt-Designs: eine Observation aus der Podman-Zeit auf Rang 1). Delta-Edits sammeln über die Zeit Drift an.
- Über `reflect` gibt eine veraltete Seite ihren Fehler weiter, weil `reflect` Mental Models als beste Quelle
  behandelt.
- **Refresh-Last:** Ein Refresh ist laut Hindsight „the heaviest reflect there is“ (Default-Budget `mid`). Die
  Pipeline schreibt laufend; mit `refresh_after_consolidation` frischt jede Seite nach jeder Consolidation auf.
- Konkurrenz zu facts_wiki: Eine Übersicht kann wie aktuelle Wahrheit wirken; für harte Fakten bleibt das Wiki maßgeblich.

**Fazit:** Ein Gewinn für eine Handvoll wiederkehrender, sich langsam ändernder Übersichtsthemen, zu denen sonst
immer wieder `explore` läuft. Auf Proxy-Seite kostet es drei schmale Tools. Der eigentliche Aufwand liegt bei
Hindsight: Themen wählen und den Refresh einstellen.

**Empfehlung für den Versuch (Betrieb, Sache des Users):** mit 3–5 Seiten anfangen. Statt
`refresh_after_consolidation` lieber `refresh_cron` täglich (läuft nur, wenn seit dem letzten Refresh etwas dazukam)
und `full_refresh_cron` wöchentlich gegen Delta-Drift, bankweit über `knowledge_page_default_trigger`. Seiten-Tags
nur setzen, wenn die Memories alle diese Tags tragen (`all_strict` macht die Seite sonst leer). Nach einigen Wochen im
Call-Log nachsehen, ob Agenten die Tools nutzen.

## 2. Ziele, Nicht-Ziele, Anti-Ziele

**Ziele**
- Drei Tools in der Hindsight-Quelle: `<name>_pages_tree`, `<name>_pages_search`, `<name>_pages_read`.
- **Immer da, ohne Schalter**, Scope `<name>:read` wie `explore`, `recall` und `reflect` (Entscheidung User
  2026-10-19). Begründung: Pages entstehen aus derselben Bank, die ein Client mit `<name>:read` schon über `recall` und
  `reflect` liest; es gibt keinen Zugriffsgrund dagegen, und Lesen kostet kein LLM.
- Eine leere Knowledge Base ist ein normaler Zustand, kein Fehler.
- Trust und Kennzeichnung so, dass ein Agent Pages als das liest, was sie sind: LLM-Synthese aus Gesprächs-Memory.

**Nicht-Ziele**
- Die REST-API (`/knowledge-base/...`). Die Facade spricht Hindsight weiterhin nur über MCP (§8).
- Schreibende Tools (`create_knowledge_folder`, `create_knowledge_page`, `update_knowledge_node`,
  `delete_knowledge_node`). Pages anlegen bleibt Sache von Hindsights UI, CLI oder API.
- Pages in `memory_search_all`: Sie enthalten nichts, was nicht auch über `reflect`/`recall` kommt; `search_hits`
  bleibt `recall`.
- Ein `tags`-Filter für die Suche: Das MCP-Tool `search_knowledge_base` hat keinen (nur die REST-Route).
- Pages in `explore` einbauen.
- Ein Config-Schalter oder ein eigener Scope für die Pages.

**Anti-Ziele** (wäre ein Fehlschlag, auch wenn es technisch läuft)
- Agenten verbrennen Aufrufe an einer leeren Knowledge Base, weil die Beschreibung nicht sagt, dass leer „keine
  Übersichten angelegt“ heißt und `explore` dann der Weg ist.
- Pages wirken vertrauenswürdiger als `reflect` (höherer Trust, fehlendes `synthesized`) oder treten für harte
  Fakten in Konkurrenz zu facts_wiki.
- Ein zweiter Transport (REST-Client) nur für die Pages.

## 3. Upstream

Geprüft am Quellcode von Hindsight `main` (Commit `7f18b6f`, 2026-10-19), `hindsight_api/mcp_tools.py`; die laufende
Instanz ist laut `contract.lock.json` 0.10.2 (seit dem Lock vom 2026-10-19 steht sie auf 1.0.0; `recall` und `reflect`
unverändert; seit dem Lock vom 2026-10-28 auf 1.1.0, nur `recall` und `reflect` geändert, die drei Tools hier
unverändert; seit dem Lock vom 2026-11-03 auf 1.2.0, bei Tree, Suche und Seite nur Parameterhilfen im Schema). Am bank-gebundenen Endpoint (`/mcp/knowledge/`) haben die Tools keinen
`bank_id`-Parameter und liefern ein Objekt. Alle drei sind upstream `readOnlyHint`.

| Upstream-Tool | Argumente | Ergebnis |
|---|---|---|
| `get_knowledge_base_tree` | – | `{"roots": [node, …]}`, verschachtelt über `children` |
| `search_knowledge_base` | `query`, `limit=10` (upstream auf 1–50 geklemmt) | `{"results": [hit, …], "total": n}`, nach Rang sortiert |
| `get_knowledge_page` | `page_id` (`kp-…`) | `{id, name, type, description, tags, timestamp, markdown}`; unbekannte Seite: `{"error": …}` |

- **Knoten im Baum:** alle mit `id`, `kind` (`folder`/`page`), `name`, `parent_id`, `managed`. Ordner zusätzlich
  `timestamp` (`updated_at`) und `children`. Seiten zusätzlich `mental_model_id`, `description` (die Frage, die die
  Seite beantwortet), `tags`, `timestamp` (letzter Refresh), optional `trigger` und `is_stale` (`true`: seit dem
  letzten Refresh kam etwas dazu, die Seite *kann* veraltet sein; `false`: nachweislich aktuell).
- **Suchtreffer:** `id`, `name`, `mental_model_id`, `source_query` (die Frage), `snippet` (die ersten 280 Zeichen),
  `score` (Rang-Score 0–1, nur innerhalb derselben Anfrage vergleichbar), `updated_at` (letzter Refresh, ISO).
  Hybrid aus BM25 und Vektor, ohne Reranker, also schnell. Leere Query: leere Liste.
- **Seite:** `markdown` ist das ganze Dokument, YAML-Frontmatter (id, type, title, description, tags, timestamp)
  plus synthetisierter Body; bei leerer Seite ein Hinweistext statt Body. `timestamp` = letzter Refresh, sonst
  Anlagezeit.
- **IDs:** Tree-Knoten und Suchtreffer tragen dieselbe Knoten-ID (`kp-…`, Tabelle `knowledge_pages`), die
  `get_knowledge_page(page_id)` erwartet. `mental_model_id` ist eine andere ID und wird nicht gezeigt.
- Fehler kommen wie bei `recall` als Ergebnis mit `error`; `upstream.call` macht daraus wie bisher einen
  `SourceError` mit generischem Text, der Upstream-Text bleibt im Log.

## 4. Scope und Voraussetzung

- Kein Config-Schlüssel. Die Tools tragen den Scope `<name>:read`.
- **Voraussetzung an Hindsight:** mindestens 0.9.2, und die drei Tools müssen am Endpoint angeboten werden. Ohne
  `HINDSIGHT_API_MCP_ENABLED_TOOLS` bietet Hindsight alle Tools an. Mit einer Allowlist (wie beim User) müssen
  `get_knowledge_base_tree`, `search_knowledge_base` und `get_knowledge_page` darin stehen; fehlen sie, gilt das wie
  ein fehlendes `recall`: `upstream_drift` an jedem Ergebnis der Quelle, `kp smoke` rot mit „upstream tools missing“.
  Das ist gewollt: eine Voraussetzung, die sofort auffällt und mit einer Zeile behoben ist.
- Die `purpose` bleibt handgepflegt in der Config. `config.example.toml` bekommt in der Hindsight-Purpose einen Satz,
  wann ein Agent zu den Pages greift, und einen Kommentar zur Allowlist.

## 5. Die Tools

Alle drei: Trust der Quelle (`conversational`, keine eigene Stufe), Limit `timeout` pro Aufruf,
`Capability.timeout = timeout + 5`, Fehler als `SourceError` wie bei den übrigen Hindsight-Tools.

**`<name>_pages_tree()`** – Übersicht, was die Knowledge Base dokumentiert.
- Ein Item pro **Seite**, in Baumreihenfolge (Tiefensuche). Ordner werden keine Items, sie stehen als Pfad in
  `meta.path` (Ordnernamen, z. B. `Homelab / Netzwerk`; fehlt bei Seiten auf oberster Ebene). Leere Ordner fallen weg.
- `ref` = Seiten-ID, `title` = Name, `content` = `description` (die Frage der Seite).
- `meta`: `path`, `tags` (kommagetrennt wie bei `recall`), `updated` (Datum des letzten Refresh, `YYYY-MM-DD`),
  `stale` nur wenn `is_stale` wahr ist. Leere Felder fallen weg (wie überall).
- Nicht `synthesized`: Name und Frage legt ein Mensch an, nicht das LLM.

**`<name>_pages_search(query, limit=10)`** – gezielt Seiten finden.
- `limit` 1–50, von der Facade per Pydantic-Field geprüft (nicht still geklemmt).
- Ein Item pro Treffer in Upstream-Reihenfolge: `ref` = ID, `title` = Name, `content` = `snippet`,
  `synthesized: true`; `meta`: `question` (= `source_query`), `updated` (Datum aus `updated_at`). Kein Score
  (Rang-Score ohne Aussage über die Relevanz; `recall` zeigt auch keinen).

**`<name>_pages_read(page_id)`** – eine Seite ganz lesen.
- Ein Item: `ref` = ID, `title` = Name, `content` = `markdown`, `synthesized: true`; `meta.updated` = Datum aus
  `timestamp`.

**Tool-Beschreibungen** (Text in `capabilities.py`) sagen: Pages sind vorbereitete Übersichten, die Hindsight zu
angelegten Themen aus der Bank synthetisiert und auffrischt; `updated` ist der letzte Refresh, `stale` heißt „seitdem
kam etwas dazu“; für die neuesten Einzelfakten `<name>_recall`. Tree sagt außerdem: Eine leere Liste heißt, es sind
keine Übersichten angelegt, dann `<name>_explore`. Tree nennt Search und Read als nächste Schritte, Search und Read
nennen Tree bzw. Search als Quelle der IDs.

## 6. Drift und Lock

- `USED_BY` bekommt `get_knowledge_base_tree` → `pages_tree`, `search_knowledge_base` → `pages_search`,
  `get_knowledge_page` → `pages_read`. Drift-Check, Smoke und `kp upstream accept` arbeiten damit wie bisher; am Core
  (`drift.py`, CLI) ändert sich nichts.
- Die committete `contract.lock.json` pinnt alle fünf Tools. Der bestehende Test
  `test_the_shipped_lock_pins_the_used_tools` (Lock = `USED_BY`) sichert das ab.
- Lock-Einträge nie von Hand schreiben: `compare` vergleicht das kanonische JSON der Live-Definition, nur
  `kp upstream accept hindsight` gegen die Instanz erzeugt passende Einträge.

## 6a. Reihenfolge

Der Plan beginnt mit einem Schritt des Users in Hindsight: die drei Tools in `HINDSIGHT_API_MCP_ENABLED_TOOLS`
aufnehmen, zwei Seiten anlegen (eine davon in einem Ordner) und einen Refresh abwarten. Danach prüft eine Live-Probe
gegen 0.10.2 (seit dem Lock vom 2026-10-19 läuft die Instanz auf 1.0.0, `recall`/`reflect` unverändert; seit dem Lock
vom 2026-10-28 auf 1.1.0, die drei Tools unverändert; seit dem Lock vom 2026-11-03 auf 1.2.0) die Formen aus §3 (Tree-Knoten, Treffer, Seite, Format von `timestamp`/`updated_at`, ob `is_stale` und
`trigger` vorkommen); Abweichungen gehen vor. Code und Tests entstehen gegen den Fake-Server der bestehenden Tests mit
den so bestätigten Formen; `kp upstream accept hindsight` kommt am Ende.

Ist der User-Schritt noch nicht erledigt, baut der Builder gegen §3 und lässt Probe und `accept` als offenen letzten
Schritt stehen. Bis dahin ist der Lock-Test rot (das Lock pinnt erst zwei der fünf Tools); der Zweig wird nicht
gemergt, bevor `accept` gelaufen ist.

## 7. Dem Builder überlassen

- Wie ein `{"error": …}` von `get_knowledge_page` (unbekannte ID) beim Agenten ankommt. Grenze: kein Upstream-Text
  nach außen (§8); ein generischer Hinweis „Seite nicht gefunden, IDs aus `<name>_pages_tree`/`_search`“ wäre gut,
  wenn er sich ohne Umbau von `upstream.call` sauber unterscheiden lässt.
- Ob `pages_read` das Frontmatter im `content` lässt (Default: so wie geliefert).
- Wie die Live-Probe aus §6a technisch läuft (ein kleines Skript mit `HindsightUpstream`, `kp upstream diff`).

## 8. Doku

- `sources/hindsight/README.md`: drei Zeilen in der Tool-Tabelle, Voraussetzung (§4).
- Haupt-Design §8: Tabelle ergänzen, der Satz „kommen später … derzeit leer“ fällt weg, Verweis hierher.
- `config.example.toml`: Purpose-Satz und Allowlist-Kommentar in `[sources.hindsight]`.
- README des Projekts, wo es die Hindsight-Tools aufzählt.
