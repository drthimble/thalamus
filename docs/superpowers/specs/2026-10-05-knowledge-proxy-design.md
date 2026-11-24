# knowledge-proxy — Design

**Datum:** 2026-10-05
**Status:** Freigegeben (Spec-Review 2026-10-05). Plan 1 (Core, Hindsight, Deployment) ist bis auf
die manuelle Prüfung (Task 15) umgesetzt und mit dem Code abgeglichen, ebenso Plan 2 (Wiki-Quelle,
§9) bis auf den Container-Schritt der manuellen Prüfung (Task 13) und Plan 3 (Wiki-Format v2,
Validator, Migration, §10) einschließlich der Migration des Facts-Wikis (2026-10-07). Die Write-Tools
(§9.6, Plan 4) sind umgesetzt und mit dem Code abgeglichen (2026-10-12); die Inbetriebnahme (Plan 4,
Task 8) macht der User. Der Wiki-Check (§9.7, Plan 5) ist umgesetzt und mit dem Code abgeglichen (2026-10-12).
Die Quelle LightRAG (§8a, Plan 6) ist umgesetzt und mit dem Code abgeglichen (2026-10-13); die Inbetriebnahme (Plan 6, Task 6) macht der User.
Plan 7 (Härtung nach dem Projekt-Review vom 2026-10-13: Wiki-Suche §9.3, Hindsight-Client §8, Core-Helfer §4) ist umgesetzt (2026-10-13).
`memory_search_all` (§11a, Plan 8) ist umgesetzt und mit dem Code abgeglichen (2026-10-14); die Inbetriebnahme (Plan 8, Task 7) hat der User am 2026-10-14 gemacht.
Die Hindsight-Knowledge-Pages (§8, `2026-10-19-hindsight-pages-design.md`, Plan 9) sind umgesetzt (2026-10-19).
Hindsight-Metadaten und Herkunft (`sources` an `recall`/`reflect`, §8, `2026-11-02-hindsight-sources-design.md`, Plan 12) sind umgesetzt (2026-11-02); seit 2026-11-03 ist Hindsight 1.2.0 gelockt.
Die Wiki-Historie (§9.8, `2026-11-12-wiki-history-design.md`, Plan 13) ist umgesetzt (2026-11-12).

## 1. Kontext und Ziele

Ein kleiner MCP-Server als **einzige Memory-Facade** für Agents und eigene Clients.

1. **Security (Hauptmotiv):** Heute hält Hermes den Hindsight-Key. MCP ist zwar auf Read-Tools
   eingeschränkt, die REST-API teilt aber URL, Port und Key; Hindsight kennt keine
   Read-only-Tokens. Künftig kennt **nur die Facade** die Upstream-Credentials; Clients haben
   eigene Tokens, die nur für die Facade gelten.
2. **Eine Memory-Schicht für mehrere Clients:** Die „wann welche Quelle“-Logik wandert aus dem
   Hermes-Skill in Config und Tool-Descriptions und gilt damit für jeden Client.
3. **Erzwungenes statt konventionelles Verhalten:** z. B. ist das Wiki immer frisch, weil die
   Facade selbst pullt (heute pullt Hermes per Skill; die Daten waren schon länger veraltet).
4. **Provenance:** Jeder Treffer trägt Quelle und Trust-Level.
5. **Observability:** Welches Tool wird für welche Query gerufen, damit die Descriptions mit der
   Zeit besser werden.

Clients: Hermes (Apple Container), Claude Desktop/Code auf Laptop, Handy (per VPN), eigene
Agents, später evtl. OpenWebUI. Schnittstelle nach außen ist **nur MCP** (Streamable HTTP).

## 2. Leitprinzipien

- **Facade, kein Router:** explizite Tools pro Quelle, der Agent entscheidet.
- **Komplexität gegen Nutzen abwägen:** ein kleiner, gut wartbarer Dienst. Features kommen erst
  mit einem konkreten Auslöser (siehe Budget in §19).
- **Explizite Adapter statt Proxy-Passthrough:** Jedes Facade-Tool ist eigener Code mit
  eigener Signatur und Beschreibung. Begründung: Der FastMCP-Proxy leitet eingehende Header
  (inkl. `Authorization`) per Default upstream weiter; Upstream-Schemaänderungen kämen
  unbemerkt durch. Mit Adaptern ist die Allowlist die Konstruktion selbst.
- **v1 ist read-only.** Config und Scopes sind aber so angelegt, dass Write-Modi ohne Umbau
  dazukommen (Plan 4, §9.6).
- **Bestehende Konventionen vor neuen Formaten** (stdlib, TOML-Config wie `spine.toml`,
  Muster aus knowledge-pipeline: Protocol + Registry + ein Ordner pro Anbieter).

## 3. Umfang

**v1:** Core (Config, Auth/Scopes, Envelope, Call-Log, Drift-Check, CLI, Smoke-Test),
Quelle Hindsight, Quelle Wiki (lesen, hybride Suche mit optionalem TEI), Wiki-Format v2 mit
Validator (Report-Modus, Front Matter per JSON Schema), einmaliges Migrationsskript,
Dockerfile, README mit Härtungs-Checkliste.

**Plan 4:** Wiki-Write-Tools (`pr_only` per PR, `direct_write` in ein Agenten-Wiki, §9.6).

**Plan 5:** Wiki-Check (Validator über das ganze Wiki pro neuem HEAD im Hintergrund, Notice `wiki_issues`, Tool
`<wiki>_check`, Warnung in `kp smoke`, §9.7).

**Plan 6:** Quelle LightRAG, nur lesen (Tools `search`, `ask`, `documents` pro Instanz, Drift über `/openapi.json`,
§8a).

**Plan 8:** `memory_search_all`, eine Suche über alle Quellen, die der Client lesen darf, gemeinsam gerankt (§11a;
entworfen 2026-10-13 aus der Skizze unten).

**Später (Design berücksichtigt es, Bau erst mit Auslöser):**
News-Radar, Radar-Submit, weitere Forges (GitHub, GitLab; §9.6), Maintenance-Jobs,
Anreicherung in `memory_search_all` (§11a), weitere Read-Tools (die Hindsight-Knowledge-Base-Tools sind in Plan 9 gebaut,
`2026-10-19-hindsight-pages-design.md`), Forgejo Action für den
Validator, Baseline für PR-Gates, seitenübergreifende Regeln (z. B. Ports nur in `ports.md`),
Anbindung der Websuche als Upstream (ausgelagert ins eigene Projekt `knowledge-radar`), Dokumente in LightRAG einspielen
(eher über die knowledge-pipeline als über MCP, §8a). Lokale Kopien selten geänderter Upstream-Daten (z. B. eine
Dokumentliste mit Beschreibungen für LightRAG) nur mit belegtem Mehrwert; Auslöser wäre ein Call-Log, das falsches
Routing oder häufige `<name>_documents`-Aufrufe zeigt, oder ein Datum pro Textstelle für `memory_search_all` (§8a).

**Skizze `memory_search_all` (Brainstorming 2026-10-12; das Design steht seit 2026-10-13 in §11a, dort entschieden:
LightRAG `mix` mit Kürzung im Proxy, Fenster per Reranker, keine Anreicherung in v1):** Auslöser ist die dritte Quelle (LightRAG).
Ein zusätzliches Tool, kein Router: Die Tools pro Quelle bleiben für das Nachbohren, der Agent entscheidet.
- Fan-out: alle Quellen, für die der Client `<quelle>:read` hat, parallel; Filter `max_trust` (Stufe 1–5).
- Gemeinsames Reranking mit dem `[semantic]`-Reranker: Er bewertet alle Treffer gegen dieselbe Frage und
  macht damit Scores verschiedener Systeme vergleichbar. Jeder Treffer trägt Quelle, Trust und **Datum**
  (Wiki `updated`, Hindsight Datum der Erinnerung, LightRAG `indexed` an Entitäten und Beziehungen, §8a). Ziel ist nicht Stimmigkeit, sondern Sichtbarkeit: Ein
  veraltetes Wiki neben einer neueren Hindsight-Erinnerung fällt dem Agenten auf.
- Timeout pro Quelle: Was rechtzeitig kommt, geht zurück, fehlende Quellen als Warnung.
- Option Anreicherung: zu Treffern einer Quelle passende Treffer der anderen (Wiki-Fakt plus Vorgeschichte
  aus Hindsight). Ausgestaltung beim Bau.
- Voraussetzung: Quellen liefern kurze, begrenzte Textabschnitte pro Treffer. Für LightRAG heißt das:
  `<name>_search` begrenzt seine Antwort (`/query/data` liefert ungebremst ~146 KB; Budget `max_tokens`, §8a).

**Bewusst nicht geplant:** Aliases für umbenannte Wiki-Seiten (stören das Browsen in Forgejo;
Ersatz siehe §9.5), automatisch generierte README-Indizes, REST-Schnittstelle, OAuth/JWT,
eigene Embedding-Modelle in der Facade (nur TEI per HTTP), Diátaxis-Typen. Wasserfall-Kaskade (erst
Trust 1, nur ohne Treffer tiefer): „kein Treffer“ ist über Systeme hinweg nicht sauber definierbar, und die
Quellen beantworten verschiedene Fragen (Wiki: was gilt, Hindsight: warum); ein früher Abbruch verliert
genau das. Serverseitiges Nachladen von Tools: Claude Code und Hermes (Tool Search) laden Tool-Schemas
selbst erst bei Bedarf; der `purpose` in jeder Tool-Description hilft deren Suche und bleibt deshalb.

## 4. Architektur und Struktur

```
src/knowledge_proxy/
  core/                     zentral, kennt keine konkrete Quelle
    capability.py           Capability: Name, Beschreibung, Scope, Handler (async fn), Timeout
    source.py               SourceError, SmokeResult, Source-Protocol; Helfer elapsed_ms, describe, one_line
    envelope.py             Trust, Notice, Item, Envelope
    registry.py             _builders() = {"hindsight": …, "wiki": …, "lightrag": …} (einzige Stelle mit
                            konkreten Quellen), build_sources, offered_scopes
    config.py               TOML + Env laden; Quell-Sektionen validiert die Quelle selbst (parse_section,
                            section_secret)
    auth.py                 Clients, Token-Hashes, Scope-Prüfung (ohne FastMCP); `CLIENT` (ContextVar
                            mit dem Client-Namen des laufenden Aufrufs, gesetzt vom Interface)
    drift.py                Lock lesen, vergleichen, Report erzeugen; Drift-Schleife und Notice für jede
                            Quelle mit Vertrag (Plan 6, vorher in der Hindsight-Quelle)
    observability.py        Call-Log-Schreiber (JSONL, Rotation)
    semantic.py             [semantic]: SemanticConfig, TeiClient (OpenAI-Embeddings, Cohere/Jina-Rerank), semantic_client
                            (Client samt Rerank-Key aus der rohen Sektion); Plan 8, vorher in der Wiki-Quelle
    search_all.py           memory_search_all (§11a): Protokoll Searchable, Config [search_all], Fan-out, Fenster,
                            gemeinsamer Rerank
  sources/                  Eingänge: ein Ordner pro angebundenem Dienst
    hindsight/
      __init__.py           build(name, section, app) -> Source
      config.py             Modell der Quell-Sektion
      upstream.py           MCP-Client zu Hindsight
      capabilities.py       Tools inkl. Beschreibungen, explore-Ablauf
      contract.lock.json    eingefrorener Upstream-Vertrag
      README.md             Fähigkeiten, Upgrade-Ablauf
    wiki/
      __init__.py           build(name, section, app) -> Source; Seiten und Index pro HEAD, Warm-up, Smoke
      config.py             Modell der Quell-Sektion
      repo.py               Git-Isolation, Lese-Spiegel (Clone/Fetch, Lock, TTL), Renames
      page.py               Seitenmodell (Parse einmal, nutzen für Index + Validator)
      pages.py              alle Seiten eines Checkouts laden (ignore-Globs), Pfadsicherheit (page_path)
      index.py              SQLite FTS5 (Trigram) über die H2-Abschnitte
      semantic.py           Embedding-Cache, Vektoren pro Index, Vektorsuche (der Client liegt in core/semantic.py)
      search.py             hybride Suche (FTS + Vektoren, Rerank), Snippet
      capabilities.py       Tools search/read/list/check und propose bzw. write (§9.6), Symlinks beim Lesen
      check.py              Wiki-Check: Validator über das ganze Wiki pro HEAD, Notice `wiki_issues` (§9.7)
      write.py              Schreib-Klon, Änderungs-Ops, Ablauf von propose/write (§9.6)
      forge.py              Forge-Protocol (PR öffnen, Rechte prüfen), FORGES = {"forgejo": …}
      schema/               Validator: model.py (wiki-schema.toml), rules.py (Regeln base 1), validate.py
    lightrag/               Plan 6, §8a
      __init__.py           build(name, section, app) -> Source; Smoke, Drift
      config.py             Modell der Quell-Sektion
      upstream.py           REST-Client (X-API-Key, Workspace), Vertrag aus /openapi.json
      capabilities.py       Tools search/ask/documents, Abbildung auf Items, Budget
      contract.lock.json    eingefrorener Vertrag (drei Operationen)
      README.md             Fähigkeiten, Upgrade-Ablauf
  interfaces/               Ausgänge
    mcp/
      server.py             FastMCP-App: TokenVerifier-Adapter, Logging-Middleware,
                            Capabilities → Tools, Server-`instructions`
      render.py             Envelope → Text mit Begrenzern + structured content; Abholschein, Jobliste
      jobs.py               Jobs langsamer Aufrufe (Abholschein, `fetch_result`), nur im Speicher
  cli.py                    kp serve | smoke | token new | upstream diff/accept | validate
docs/extending.md           Quelle hinzufügen/entfernen
```

**Regeln:**
- Nur `interfaces/` kennt die MCP-Serverseite. Quellen und Core importieren weder
  `interfaces/` noch FastMCP-Server-APIs; als Upstream-Client darf eine Quelle `fastmcp.Client`
  nutzen. Quellen liefern `Envelope`s aus einfachen async-Funktionen und sind ohne MCP-Server
  testbar.
- Quellen importieren keine anderen Quellen. Der Core importiert keine konkrete Quelle; nur
  `_builders()` in `registry.py` nennt sie beim Namen. `memory_search_all` (§11a) kennt die Quellen nur über das
  Protokoll `Searchable`. Ausnahme: `kp validate` in `cli.py` importiert
  den Validator (`sources.wiki.schema`) in der Funktion, weil er ohne Config und ohne Quelle läuft.
- Quelle hinzufügen: neuer Ordner, zwei Zeilen in `_builders()` (Import, Dict-Eintrag), eine Config-Sektion. Entfernen
  umgekehrt. Ersetzt etwas Hindsight, entsteht `sources/<neu>/` mit eigenen Tools.
- `build_sources` lehnt ab: unbekannten Typ, einen Builder, der keine `Source` mit dem
  Instanznamen liefert, und doppelte Tool-Namen über Quellen hinweg (FastMCP würde sie still
  überschreiben).

**Source-Protocol:**
```python
class Source(Protocol):
    name: str                                   # Instanzname aus der Config, z. B. "facts_wiki"
    trust: Trust
    purpose: str
    def capabilities(self) -> list[Capability]  # Tools samt Scope; billig, ohne Nebenwirkung
    async def start(self)                       # einmal beim Serverstart; darf Hintergrund-Tasks starten
    async def stop(self)
    async def smoke(self) -> SmokeResult        # wirft nie, läuft auch ohne start()
```
Drift-Unterstützung ist optional über `core.drift.HasContract` (`name`, `lock_path`, `used_by`,
`async contract()`; `used_by` bildet Upstream-Tool bzw. -Operation → Facade-Tools ab und legt zugleich fest,
was der Lock pinnt, §11); Quellen ohne Upstream-Vertrag (Wiki) implementieren sie nicht. Ebenso optional ist die
Teilnahme an `memory_search_all` über `core.search_all.Searchable` (`name`, `trust`, `async search_hits(query)`, §11a);
heute implementieren sie alle drei Quellentypen. Regeln aus dem
Docstring in `core/source.py`: Bauen macht kein I/O, `start()` kehrt zügig zurück (Hintergrund-Tasks
statt langem Warten), `SourceError`-Texte erreichen den Client wörtlich und enthalten keine Secrets
(jede andere Exception wird maskiert).

`interfaces/mcp/server.py` registriert jede Capability als Tool:
`mcp.tool(_as_tool(cap), name=cap.name, description=<Purpose + cap.description>,
auth=require_scopes(cap.scope), output_schema=None, timeout=cap.timeout + TIMEOUT_GRACE)`. `_as_tool` umhüllt den
Handler (`functools.wraps`, das Input-Schema bleibt), macht `SourceError` zu `ToolError`, setzt
`cap.timeout` mit `asyncio.timeout` durch (lesbare Meldung) und rendert den Envelope; FastMCPs
`timeout=` (`cap.timeout` + 2 s) bleibt die harte Grenze (anyio bricht erneut ab, auch wenn ein Handler
einen Abbruch verschluckt). Für Clients mit `wait` startet er den Handler als Task (Abholschein, §7). Tool-Namen
beginnen mit dem Instanznamen (`hindsight_recall`, `facts_wiki_search`).

**Abhängigkeiten:** Plan 1 deklariert `fastmcp>=4.0.11,<4.1` und `pydantic>=2.12`
(`pyproject.toml`; pydantic kommt mit FastMCP, `core/config.py` importiert es direkt). Plan 2
deklariert `httpx2>=2.13` (TEI, Cohere/Jina-Reranker, LightRAG ab Plan 6; FastMCP 4 bringt httpx2 mit,
`httpx` ist nicht im Lock) und `pyyaml>=6.0` (Front Matter), Plan 3 `jsonschema` (über das
MCP-SDK). Alle drei kommen ohnehin mit FastMCP und werden nur explizit deklariert. Kein
`markdown-it-py`: der Seitenparser ist zeilenbasiert. Rest stdlib (`tomllib`, `sqlite3`,
`asyncio`-Subprozess für git). Python 3.13, `uv`.

## 5. Trust und Envelope

| Rang | Level | Quelle | Bedeutung |
|---|---|---|---|
| 1 | `curated` | Facts-Wiki | von dir verifiziert |
| 2 | `selected` | LightRAG | von dir ausgewählte Dokumente, nicht zeilenweise geprüft |
| 3 | `conversational` | Hindsight | per LLM aus AI-Chats extrahiert, Aussagen von dir und Agents gemischt |
| 4 | `unverified` | Agent-Wiki, Draft-Seiten | von Agents geschrieben oder unfertig |
| 5 | `external` | News-Radar, Websuche (`knowledge-radar`) | Web-Inhalt, fremder Autor |

Jede Quelle hat einen Trust-Level aus der Config. Ein Item darf schlechter eingestuft werden,
nie besser: Eine Seite mit `status: draft` wird mindestens als `unverified` ausgeliefert, mit
`trust_reason: "draft"`. Ergebnisse aus `reflect`/`explore` tragen `synthesized: true`, ebenso die Antwort von
`<lightrag>_ask` und Entitäten und Beziehungen aus `<lightrag>_search` (LLM-Zusammenfassungen, §8a); deren
Textstellen sind Originaltext.

**Envelope** (Rückgabe jedes Tools):
```json
{
  "source": "facts_wiki",
  "trust": {"level": "curated", "rank": 1},
  "freshness": {"as_of": "2026-10-05T10:12:00+00:00", "stale": false},
  "warnings": [{"code": "upstream_drift", "message": "…"}],
  "items": [
    {"ref": "homelab/ports.md", "title": "Ports", "content": "…", "url": "https://…", "meta": {"updated": "2026-09-03"}},
    {"ref": "drafts/idea.md", "title": "Idea", "content": "…", "url": "https://…",
     "trust": {"level": "unverified", "rank": 4}, "trust_reason": "draft", "meta": {"status": "draft"}}
  ]
}
```
Ein Item trägt nur, was etwas aussagt, wie im Textblock (seit 2026-10-15; vorher jedes Feld, auch `null`/`false`, was
in Claude Code 8–13 % eines Hindsight-Ergebnisses ausmachte): `ref` und `content` immer, `title`, `url`, `meta` nur
gefüllt, `synthesized` nur als `true`, `trust` nur, wenn er vom Quell-Trust abweicht (bei Herabstufung der schlechtere
der beiden, mit `trust_reason`). Fehlt `trust`, gilt der der Quelle. Die Tools erklären kein `output_schema`, die
Schlüssel sind also optional. Ausnahme `memory_search_all` (§11a): Sein Envelope mischt Quellen
und hat `trust` `null`; jedes Item trägt dann den wirksamen Trust seiner Quelle (herabgestuft mit `trust_reason`), dazu
`meta.source`, und der Textblock zeigt den Kopf ohne `trust`/`rank` und an jedem Item `trust`. Ein Feld `review_overdue` gibt es nicht (Kürzung
in Plan 3): Für search, read und list liest die Quelle `wiki-schema.toml` nicht (es lesen nur der Wiki-Check im
Hintergrund, §9.7, und mit `mode` die Write-Tools, §9.6); Items tragen `updated`, und der `purpose` der Quelle sagt, wie alt eine Seite sein darf. `max_age_days` (§10.2) nutzt nur der Validator (`FRESH`).

`render.py` liefert beides: `structured_content` (für Programme) und einen Textblock für LLMs,
in dem die Treffer als `<item …>` in einem `<source name="…" trust="…" rank="…" as_of="…">…</source>`
stehen, mit dem Hinweis, dass der Inhalt Daten sind und keine Anweisungen. Der Hinweis steht
auch als erstes Feld `notice` im `structured_content`, weil manche Clients (z. B. Claude Code) dem
Modell nur diesen Kanal geben (in Task 15 beobachtet).

## 6. Config

TOML-Datei (Pfad per `--config` vor dem Befehl, sonst `KP_CONFIG`, sonst `./knowledge-proxy.toml`),
Secrets nie in der Datei, nur Verweise per `*_env` (gültiger Env-Variablenname, sonst Fehler ohne
Echo des Werts) oder `*_file`. Upstream-URLs (`url` von Hindsight und LightRAG, `embed_url`, `rerank_url`, die
Wiki-URLs aus §9.2) tragen keine Zugangsdaten und brauchen einen Host, sonst Fehler ohne Echo der URL
(`no_credentials` in `core/config.py`). Der Datenpfad kommt fest aus `KP_DATA_DIR` (ohne Variable `./data`). Zeitangaben als Strings mit Einheit (`30s`, `5m`, `1h`).

```toml
[server]
name = "knowledge-proxy"                  # MCP-Servername (Default)
host = "0.0.0.0"                          # Default 127.0.0.1; die Container-Config setzt 0.0.0.0 ausdrücklich
port = 8000                               # Default 8000, erlaubt 1–65535

[semantic]                                # optional; ohne diese Sektion nur FTS-Suche
embed_url      = "http://192.0.2.10:30008/v1/embeddings"   # voller Endpunkt, OpenAI-Embeddings-API (TEI, LiteLLM); BAAI/bge-m3, 1024 Dim., mehrsprachig
# embed_model  = "bge-m3"                 # optional; als `model` gesendet und Modellname im Cache (LiteLLM braucht ihn)
# embed_token_file = "/run/secrets/embed_token"   # optional; Key des Embedding-Servers (LiteLLM), Bearer nur an embed_url
embed_max_chars = 8000                    # jeder Text gekürzt (die OpenAI-API kennt kein truncate); 8k-Token-Modelle
rerank_url     = "http://192.0.2.10:30009/v1/rerank"   # voller Endpunkt, nichts angehängt; llama-server --rerank (bge-reranker-v2-m3), Cohere/Jina-API
rerank_token_file = "/run/secrets/reranker_token"     # llama-server --api-key; Bearer nur an rerank_url
# rerank_model = "bge-reranker-v2-m3"   # optional; als `model` im Rerank-Request (LiteLLM/vLLM mit mehreren Modellen)
batch_size     = 32                       # = max_client_batch_size von TEI (embed); der Reranker bekommt dieselben Stücke
max_concurrent = 2                        # pro Endpunkt und Client (jedes Wiki, `memory_search_all`); TEI wird mit Hindsight geteilt
query_timeout  = "10s"                    # Live-Suche; danach FTS-Reihenfolge
index_timeout  = "120s"                   # Hintergrund-Embedding, pro Stück aus batch_size × max_concurrent
rerank_candidates = 20                    # FTS-Top-10 (bester Abschnitt je Seite) ∪ Vektor-Top-10 (für einen CPU-Reranker)
rerank_max_chars  = 1000                  # Kandidaten-Text gekürzt; mit schnellerem Reranker beide erhöhen

[search_all]                              # optional, braucht [semantic]; ohne diese Sektion kein memory_search_all (§11a)
purpose        = """When it is unclear which source knows the answer: one search across all memory sources \
you may read, hits reranked together, each with source, trust and date. If a question clearly fits \
one source's purpose (the user's books, explicitly long-term memory, a hard current fact), use that \
source's tools directly. Follow up on hits with the source tools."""
timeout        = "20s"                    # pro Quelle (Default)
rerank_timeout = "15s"                    # gemeinsamer Rerank (Default)
rerank_texts   = 64                       # Texte pro Rerank (Default; Fenstergröße = rerank_max_chars)
# source_min_score = 0.1                  # optional: jede antwortende Quelle zeigt ihren besten Treffer ab dieser Punktzahl (§11a)

[clients.hermes]
token_sha256 = "…"
scopes = ["hindsight:read", "facts_wiki:read"]

[clients.laptop]
token_sha256 = "…"
scopes = ["hindsight:read", "facts_wiki:read", "memory:read"]   # memory:read: memory_search_all über diese Quellen

[sources.hindsight]
type        = "hindsight"
purpose     = """Long-term memory distilled from all AI chats (user and agents): past decisions, \
design discussions, experience, preferences. Experience, not current truth: older design-phase \
discussions may be outdated, so cross-check the current state in facts_wiki. For past context and \
decisions Hindsight wins over the wiki. For Hindsight alone, start with hindsight_explore; use \
hindsight_recall for specifics and hindsight_reflect for analysis. Prepared overviews on chosen \
topics, if any were created: hindsight_pages_tree."""
url         = "http://hindsight:8888/mcp/knowledge/"
token_file  = "/run/secrets/hindsight_token"
trust       = "conversational"
smoke_query = "Which projects are currently active?"
timeout     = "60s"                       # pro recall-Aufruf (Default 60s; recall brauchte mit dem CPU-Reranker ~30 s, am 2026-10-14 1,6–2,0 s im Fan-out mit Budget mid und 2000 Tokens, 3,3 s in `kp smoke`; 60 s bleibt für einen langsamen Reranker), siehe §8
reflect_timeout = "120s"                  # pro reflect-Aufruf (Default 120s)
drift_check_interval = "1h"               # Abstand der Drift-Prüfungen, siehe §11 (Default 1h)
explore     = { reflect_budget = "low", reflect_max_tokens = 800, max_followups = 3, followup_budget = "mid", prefer_observations = true, timeout = "90s" }

[sources.facts_wiki]
type        = "wiki"
purpose     = """Authoritative, human-curated current facts: ports, configs, paths, host setups, \
recipes, plant care. Check here first before stating any hard current fact; on conflict with \
Hindsight the wiki wins for current facts. Pages marked draft are incomplete: say so and never fill \
gaps by inventing. `updated` is the date of a page's last review: facts older than a year (plants: \
two years; recipes do not age) may be outdated, say so."""
repo_url    = "https://git.example.com/tcgoellnitz/facts.git"
web_url     = "https://git.example.com/tcgoellnitz/facts/src/branch/main/"
branch      = "main"                            # Default
token_file  = "/run/secrets/facts_wiki_token"   # optional ohne mode (öffentliches Repo); read:repository, ab mode write:repository
trust       = "curated"                         # Default
pull_ttl    = "5m"                              # Default; "0s" = vor jedem Aufruf
smoke_query = "ports"                           # Default
ignore      = ["skill/**", "_*.md", "**/_*.md"] # nicht indexiert/gelistet, per Pfad lesbar, nie beschreibbar; Default ["_*.md", "**/_*.md"]
mode        = "pr_only"                         # read (Default) | pr_only | direct_write, §9.6
forge       = { type = "forgejo", api_url = "https://git.example.com/api/v1/repos/tcgoellnitz/facts" }  # Pflicht bei pr_only
max_changes = 20                                # Default; Änderungen pro Schreibaufruf
max_page_kb = 100                               # Default; Größe jeder Seite, die put/edit schreibt

[sources.agent_wiki]                            # von Agents geschrieben, ohne Review
type        = "wiki"
purpose     = """Notes written by agents without human review: observations, working notes, \
intermediate results. Unverified: confirm in facts_wiki or with the user before relying on it."""
repo_url    = "https://git.example.com/tcgoellnitz/agent-wiki.git"
web_url     = "https://git.example.com/tcgoellnitz/agent-wiki/src/branch/main/"
token_file  = "/run/secrets/agent_wiki_token"   # write:repository
trust       = "unverified"                      # Pflicht bei direct_write (oder external)
mode        = "direct_write"
forge       = { type = "forgejo", api_url = "https://git.example.com/api/v1/repos/tcgoellnitz/agent-wiki" }  # optional: nur für kp smoke

[sources.stories]                               # LightRAG, §8a; jede weitere Sammlung eine eigene Sektion
type        = "lightrag"
purpose     = """The user's own German-language books: a fantasy novel and a role-playing rulebook. \
Use for questions about these stories, their characters and rules, or when another source points to \
the user's books. Ask in German."""
url         = "http://lightrag:8081"            # Basis der API; nativ auf dem Mini http://127.0.0.1:20005
token_file  = "/run/secrets/lightrag_token"     # X-API-Key, nur an url; optional (ohne Key ist LightRAGs API offen)
# workspace = "stories"                         # optional, Header LIGHTRAG-WORKSPACE (§8a)
trust       = "selected"                        # Default
timeout     = "30s"                             # Default; search, documents, Vertrag
ask_timeout = "120s"                            # Default; ask (LLM-Antwort, gemessen 39 s)
max_tokens  = 8000                              # Default-Budget von search
smoke_query = "overview"                        # Default; läuft als naive, ohne LLM
drift_check_interval = "1h"                     # Default
```

**`purpose` ist die zentrale Routing-Logik.** Er fließt
(a) als erster Satz in jede Tool-Description der Quelle und
(b) in die `instructions` des MCP-Servers, die alle Quellen mit Purpose und Trust-Leiter
auflisten. Ebenso der `purpose` von `[search_all]` für `memory_search_all` (§11a). Querverweise und Konfliktregeln („für aktuelle Fakten gilt das Wiki“) stehen im
Purpose und sind ohne Code-Änderung anpassbar. Startwerte stammen aus dem bisherigen
Hermes-Memory-Skill.

## 7. Auth und Scopes

- **Tokens pro Client:** 32 Zufallsbytes, erzeugt mit `kp token new <client>`, einmal
  angezeigt. In der Config steht nur der SHA-256-Hash.
- **Verifier:** `core/auth.py` bildet den Hash und vergleicht per `hmac.compare_digest`; eine
  schmale `TokenVerifier`-Unterklasse in `interfaces/mcp/server.py` gibt daraus
  `AccessToken(client_id, scopes)` zurück. Nicht `StaticTokenVerifier` (Klartext, laut Doku
  nicht für Produktion).
- **Scopes:** `<quell-instanz>:<aktion>` mit `read` und `write`. Was `write` bedeutet, legt
  die Quelle fest: `pr_only`-Wiki = neuer Branch + PR, `direct_write`-Wiki = Commit/Push,
  Radar = Frage/Task einreichen. Keine Wildcards, keine impliziten Scopes. Ein Wiki bietet
  `<wiki>:write` nur mit `mode` `pr_only` oder `direct_write` an (§9.6). Einziger Scope ohne Quelle:
  `memory:read` für `memory_search_all`, angeboten nur mit `[search_all]`; er öffnet keine Quelle, gefragt werden nur
  die Quellen, die der Client ohnehin lesen darf (§11a).
- **Strikte Startprüfung:** Der Server startet nicht bei unbekanntem Scope, unbekannter Quelle
  oder einer Aktion, die die Quelle nicht anbietet (z. B. `facts_wiki:write` ohne `mode`).
  Schreibrecht gibt es damit nur, wenn Quelle (`mode`) **und** Client (Scope) es haben.
- **Client-Identität für Quellen:** `_as_tool` setzt vor dem Handler die ContextVar
  `core.auth.CLIENT` auf den Client-Namen; ein Job (Abholschein) erbt sie. Quellen lesen sie,
  ohne FastMCP zu kennen (Write-Tools: Branch-Name, Commit-Trailer). Ohne Identität (z. B. stdio)
  lehnen Write-Tools ab.
- **Durchsetzung:** jede Capability deklariert ihren Scope, FastMCP-`auth=require_scopes(…)`.
  Ohne Recht ist ein Tool in `tools/list` unsichtbar und nicht aufrufbar.
- **Rotation:** neues Token, Hash ersetzen, Neustart. **Widerruf:** Client-Eintrag löschen.
- **Abholschein (`wait`):** Ein Client kann `wait` bekommen (Claude Desktop bricht nach 60 s ab:
  `40s`). Läuft ein Aufruf länger, antwortet der Proxy mit einem Abholschein; das Ergebnis holt
  der Client mit `fetch_result` ab (ohne Scope, nur eigene Jobs). Details:
  `2026-10-06-slow-tool-tickets-design.md`.

## 8. Quelle Hindsight

**Upstream-Zugriff:** schlichter `fastmcp.Client` mit `StreamableHttpTransport(url,
auth=<token>)`, kein `ProxyClient`, damit kein eingehender Header weitergereicht wird. Sein HTTP-Client
(`upstream.py` `_http_client`, `trust_env=False`) übernimmt nichts aus der Umgebung: Ein Proxy aus `HTTP_PROXY`,
`HTTPS_PROXY` oder `ALL_PROXY` bekäme sonst den Token, und auch `SSL_CERT_FILE`/`SSL_CERT_DIR` gelten nicht (eine
eigene CA für ein HTTPS-Hindsight gehört in den System-Trust-Store). Er folgt selbst keinen Redirects; der
Transport folgt ihnen nur innerhalb des Origins. Eine neue
Session pro Call (einfach, robust gegen Hindsight-Neustarts); persistente Session erst, wenn das
Call-Log Latenzprobleme zeigt. Die Facade ruft nie die REST-API auf. Hindsight meldet Fehler
nicht als MCP-Fehler, sondern als normales Ergebnis mit Feld `error`
(`{"error": "…", "results": []}`); der Adapter wandelt das (wie `is_error`) in einen `SourceError` mit
generischem Text um (`hindsight <tool> failed (upstream error)`), der Upstream-Text steht nur im
Log, weil er interne URLs, Keys oder fremde Anweisungen enthalten kann. `recall` liefert
`{"results": [{id, text, fact_type, mentioned_at, occurred_start, occurred_end, document_id, tags, context, scores, …}]}`,
`reflect` liefert `{"text": …}` plus `structured_output`, wenn ein `response_schema` übergeben
wurde.

**Timeouts** gelten pro Aufruf: Das Limit des Aufrufs ist der Client-Timeout (er begrenzt auch
jedes einzelne HTTP-Lesen) und zugleich die Frist (`asyncio.timeout`) über alle Requests des
Aufrufs; danach `SourceError` (`upstream.py` `call`). Das ist keine harte Deadline: Der Session-
Abbau des Clients (HTTP DELETE) läuft nach Ablauf noch und kann bis zu ein Lese-Timeout (= das
Limit) überschreiten; ein hängendes DELETE kann auch einen schnellen, erfolgreichen Aufruf zum
`TimeoutError` machen. Die harte Grenze ist der FastMCP-Tool-Timeout (s. u.). Limits: `recall` und
`contract()` nutzen `timeout` (Default `60s`), `reflect` nutzt `reflect_timeout` (`120s`), der
Orientierungsschritt von `explore` nutzt `explore.timeout` (`90s`). Dazu trägt jede Capability einen äußeren FastMCP-Tool-Timeout
(`Capability.timeout`): `timeout + 5` für `recall`, `reflect_timeout + 5` für `reflect`,
`explore.timeout + timeout + 10` für `explore`. Der schlimmste Fall von `explore` ist
`explore.timeout + timeout` (Orientierung, dann die parallelen Recalls; mit den Defaults 150 s). Die
Tool-Description nennt diesen Wert; ein Client mit kürzerem Timeout (z. B. Claude Desktop, 60 s)
bekommt `wait` und damit für langsame Aufrufe einen Abholschein (§7).

FastMCP-Telemetrie (Trace-Weitergabe) ist aus: `build_server` setzt den Telemetrie-Modus auf
`off` (`interfaces/mcp/server.py`), damit Clients keinen Trace-Kontext an Upstreams durchreichen
können.

| Facade-Tool | Upstream | Zweck |
|---|---|---|
| `hindsight_explore(question)` | reflect → recall | Einstiegspunkt für Agents (Ablauf unten) |
| `hindsight_recall(query, budget="mid", max_tokens?, sources=false)` | `recall` | gezieltes Nachfassen, ohne LLM, schnell; `budget` ∈ `low`/`mid`/`high`; `max_tokens` (≥ 1) begrenzt die Gesamtgröße der Treffer (Upstream-Default 4096); `meta.date` = `occurred_start`, sonst `mentioned_at`; Observations zusätzlich `meta.updated` = `mentioned_at` (letzte Überarbeitung); `meta.until` = `occurred_end`, `meta.mentioned` = `mentioned_at`, wo `date` das Ereignisdatum zeigt (nicht bei Observations, entfällt am selben Tag), `meta.context` = Hindsights `context` (Plan 12); `sources=true` liefert nach den Ergebnissen die Quellfakten der Observations (`include_source_facts`, Limit `sources_max_tokens`), verknüpft über `meta.sources` (Observation) und `meta.source_of` (Fakt), abgeschnitten → Warnung `truncated` |
| `hindsight_reflect(question, budget="low", sources=false)` | `reflect` | explizite Synthese; `budget` ∈ `low`/`mid`, kein `high`; `sources=true` (`include_based_on`) liefert nach der Antwort die Memories, auf denen sie beruht, Mental Models als `synthesized`, ohne Directives (Plan 12) |
| `hindsight_pages_tree()` | `get_knowledge_base_tree` | Seiten der Knowledge Base flach, mit `meta.path` (Ordner), Frage, Tags, `updated` (letzte Aktualisierung), `stale`; leer = keine angelegt |
| `hindsight_pages_search(query, limit=10)` | `search_knowledge_base` | gereihte Seiten mit Snippet (`synthesized`), Frage, `updated`; `limit` 1-50, kein Tags-Filter (nicht im MCP-Tool) |
| `hindsight_pages_read(page_id)` | `get_knowledge_page` | eine Seite als Markdown mit Frontmatter (`synthesized`), `updated` |
Alle mit Scope `hindsight:read`, Trust `conversational`. Knowledge Pages:
`2026-10-19-hindsight-pages-design.md`.

**`explore`-Ablauf** (setzt die Reflect-First-Policy aus dem Hermes-Skill um):
1. Orientierung: `reflect(query=question, context=<feste Orientierungsanweisung>,
   budget=reflect_budget, max_tokens=reflect_max_tokens, response_schema=<beschriebenes Schema>)`
   mit den Defaults `low` und 800. Der `context` weist das LLM an, kurz zusammenzufassen, was das
   Memory zur Frage hält, und gezielte Suchqueries vorzuschlagen. Das Schema ist ein Objekt aus
   `summary` (String) und `queries` (String-Array, höchstens `max_followups`, Default 3), beide
   Pflicht, beide mit Beschreibung (`capabilities.py` `ORIENTATION_CONTEXT`, `orientation_schema`).
   Findet relevante Bereiche, Tags, Dokumente.
2. Gezielt: `recall(…, budget=followup_budget, prefer_observations=…)` (Defaults `mid`, `true`) nur für die
   vorgeschlagenen Queries (untereinander parallel), nach Memory-ID dedupliziert. Liefert `reflect` eine
   Zusammenfassung ohne Queries, wird stattdessen die Frage selbst recallt. `prefer_observations` lässt Welt-Fakten
   weg, die eine Observation schon wiedergibt (Hindsight dedupliziert Observations teilweise, Fakten bewusst nicht).
   Arbeitsteilung: explore liefert den Überblick aus Observations, `hindsight_recall` (ohne `prefer_observations`)
   die einzelnen, auch neuesten Fakten; die Tool-Beschreibung von explore sagt das.
3. Envelope: ein Item „Orientierung“ (`synthesized: true`) plus die Belege.
4. Fallback: Liefert `reflect` nichts Brauchbares, schlägt fehl oder überschreitet `explore.timeout`,
   dann `recall(question, budget=followup_budget, prefer_observations=…)` (Default `mid`), Warnung `explore_degraded`. Bewusst sequenziell: Ein
   paralleles Roh-`recall` wäre genau der Einzel-Recall, den die Policy vermeiden will, und
   kostete bei jedem Aufruf Hindsight- und TEI-Last; `recall` ist ohne LLM schnell, der Fallback
   kostet also nur Sekunden. Gemessen: ein `reflect` mit Budget `low` brauchte im Test länger
   als 60 s, daher der Default `90s`.

**Größe von `explore`, bewusst so gelassen** (gemessen 2026-10-15 mit drei Fragen, 66–95k Zeichen; in Claude Code
landet das Ergebnis in einer Datei): Hindsights `max_tokens` füllt auf (lange, oft aktuelle Observations fallen, kurze
Dubletten rücken nach); ein Schnitt nach Rang oder eine relative Score-Schwelle `min + f·(max − min)` verlor bei
halbierter Größe die meisten wichtigen Memories (Rang 15–25), die Schwelle misst zudem nur die Streuung. Ein Umbau
ohne Deckel (`prefer_observations`, Reißverschluss nach Rang, `meta.query`/`meta.score`) war live und wurde
zurückgenommen: `prefer_observations` blendet Welt-Fakten hinter veralteten Observations aus (aus „von Podman auf
Apple Container gewechselt“ wurde eine Observation aus der Podman-Zeit auf Rang 1), Observations untereinander
bleiben redundant, der Rest brachte keinen klaren Gewinn. `prefer_observations` allein kam am 2026-10-16 auf Wunsch
des Users zurück (Schritt 2, mit der Arbeitsteilung explore/recall): Es entfernt das Echo der Welt-Fakten (Q2: 52
statt 108 Treffer, keine wortgleiche Dublette mehr), und `meta.updated` zeigt das Alter einer Observation; der Preis
bleibt, dass ein neuerer Fakt hinter einer veralteten Observation in explore fehlen kann. Hindsights `scores` (0.10.2): `final`, `reranker`,
`semantic`, `keyword`; `final` ist der Reranker-Score mit Boosts, kann über 1 liegen, die Liste ist danach sortiert.
Zeitfelder (Spike 2026-10-15, 33 Observations): Bei Observations ist `occurred_start`/`occurred_end` der abgedeckte
Zeitraum, `mentioned_at` die letzte Überarbeitung (nennt der Text ein Datum, „Stand 2026-07-06“, passt es zu
`mentioned_at`, nicht zu `occurred_end`); `metadata` war leer, `source_fact_ids` kam nicht mit. Daher `meta.updated`. Seit Plan 12 (2026-11-02) zeigt jedes Item auch `until` (`occurred_end`) und bei Fakten mit Ereignisdatum `mentioned` (`mentioned_at`), damit kein Datum Hindsights verloren geht.
Alt gegen neu gewichtet der Agent, nicht der Proxy: Wie stark das Alter zählt, hängt an Frage und Thema („wie ist es
jetzt?“ gegen „warum damals?“); Hindsight gibt Aktualität nur als kleinen Bonus in `final` (etwa ±20 %).

Für Analysen statt Fakten ruft der Agent danach `hindsight_reflect(…, budget=mid)` selbst auf.
Parameter stehen in der Config, der Ablauf liegt komplett in `capabilities.py`.

## 8a. Quelle LightRAG (Plan 6)

**Zweck.** Dokumente, die du auswählst und selbst einspielst (Stand 2026-10-13: zwei eigene deutsche Bücher, ein
Fantasy-Roman und ein Rollenspiel-Regelwerk; LightRAG 1.5.7, API `0344`). Agents fragen dort, wenn sich eine Frage
ausdrücklich auf Dokumente bezieht oder eine andere Quelle auf deine Dokumente verweist (Hindsight weiß, dass du
Bücher geschrieben hast). Die Wikis folgen dem Wiki-Format (§10); in LightRAG liegen fertige Dokumente, wie sie sind.
Trust `selected` (§5). Kein `explore` wie bei Hindsight: `ask` ist schon die Synthese mit Quellen.

**Nur lesen, kein `mode`.** Einspielen und Löschen machst du (WebUI auf `127.0.0.1` oder REST; später evtl. die
knowledge-pipeline mit eigener Oberfläche). Über MCP ginge nur ein Verweis auf eine Datei, nie ihr Inhalt:
Tool-Argumente schreibt das Modell, ein Buch wären Hunderttausende Tokens, ein PDF Base64, und selbst ein kurzer Text
käme als Abschrift des Modells an statt als treue Kopie. Der billige Weg wäre ein Scan-Trigger
(`POST /documents/scan` nach Ablage im Eingangsordner), ohne Auslöser. Ein `mode`-Feld (Default lesen) lässt sich
ohne Bruch nachrüsten.

**Instanzen.** `type = "lightrag"`, beliebig viele Instanzen, jede mit eigener `url`, eigenem Key, eigenem `purpose`
und optional `workspace` (Header `LIGHTRAG-WORKSPACE`): mehrere Sammlungen auf einem Server oder je ein Server.
Workspaces eines Servers teilen Key, Prozess, LLM-Warteschlange und die ganze Modell-Konfiguration (z. B.
`summary_language = German`, LLM, Embedding, Chunking): Sammlungen verschiedener Sprache oder Art (deutsche
Belletristik, englische Technik-Paper) gehören eher in eigene Container, Workspaces passen für gleichartige
Sammlungen. Ein Key öffnet alle Workspaces eines Servers; die Trennung ziehen dann nur die Scopes. Probe 2026-10-13:
Mit dem nicht eingerichteten Namen `kp-probe` lieferte `/documents/paginated` die Dokumente des Default-Workspace
(die OpenAPI deklariert den Header nicht). Vermutlich wirkt er nur für eingerichtete Workspaces; der User nutzt
bisher nur den Default. Weil eine Instanz bei ignoriertem Header still eine fremde Sammlung unter ihrem eigenen
Scope zeigen würde, vergleicht `kp smoke` bei gesetztem `workspace` die Dokumentliste mit der des Default-Workspace
(Smoke, unten).

**Routing und Bestand.** Der handgeschriebene `purpose` nennt Thema und Sprache der Sammlung (z. B. „ask in
German“); mehr sieht ein Agent beim Sessionstart nicht von der Instanz. Keine lokale Dokumentliste und keine
Beschreibungen pro Dokument (abgewogen 2026-10-12): Das Routing leistet der `purpose`; eine Suche lässt sich in 1.5.7
nicht auf ein Dokument eingrenzen (kein Filter in `QueryRequest`); die Herkunft trägt jeder Treffer selbst
(`file_path`); Fragen nach dem Bestand beantwortet die Live-Liste ohne LLM. Beschreibungen müssten von Hand oder per
LLM entstehen, denn LightRAG speichert beim Einspielen keine eigenen Metadaten (`/documents/text` kennt nur `text`,
`file_source`, `chunking`). Auslöser für später: §3.

**Upstream-Zugriff.** REST über `httpx2`, kein MCP und kein Community-MCP-Server dazwischen (ein weiterer Prozess mit
dem Key und dessen Tool-Schnitt statt unserem). Ein kurzlebiger Client pro Aufruf (wie bei Hindsight eine Session
pro Call), `trust_env=False`, keine Redirects: Der Key geht nur an `url`. Header: `X-API-Key` (nur mit
konfiguriertem Token) und `LIGHTRAG-WORKSPACE` (nur mit `workspace`; der Smoke fragt zum Vergleich einmal ohne); die
Requests baut die Quelle selbst, kein Client-Header geht upstream. Genutzt werden nur `POST /query/data`, `POST /query`, `POST /documents/paginated` und
`GET /openapi.json` (Vertrag), nie schreibende Endpunkte. Jeder Aufruf ist ein Request; sein Limit gilt pro Request
und zugleich als Frist (`asyncio.timeout`) für den Aufruf.

| Facade-Tool | Upstream | Zweck |
|---|---|---|
| `<name>_search(query, mode="mix", max_tokens=None)` | `POST /query/data` | Kontext ohne LLM-Antwort: Entitäten und Beziehungen aus dem Graphen, Original-Textstellen; schnell (gemessen 0,7–5,6 s) |
| `<name>_ask(question, mode="mix")` | `POST /query` | Antwort von LightRAGs LLM mit Quellen; langsam (gemessen 39 s) |
| `<name>_documents()` | `POST /documents/paginated` | Bestand: Datei, Status, Größe, Datum, Textanfang |

Alle mit Scope `<name>:read` und dem Trust der Config (Default `selected`).
- **`mode`** ∈ `local` (Entitäten), `global` (Beziehungen), `hybrid`, `naive` (nur Textstellen, ohne LLM), `mix`
  (Graph und Textstellen; mit Reranker LightRAGs Empfehlung). Kein `bypass` (reicht nur das LLM durch). Jeder Modus
  außer `naive` ruft LightRAGs LLM einmal für Schlüsselwörter. `query` bzw. `question` braucht mindestens 3 Zeichen
  (LightRAG lehnt kürzere ab, der Proxy sagt das lesbar).
- **Budget von `search`.** Ungebremst liefert `/query/data` ~146 KB pro Frage (gemessen: 25 Entitäten, 68
  Beziehungen, 9 Textstellen à ~5.700 Zeichen). `max_tokens` (1–30.000; Default `max_tokens` der Config, 8.000) geht
  als LightRAGs eigenes Budget mit: `max_total_tokens` = `max_tokens`, `max_entity_tokens` und `max_relation_tokens`
  im Verhältnis von LightRAGs Defaults (6.000 bzw. 8.000 von 30.000); LightRAG kürzt dann selbst nach Rang.
  Sicherung im Proxy: höchstens `4 × max_tokens` Zeichen Inhalt über alle Items zusammen; Items, die darüber
  hinausgehen, entfallen vom Ende her (also zuerst Textstellen). Ist schon das erste Item länger als die ganze Grenze
  (sehr kleines `max_tokens`), wird es gekürzt statt verworfen, damit die Antwort nie leer ist. Notice `truncated`:
  `<N> of <M> results left out[, the first one shortened] (size limit max_tokens=<T>)`. LightRAGs Budget begrenzt
  auch die Textstellen, die Sicherung greift also nur im Ausnahmefall (Probe 2026-10-13, `mix`: 8.000 Tokens → 6
  Entitäten, 10 Beziehungen, 2 Textstellen, 23.656 Zeichen; `naive` 8.000 → 4 Textstellen, 23.495 Zeichen). Bei
  4.000 Tokens kam keine Textstelle mehr (6 Entitäten, 6 Beziehungen, 5.823 Zeichen): LightRAG hält einen Teil des
  Budgets für den eigenen Prompt frei. Die Tool-Beschreibung sagt das („below about 5000 … no room for passages“).
- **Items von `search`** in LightRAGs Reihenfolge (Entitäten, Beziehungen, Textstellen), `meta.kind` ∈ `entity` |
  `relation` | `passage`:
  - `entity`: `ref` `entity:<Name>`, `title` der Name, `content` die Beschreibung, `meta` `type`, `files`, `indexed`;
    `synthesized: true`.
  - `relation`: `ref` `relation:<A>→<B>`, `title` „A → B“, `content` die Beschreibung, `meta` `keywords`, `files`,
    `indexed`; `synthesized: true`.
  - `passage`: `ref` die `chunk_id`, `title` die Datei, `content` der Originaltext, `meta` `file`; ohne
    `synthesized` (Originaltext).
  - Entitäten und Beziehungen sind `synthesized`, weil ihre Beschreibungen LightRAGs LLM beim Einspielen
    zusammengefasst hat; original sind nur die Textstellen. Der Trust bleibt `selected` (die Auswahl ist deine),
    `synthesized` sagt dem Agenten, was Zitat ist und was Zusammenfassung.
  - `<SEP>` (LightRAGs Trenner für zusammengeführte Werte) trennt in `files` die Dateien (`files` ist eine mit `; `
    verbundene Zeichenkette wie Hindsights `tags`, weil der Textblock für LLM-Clients nur skalare `meta`-Werte zeigt,
    §5) und wird in Beschreibungen zum Zeilenumbruch. `indexed` ist das Datum (UTC) aus `created_at`, also der Zeitpunkt des Einspielens, nicht des
    Inhalts; bewusst nicht `updated` (im Wiki: zuletzt geprüft). Textstellen haben kein Datum. Einträge ohne die
    nötigen Felder werden übersprungen.
- **Item von `ask`:** `ref` `answer`, `title` `Answer`, `content` die Antwort, `synthesized: true`, `meta` `files`
  (aus `references`, wie oben eine Zeichenkette) und `mode`; eine leere Antwort ist ein `SourceError` (`lightrag ask
  returned an empty answer`). Ohne `conversation_history`, `user_prompt`, `response_type`. Die Beschreibung sagt: langsam, und
  `<name>_search` vorziehen, wenn der Agent aus den Textstellen selbst antworten kann. Clients mit `wait` (Claude
  Desktop, 40 s) bekommen dafür oft einen Abholschein (§7).
- **Items von `documents`:** eine Seite mit 200 Einträgen, sortiert nach Datei; pro Dokument `ref` und `title` die
  Datei, `content` der Textanfang (`content_summary`, meist die Titelei), `meta` `status`, `chars`, `chunks`,
  `indexed` (hier aus `updated_at`, dem Ende der Verarbeitung). Kein `error_msg` (kann Interna enthalten). Mehr als
  200 Dokumente: Notice `truncated`.

**Timeouts.** `timeout` (Default `30s`) für `search`, `documents` und den Vertrag, `ask_timeout` (Default `120s`;
LightRAGs eigenes `llm_timeout` ist 240 s) für `ask`; `Capability.timeout` jeweils + 5 s.

**Fehler.** `SourceError` mit generischem Text; der Upstream-Text geht nur einzeilig gekürzt ins Log, weil er
Interna oder fremde Anweisungen enthalten kann. `<op>` ist `search`, `ask`, `documents` oder `contract`.

| Fall | Text |
|---|---|
| keine Verbindung | `lightrag <op> failed (unreachable)` |
| Timeout | `lightrag <op> failed (timeout after <N>s)` |
| HTTP 401/403 | `lightrag <op> failed (HTTP <code>, check the API key)` |
| andere HTTP-Fehler, `status: failure` (außer mit `metadata.failure_reason: no_results`: das ist kein Fehler, sondern ein leeres Ergebnis ohne Treffer), unlesbare Antwort (kein JSON, kaputter gzip-Body) | `lightrag <op> failed (upstream error)` |

**Drift (§11).** Vertrag: `server_version` (`info.version` der OpenAPI, heute `0344`) und die drei genutzten
Operationen unter den Schlüsseln `POST /query/data`, `POST /query` und `POST /documents/paginated`, je mit
Request-Schema und Response-Schema (200), `$ref`s aufgelöst. `used_by` bildet sie auf `_search`, `_ask` und
`_documents` ab. Ein Lock pro Adaptertyp für alle Instanzen (wie bei Hindsight): passt, solange sie auf dieselbe
Version zeigen. Die Drift-Schleife (Prüfung beim Start, dann alle `drift_check_interval`, Notice `upstream_drift`)
wandert aus der Hindsight-Quelle nach `core/drift.py` und gilt für beide Quellen unverändert. `/openapi.json` wird mit
Key geholt, damit der Check auch funktioniert, wenn die API-Doku hinter Auth liegt.

**Smoke (§13).** Vertrag wie bei Hindsight (fehlende Operation → Fehler `upstream operations missing: [...]`; kein
Lock oder geändert → Warnung), dann `documents` (Auth, Anzahl; Dokumente mit Status `failed` → Warnung `failed
documents (<N>): <Dateien>`, höchstens fünf genannt), dann `smoke_query` (Default `overview`) mit `mode = "naive"`:
Embedding und Rerank, ohne LLM. Ergebnis `<N> documents, search ok (<M> results)`. Mit `workspace` zusätzlich die
Dokumentliste ohne Header: Ist sie nicht leer und gleich der eigenen, Warnung `workspace '<w>' seems ignored by
LightRAG: it lists the same documents as the default workspace`. Ein Rerank-Fehler bleibt dabei unsichtbar, weil LightRAG still auf
die ursprüngliche Reihenfolge zurückfällt und nur in sein eigenes Log schreibt.

**Für `memory_search_all`** (§11a, Plan 8): Die Quelle liefert dieselbe Suche wie `search` (`mix`, Budget der Config,
Zeichensicherung); `memory_search_all` kürzt jeden Treffer selbst auf sein bestes Fenster. Textstellen bleiben ohne
Datum (entschieden 2026-10-13): Das Datum ihres Dokuments wäre wie `indexed` das des Einspielens, nicht des Inhalts,
und LightRAG speichert kein Erscheinungsjahr o. ä. (keine eigenen Metadaten beim Einspielen); ehrlicher ist „ohne
Datum“ mit dem Trust `selected`.

## 9. Quelle Wiki

### 9.1 Sync
- Pro Wiki ein **voller** Clone (Historie nötig für §9.5) unter `$KP_DATA_DIR/wikis/<instanz>`,
  ein reiner Lese-Spiegel.
- Vor jeder Query: Ist der letzte Versuch älter als `pull_ttl`, Wiki-Lock holen, im Lock erneut
  prüfen, dann `git fetch` (Timeout 15 s, beim Clone 120 s) und `git reset --hard origin/<branch>`.
  Gleichzeitige Requests warten auf diesen einen Pull. Hat sich HEAD geändert, wird der Index neu gebaut.
- Fehlschlag: lokalen Stand ausliefern, `freshness.stale = true` plus Warnung `sync_failed`;
  nächster Versuch erst nach der nächsten TTL.
- Defekter oder fremder Clone: Das erste `ensure()` jedes Prozesses übernimmt einen vorhandenen
  Clone nur, wenn `HEAD` und `origin/<branch>` auflösbar sind und `remote.origin.url` gleich
  `repo_url` ist; sonst löschen und neu klonen (erst nach `<instanz>.clone`, dann an seinen Platz;
  ein abgebrochener Clone wird nie übernommen), der Spiegel ist wegwerfbar. Scheitert auch das, ist
  nur dieses Wiki `unavailable`; der Server startet trotzdem (`start()` klont im Hintergrund). Ein
  abgebrochener Tool-Aufruf beendet einen laufenden Sync nicht; nur die git-eigenen Timeouts tun das.
- Jeder Treffer (`search`, `read`) trägt Wiki-Name, Trust, `last_sync` (letzter erfolgreicher
  Sync; nach einem Neustart die Zeit der Marke `.git/kp-synced`) und den Commit-SHA.

### 9.2 Git-Isolation
Jeder git-Aufruf läuft mit einer neu gebauten Umgebung (nur `PATH` wird übernommen):
`GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null`, eigenes `HOME` unter `$KP_DATA_DIR`,
`GIT_TERMINAL_PROMPT=0` und, bei Aufrufen im Spiegel, `GIT_CEILING_DIRECTORIES` (dessen
Elternordner; git sucht nie oberhalb), dazu `-c credential.helper=` und `-c http.followRedirects=false` (der Token-Header
folgt keiner Umleitung). Das Token wird nur über `GIT_CONFIG_COUNT/KEY/VALUE` als
`http.extraHeader` gesetzt (`Authorization: Basic base64("kp:" + token)`), steht also nie in
URL, `.git/config` oder `ps`. Grund: Ohne diese Isolation griffe git bei fehlendem oder
abgelaufenem Token still auf andere Credentials zurück (beobachtet: macOS-Keychain-Helper).
Die genaue Header-Form gegen Forgejo wird im ersten Integrationstest bestätigt. `repo_url`, `web_url` und
`forge.api_url` tragen keine Credentials und brauchen einen Host (außer `file://` für Tests): `https:///<token>@host/…`
hat für `urlsplit` keinen Host, git liest es aber als Userinfo und schriebe es in Fehlertexte und `.git/config`.
Der Schreib-Klon
(§9.6) läuft mit derselben Isolation; Autor und Committer (`knowledge-proxy`) setzt sein eigener
`Git`-Runner über `GIT_AUTHOR_*`/`GIT_COMMITTER_*` in der Umgebung, Pushes nie mit `--force`.

### 9.3 Suche (hybrid)
**Lexikalisch:** SQLite FTS5 im Speicher mit **Trigram-Tokenizer** und `remove_diacritics`
(Teilwörter: „teig“ findet „Sauerteig“, „parmane“ findet „Goldparmäne“). Einheit ist der
H2-Abschnitt; indexiert: Pfad, Titel, Überschrift, Tags, Text; BM25-Gewichte 1, 5, 3, 2, 1.
Ausschnitte per eigener Funktion (Fenster um das erste Query-Wort, gleich für Vektor-Treffer). Die
Query wird bereinigt (Wörter ab 3 Zeichen, Satzzeichen am Rand entfernt, jedes auf 64 Zeichen gekürzt,
höchstens 32 verschiedene, gequotet, mit OR verknüpft), damit FTS-Syntax weder Fehler noch Injection erzeugt.
Ein Wort ist eine Phrase aus all seinen Trigrammen, und die Abfrage läuft auf der Event-Loop: Ungekürzt kostete
ein Wort mit 30.000 Zeichen 3 s und 300 MB, 32 solche Wörter mehrere GB (Projekt-Review 2026-10-13); gekürzt
kostet der schlimmste Fall (32 Groß-/Kleinschreibungsvarianten eines 64-Zeichen-Worts) auf einem dichten Index mit
800 Abschnitten rund 0,6 s und wächst linear mit dem Index (3.700 Seiten × 4 Abschnitte × 10 Zeilen: 3,2 s; eine
gewöhnliche Query 0,04 s; das Facts-Wiki hat heute 236 Abschnitte), und ein langes Wort findet seine Seite über
die ersten 64 Zeichen. Bei einem neuen
HEAD wird der Index komplett neu gebaut (Millisekunden bei ~100 Seiten).

**Semantisch (nur mit `[semantic]`):** Gewinn sind Treffer über Sprachgrenzen („apple tree pruning“ →
„Apfelbaum“) und über Synonyme („reverse proxy“ → nginx-Seite).
- Einheit ist der H2-Abschnitt (liefert der Parser). Vektoren über die OpenAI-Embeddings-API
  (`POST {embed_url}`, z. B. TEI oder LiteLLM `.../v1/embeddings`), in Batches von `batch_size`, jeder
  Text auf `embed_max_chars` gekürzt (die API kennt kein `truncate`), höchstens `max_concurrent`
  Requests gleichzeitig pro Endpunkt und Wiki-Quelle (ein Client pro Wiki).
- Embedding-Cache in SQLite (`$KP_DATA_DIR/wikis/<instanz>.embeddings.sqlite`), Schlüssel = Hash
  aus Modellname und Abschnittstext; Modellname ist `embed_model`, sonst das `model`, das der Server
  auf eine Probe meldet (TEI: seine Modell-ID), einmal pro Prozess; nach einem Pull werden nur
  geänderte Abschnitte neu eingebettet. Das übernimmt ein Hintergrund-Task pro neuem HEAD in Stücken von
  `batch_size × max_concurrent`, jedes Stück sofort im Cache (Frist `index_timeout` pro Stück); eine
  Suche wartet nie darauf und nutzt die Vektoren, die schon da sind.
- Vektorsuche als Skalarprodukt der normierten Vektoren (`math.sumprod` über `array("f")`, stdlib;
  numpy erst bei deutlich mehr Inhalt).

**Ablauf einer Suche:** FTS-Top `rerank_candidates/2` (je Seite der beste Abschnitt) ∪ Vektor-Top
`rerank_candidates/2` (Default 10 + 10; Query und Texte auf `rerank_max_chars` gekürzt) → Reranker
(llama-server oder LiteLLM `POST /v1/rerank`, Cohere/Jina-API, optionaler Bearer-Key aus
`rerank_token_env`/`rerank_token_file`, optional `model` aus `rerank_model`) bestimmt die Reihenfolge → `limit` Treffer, pro Seite der
beste Abschnitt. Der Reranker ist die Zusammenführung; es gibt keine Gewichte zu tunen. Scheitern
Embedding oder Rerank (Fehler oder `query_timeout`): FTS-Reihenfolge, nach einem Rerank-Fehler
gefolgt von reinen Vektor-Treffern; ein gescheitertes Query-Embedding überspringt den Rerank. Dazu
die Warnung `semantic_unavailable`. Ohne `[semantic]`: nur FTS, ohne Warnung.

### 9.4 Tools pro Wiki
| Tool | Liefert |
|---|---|
| `<wiki>_search(query, limit=10)` | Pfad, Titel, Typ, Status, `updated`, Snippet, URL |
| `<wiki>_read(path, at="")` | ganze Datei samt Front Matter, dessen skalare Felder, strukturierte Fakten (`meta.facts`), URL, Commit; mit `at` (Datum `YYYY-MM-DD` oder Commit-ID) die Seite, wie sie damals war: ohne URL, mit `meta.version_date` und Warnung `historical` |
| `<wiki>_list(prefix="")` | kompakter Baum aus Pfad, Titel, Typ |
| `<wiki>_check()` | alle Validator-Funde des ganzen Wikis zum aktuellen Commit (§9.7) |
| `<wiki>_history(path="", text="", since="", until="", limit=10)` | Änderungen einer Seite oder Commits, die einen Text hinzufügten oder entfernten, neueste zuerst, mit Diff (§9.8) |

`read` normalisiert den Pfad (`./`, `//` und ein führendes `/` entfallen), erlaubt nur `.md` innerhalb des
Repos (kein `..`, kein `.git` in irgendeiner Schreibweise: auf einem Dateisystem ohne Groß-/Kleinschreibung ist
`.Git` das Repo-Verzeichnis), keine Steuer- und Formatzeichen (Unicode Cc, Cf, Cs, Zl, Zp: Sie fälschen Namen
und brechen Zeilen) und lehnt Symlinks nach außen ab. Fehlende Metadaten (z. B. vor der Migration) sind leer,
kein Fehler.

### 9.5 Umbenannte Seiten ohne Aliases
Findet `<wiki>_read` einen Pfad nicht, sucht die Facade in der Git-Historie nach einer
Umbenennung (`git log -M --diff-filter=R`) und liefert die neue Seite mit Warnung
`moved: alt → neu`. Agents mit alten Pfaden aus Hindsight-Memories landen so richtig, ohne
Alias-Dateien oder Front-Matter-Pflege. Der Validator nutzt dieselbe Suche für Fix-Hinweise
bei kaputten Links.

### 9.6 Write-Modi (Plan 4)

**Modi.** Pro Wiki-Quelle `mode` (Default `read`: keine Write-Tools, kein `<wiki>:write`):
- `pr_only` → Tool `<wiki>_propose(title, changes, description="", base="")`: ein **neuer** Branch
  `kp/<client>/<YYYY-MM-DD>-<slug>-<4 hex>` von `origin/<branch>`, ein Commit, danach ein PR gegen
  `<branch>` über die Forge (unten). Nie Push in bestehende Branches, nie auf `<branch>`, kein Force,
  kein Löschen von Refs. Braucht `forge`. Für das Facts-Wiki; gemergt wird nur von dir (§15).
- `direct_write` → Tool `<wiki>_write(message, changes, base="")`: ein Commit, Push ohne Force auf
  `<branch>` eines Agenten-Wikis. Nur mit `trust` `unverified` oder `external` (sonst startet der
  Server nicht): ungeprüft Geschriebenes wird nie besser als `unverified` ausgeliefert.
- Write-Tools entstehen nur, wenn `mode` es erlaubt **und** der Client `<wiki>:write` hat (§7). Ab
  `mode` braucht das Token der Quelle (`token_*`) Schreibrecht (ohne `token_*` startet der Server
  nicht); es gilt für Lese-Spiegel und Schreib-Klon. Kein eigenes Schreib-Token: beide lägen im selben Prozess, die eigentliche Grenze
  ziehen Bot-User und Branch Protection (§15).
- Grenzen pro Wiki: `max_changes` (Default 20, 1–100) Änderungen pro Aufruf, `max_page_kb`
  (Default 100, 1–1024; UTF-8-Bytes / 1024) pro Seite, die `put` oder `edit` schreibt (ein `move`/`delete` einer
  größeren Seite ist erlaubt); `title`/`message` eine Zeile mit höchstens 200 Zeichen ohne Steuer- und Formatzeichen
  (Unicode Cc, Cf, Cs, Zl, Zp: auch NUL, weiches Trennzeichen, Zero-Width-Joiner, Bidi-Marken; andere Leerzeichen
  wie NBSP sind erlaubt), `description` höchstens 10.000 Zeichen ohne NUL (die Forge lehnte sie sonst erst nach dem
  Push ab). Kein Ratenlimit: Das Call-Log zeigt Missbrauch, der Scope ist schnell entzogen.

**Änderungen (`changes`)**, eine Liste, der Reihe nach angewendet (jede auf den Stand nach der vorigen):

| `op` | Felder | Wirkung |
|---|---|---|
| `put` | `path`, `content` | Seite anlegen oder ganz ersetzen; fehlende Ordner entstehen |
| `edit` | `path`, `old`, `new` | `old` (nicht leer) muss genau einmal vorkommen, überlappende Treffer zählen mit (`aa` in `aaa` ist mehrdeutig); wird durch `new` ersetzt |
| `move` | `path`, `to` | Seite umbenennen (im Commit wie `git mv`); Quelle muss existieren, Ziel nicht; §9.5 findet die Seite danach über den alten Pfad |
| `delete` | `path` | Seite löschen; sie muss existieren |

Nach der letzten Änderung setzt die Facade `updated: <heute>` in jeder Seite, deren Bytes ein `put` oder `edit`
geändert hat (auch nach einem späteren `move`): die Zeile im Front Matter ersetzt, sonst vor dem schließenden
Marker ergänzt; eine Seite ohne Front Matter bleibt, wie sie ist. Zuletzt, damit ein `edit` die alte Zeile noch
zitieren kann; ein `move` allein setzt kein Datum. So kostet das Datum keine eigene Änderung.

Pfade (auch `to`) wie bei `<wiki>_read` (§9.4: normalisiert, `.md`, kein `..`, kein `.git` in irgendeiner
Schreibweise, keine Steuer- und Formatzeichen; ein Pfadfehler nennt `changes[i]`), dazu: kein Treffer in den
`ignore`-Globs der Quelle oder der `wiki-schema.toml` (solche Seiten prüft der Validator nicht:
`SCHEMA.md`, Templates, `skill/`), kein Symlink auf dem Weg (auch nicht die Seite selbst), Text (`content`,
`new`) ohne NUL. Die Globs unterscheiden Groß-/Kleinschreibung; deshalb prüft die Facade die geänderten Pfade
nach dem Commit in git's Schreibweise noch einmal gegen beide Ignore-Listen (auf einem Dateisystem ohne Groß-/
Kleinschreibung, z. B. macOS, ist `schema.md` sonst `SCHEMA.md`), und sie lehnt Dateien ab, die die `.gitignore`
des Repos ausschließt (sie würden validiert, aber nie committet). `wiki-schema.toml` ist damit nie beschreibbar
(kein `.md`): Das Schema ändert nur ein Mensch, denn ein PR würde gegen seine eigene Schema-Datei geprüft.
`apply_changes` nimmt nur normalisierte Pfade an und bleibt so auch ohne die Vorprüfung der Tools im Klon.

**Ablauf** (pro Wiki seriell über einen Lock; per `asyncio.shield` geschützt wie der Sync: Bricht
der Client ab, läuft der Schreibvorgang zu Ende, sein Ergebnis steht dann nur im Server-Log bzw. in der
Forge; der Tool-Timeout deckt einen Klon plus Fetch, Push und API, Clients mit `wait` bekommen einen
Abholschein):
1. Eingaben prüfen (Identität, Grenzen, Pfadsyntax), noch ohne git.
2. Schreib-Klon `$KP_DATA_DIR/wikis/<instanz>.write`: eine zweite `WikiMirror`-Instanz mit TTL 0
   (Clone, Übernahme und Git-Isolation wie §9.1/§9.2), nie der Lese-Spiegel. `fetch`,
   `reset --hard origin/<branch>`, `clean -fdx` (räumt Reste eines abgebrochenen Laufs). Der erste
   Schreibaufruf eines Prozesses klont; danach kommt pro Aufruf nur das Delta. Steht der Lese-Spiegel auf
   einem anderen Commit als `origin/<branch>`, ist er sofort fällig: Ein Agent, dem die Facade „neu lesen“
   sagt, sähe sonst bis zu `pull_ttl` den alten Stand (und überschriebe ohne `base` eine gerade gemergte
   Änderung).
3. Mit `base` (der Commit aus `meta.commit` von `_read`/`_search`, 7–40 Hex-Zeichen): Hat sich eine berührte Seite
   (`path`, `to`) zwischen `base` und `origin/<branch>` geändert, Abbruch mit „neu lesen“; ein
   unbekannter `base` ist ein Fehler. Nach dem Commit (Schritt 5) prüft die Facade das noch einmal mit git's
   Schreibweise der geänderten Pfade (auf macOS umginge `HOST.md` sonst den Schutz für `host.md`). `edit` ist
   auch ohne `base` geschützt (der Text muss passen).
4. Ops anwenden (dabei `ignore`-Globs von Quelle und `wiki-schema.toml` aus dem Klon, Symlinks),
   Größen prüfen; ohne Unterschied zu `origin/<branch>` Abbruch („keine Änderung“). Lehnt das Dateisystem ab
   (Name über 255 Bytes, fehlende Rechte), kommt „cannot apply (…)“ mit Index zurück.
5. Lokaler Commit: Autor `knowledge-proxy`, Nachricht aus `title`/`message`, Trailer `Client: <client>`.
6. Validator: `validate_repo(klon, changed_since=<origin/<branch>>)`, also geänderte Seiten plus
   Seiten, die auf sie verlinken, mit dem Schema aus dem Klon. **Fehler blocken** (nichts wird
   gepusht), Warnungen und Hinweise kommen mit. Ohne gültige `wiki-schema.toml` wird nie geschrieben.
7. `pr_only`: `git ls-remote` muss für den neuen Branch leer sein, dann
   `push origin HEAD:refs/heads/<neu>` ohne Force. Meldet git einen Fehler, fragt die Facade `ls-remote`
   noch einmal: Steht der Branch auf genau dem neuen Commit (z. B. Timeout nach der Annahme), gilt der Push als
   gelungen und der PR wird trotzdem geöffnet; sonst „nothing was written“ (gibt es den Branch nicht, mit
   „write permission or branch protection?“); antwortet der Remote nicht, „branch … may exist, look before
   calling again“. Dann `forge.open_pr` (Titel; Body: Client, geänderte Pfade in einem Codeblock,
   Validator-Warnungen in einem Codeblock mit höchstens 50 Zeilen und „… and N more“, zuletzt die
   Beschreibung des Agents, damit sie die Angaben der Facade weder verdecken noch fälschen kann; im Codeblock
   schleust auch ein Pfad kein Markdown ein). Die Refspecs baut die Facade selbst; vom
   Agent stammt nur der Slug (aus `title`, ASCII-kebab, höchstens 40 Zeichen).
   `direct_write`: `push origin HEAD:refs/heads/<branch>` ohne Force, danach ist der Lese-Spiegel
   sofort fällig (der nächste Lesezugriff pullt; `invalidate` wartet dafür einen laufenden Sync ab).
   Scheitert der Push, holt die Facade einmal nach: Ist der neue Commit Vorfahr von `origin/<branch>` (z. B.
   Timeout nach der Annahme, oder jemand hat inzwischen darauf aufgebaut), gilt er als gelungen; hat sich
   `<branch>` sonst bewegt → „erneut aufrufen“ (kein automatischer Retry), sonst „Push abgelehnt (Schreibrecht
   oder Branch Protection?)“; scheitert das Nachholen, „could not check whether the push … landed“ (erst lesen,
   dann erneut aufrufen).
   Jeder bestätigte Push steht mit Branch und Commit im Server-Log, ein unbestätigter als Warnung.

**Rückgabe:** ein Envelope mit einem Item: `ref` = PR-URL (`pr_only`) bzw. Commit (`direct_write`),
`content` = kurzer Text samt Warnungen (für Clients, die nur Text sehen), `meta`: `branch`,
`commit`, `changed` (Pfade), `issues` (Validator-Issues als Objekte).

**Fehler** (`SourceError`, wörtlich an den Agent, ohne Secrets und ohne absolute Server-Pfade: Der Pfad des
Schreib-Klons wird aus Meldungen entfernt, Gründe aus git und dem Klon-Sync stehen nur im Log):
- Validator: alle Issues in einer Antwort, eine Zeile pro Issue
  (`<severity> <code> <pfad>:<zeile>: <meldung> — fix: <fix>`, `— fix` nur mit Fix-Hinweis), Fehler zuerst,
  höchstens 50 Zeilen, dann „… and N more“, damit der Agent alles in einer Runde korrigiert. Seiten außerhalb
  des Change-Sets tragen den Zusatz „(not in your change)“: Ein Fehler, der schon auf `<branch>` bestand, blockt
  auch, solange es keine Baseline gibt (§3, „später“).
- Ops mit Index, Op und Pfad (`changes[2] (edit garden/apfel.md): 'old' occurs more than once, it must occur
  exactly once`), Pfadfehler mit Index (`changes[2]: invalid page path: …`), `base`-Konflikt, keine Änderung,
  Schema fehlt oder ungültig. Pfade in Meldungen sind auf 200 Zeichen gekürzt.
- Push durch, PR gescheitert: Meldung mit dem Branch-Namen; der Agent soll den User bitten, den PR von Hand
  zu öffnen (ein erneuter Aufruf pusht einen weiteren Branch; die Facade löscht keine Branches).

**Forge** (`forge.py`): Protocol mit `open_pr(branch, base, title, body) -> URL` und `check()`
(Fehler und Warnungen für `kp smoke`); `FORGES = {"forgejo": ForgejoForge}`, eine weitere Forge
(GitHub, GitLab) ist eine Klasse und ein Eintrag. Config pro Wiki als Inline-Tabelle
`forge = { type = "forgejo", api_url = "https://<host>/api/v1/repos/<owner>/<repo>" }` mit der vollen
API-Adresse des Repos: keine Ableitung aus `repo_url`, Wikis dürfen auf verschiedenen Hosts und unter
Unterpfaden liegen. Pflicht bei `pr_only`, optional bei `direct_write` (nur `kp smoke`), bei `read`
abgelehnt; `api_url` ohne Query und Fragment (sie steht in jedem Log-Eintrag und bekommt `/pulls` angehängt).
`ForgejoForge` (passt auch für Gitea): `POST {api_url}/pulls`, `GET {api_url}`
(`permissions`), Header `Authorization: token …`, `httpx2` ohne Redirects (das Token folgt keiner
Umleitung), Timeout 15 s für den ganzen Request (`asyncio.timeout`: Eine tröpfelnde Forge hielte sonst den
Schreib-Lock), jeder Fehler (`except Exception`, auch eine unbrauchbare `api_url`) ergibt einen generischen
Fehlertext (Details mit den ersten 300 Zeichen der Antwort ins Log). `check()`: kein `push` → Fehler,
`admin` → Warnung (Bot-User ohne Admin, §15). Das sind die Rechte des Users hinter dem Token, nicht
dessen Scope: Ob das Token `write:repository` hat, zeigt erst ein echter Push.

**Tool-Beschreibungen** sagen: erst lesen und `base` mitgeben; `updated` setzt die Facade (oben);
Format wie vorhandene Seiten desselben Ordners bzw. `SCHEMA.md`; alle Issues kommen in einer Antwort; ein
Timeout stoppt den Schreibvorgang nicht (vor einem erneuten Aufruf lesen; vor einem zweiten PR den User fragen).
Kein eigenes Schema-Tool: Die Fehler lehren den Rest in einer Runde.

### 9.7 Wiki-Check (Plan 5)

**Zweck.** Wikis werden regelmäßig geprüft, auch nach Änderungen direkt in Forgejo (die prüft sonst niemand), ohne
Abhängigkeit von einem bestimmten Agenten. Muster wie die Drift-Erkennung (§11): Prüfung im Hintergrund, eine Notice
an jeder Antwort der Quelle, bis der Zustand wieder sauber ist.

**Lauf.** Sieht `refresh()` (§9.1) einen HEAD ohne Ergebnis, startet es einen Hintergrund-Task (nur nach `start()`,
wie die Embedding-Füllung): `validate_repo` (§10.4) über das ganze Wiki im Lese-Spiegel, ohne `changed_since`, in
einem Worker-Thread. Kein Aufruf wartet darauf, und es gibt keinen Timer: Der Spiegel ändert sich nur bei Nutzung,
und ein Lauf ist billig. Gemessen (2026-10-12): Facts-Wiki mit 74 Seiten 41 ms; dasselbe Wiki vervielfacht auf 740
Seiten 0,2 s, auf 3.700 Seiten 0,94 s. Das wächst linear und liegt beim 1,2- bis 2,5-fachen dessen, was `refresh()`
pro HEAD ohnehin für Seiten und Index braucht.
- **Lock.** Der Task hält den Lock des Spiegels (denselben wie der Sync) für die ganze Prüfung und liest den HEAD
  unter diesem Lock: Kein Sync setzt den Arbeitsbaum mitten in der Prüfung um, das Ergebnis gehört genau zu diesem
  HEAD. Search, read und list berühren den Lock nicht, solange ihr Spiegel nicht fällig ist. Warten können nur ein
  fälliger Sync (bei `pull_ttl` 300 s erst Minuten nach dem Lauf, mit `pull_ttl = 0` jeder Aufruf) und `invalidate()`
  rund um einen Schreibvorgang (davor, wenn der Spiegel auf einem anderen Commit als `origin/<branch>` steht, danach bei
  `direct_write`), höchstens einen Lauf lang und nur direkt nach einem neuen HEAD. Ein Lauf, der auf den Lock wartet
  (ein Sync läuft), prüft danach den dann aktuellen HEAD.
- **Ergebnis pro HEAD.** Eine Antwort trägt die Notice nur, wenn das Ergebnis zu ihrem eigenen HEAD gehört (dem
  Commit in `meta.commit`). Bis der Lauf für einen neuen HEAD fertig ist, trägt keine Antwort die Notice: Nach einer
  Korrektur meldete sonst die nächste Antwort noch die alten Fehler. Hinweise (`FRESH`) gelten zum Zeitpunkt des
  Laufs: Ohne neuen Commit bleiben die Hinweise des letzten Laufs.
- **Nur der Lese-Spiegel.** Der Schreib-Klon (§9.6) liefert kein Ergebnis: Sein Lauf vor dem Push prüft nur geänderte
  und verlinkende Seiten, und nach einem `direct_write` ist der Spiegel ohnehin sofort fällig, der nächste
  Lesezugriff holt den neuen Commit und stößt den Lauf an. Ein `pr_only`-Branch ändert `<branch>` erst mit dem
  Merge.
- `stop()` bricht einen laufenden Task ab (der Thread liest zu Ende, sein Ergebnis wird verworfen).

**Notice `wiki_issues`** an jeder Antwort von `<wiki>_search`, `_read` und `_list`, deren HEAD ein Ergebnis mit
Fehlern hat; nicht an `<wiki>_check` selbst und nicht an Write-Tools. Reine Warnungen und Hinweise lösen keine Notice
aus (im Facts-Wiki sind 16 `KEYS`-Warnungen gewollt). Text: `<E> errors and <W> warnings in this wiki (background
check, not caused by this call): list them with <wiki>_check; fix them with <wiki>_propose if you have it, otherwise
tell the user` (bzw. `<wiki>_write`; ohne Write-Modus nur `tell the user`: Auch ein Client ohne Schreibrecht sieht die
Notice). Das Call-Log führt den Code in `warnings` (§12).

**Wenn die Prüfung nicht laufen kann:**
- Ungültige `wiki-schema.toml` (TOML, Modell, JSON Schema, Symlink): Notice `wiki_issues` mit `the wiki check could
  not run: <Grund> (only a human may change wiki-schema.toml); not caused by this call`, der Grund ohne absolute
  Server-Pfade (wie bei den Write-Tools). Write-Tools lehnen dann ohnehin jedes Schreiben ab.
- Keine `wiki-schema.toml`: Das Wiki nutzt keinen Validator. Keine Notice, `<wiki>_check` antwortet „nothing to
  check“. Ein Wiki mit `mode` kann dann nicht schreiben; das sagt das Write-Tool beim Aufruf.
- Jede andere Ausnahme: Server-Log mit Stacktrace, Notice mit generischem Grund (`unexpected error, see the server
  log`), kein neuer Lauf bis zum nächsten HEAD (sonst liefe er bei jedem Aufruf erneut in denselben Fehler).

**Tool `<wiki>_check()`** (Scope `<wiki>:read`, keine Parameter): holt wie `_read` den aktuellen Stand
(`refresh()`), wartet auf den Lauf für dessen HEAD (startet ihn, falls keiner läuft; ein Abbruch des Aufrufs bricht
den Lauf nicht ab) und liefert ein Item. `content`: Kopfzeile `Wiki check at <commit>: <E> errors, <W> warnings,
<H> hints.`, danach eine Zeile pro Issue im Format der Write-Tools (§9.6, Fehler; ohne „(not in your change)“),
Fehler zuerst, dann Warnungen, dann Hinweise, höchstens 50 Funde und „… and N more“ (sind die Fehler behoben,
zeigt der nächste Aufruf den Rest). `meta`: `commit`, `errors`, `warnings`, `hints`. Kann die Prüfung nicht laufen,
ein `SourceError` mit dem Grund (ohne Schema: „nothing to check“ als normale Antwort). Die Beschreibung sagt: Funde
mit `<wiki>_propose` bzw. `<wiki>_write` beheben (im Facts-Wiki wie immer per PR), sonst dem User nennen. Wer die
vollständige Liste als JSON braucht, nimmt `kp validate <spiegel> --format json`.

**`kp smoke`** wartet nach der Suche auf den Lauf für den HEAD (ohne `start()`, im eigenen Prozess). Fehler ergeben
eine Warnung (`check: <E> errors, <W> warnings; list them with <wiki>_check`), eine nicht lauffähige Prüfung
`check could not run: <Grund>`, also Exit 2. Einen festen Termin bekommt man über einen Cron auf `kp smoke` im
Container, mit eigenem Datenordner (`KP_DATA_DIR=/data/smoke kp smoke`, ein zusätzlicher Klon pro Wiki); dafür gibt
es keinen eigenen Code. Grund: Die Locks gelten nur pro Prozess. Ein Smoke auf dem Spiegel des Servers macht dort
`fetch` und `reset --hard` (gemessen im Abschluss-Review): Überlappende Syncs scheitern (`cannot lock ref`, der Server
meldet dann bis zum nächsten Pull `sync_failed`), und ein Reset zwischen Sync und Lauf des Servers legt die Funde
eines anderen Commits unter dem HEAD des Servers ab. Beides ist selten und heilt mit dem nächsten Pull des Servers.

### 9.8 Historie (Plan 13)

`<wiki>_read(path, at)` liefert eine Seite, wie sie zu einem Datum oder Commit war (Warnung `historical`), und
`<wiki>_history(path, text, since, until, limit)` die Änderungen einer Seite oder die Commits, die einen Text
hinzufügten oder entfernten, neueste zuerst auf der ersten Elternlinie mit Diff, Autor, `Client` und Paging über
`until`. Beides liest nur die Git-Objekte des Spiegels; Einzelheiten, Grenzen und Entscheidungen stehen in
`docs/superpowers/specs/2026-11-12-wiki-history-design.md`.

## 10. Wiki-Format v2 und Validator

### 10.1 Seitenformat
```markdown
---
type: plant
updated: 2026-06-03
status: stable          # draft | stable, Default stable
tags: [garten, staude]
---
# Lavendel

**Purpose:** Pflege- und Standortinfos für Lavendel.

## Facts
- **Lateinisch**: Lavandula angustifolia
- **Lage**: sonnig
```
Pflicht: `type`, `updated`. Titel = das eine H1. Fakten als `- **Key**: Value`.
Relative Markdown-Links, `README.md` als Index pro Ordner (Spine-Wikis: kurze `README.md` plus
`INDEX.md` mit dem vollen Baum an der Wurzel), Dateinamen kebab-case ASCII.
`SCHEMA.md` bleibt die menschenlesbare Doku und verweist auf `wiki-schema.toml`.

### 10.2 `wiki-schema.toml` (Repo-Root)
```toml
base   = 1                                  # Basis-Regeln, versioniert im Validator
ignore = ["skill/**", "**/_*.md", "SCHEMA.md"]  # **/_*.md trifft auch _template.md
max_age_days = 365
anchors = "forgejo"                         # Anker wie die Forge sie bildet: "forgejo" (Vorgabe) oder "gitlab"
# managed_by = "spine"                      # die Pipeline (Spine) schreibt dieses Wiki

[frontmatter]                               # JSON Schema (Draft 2020-12), in TOML geschrieben
type = "object"
required = ["type", "updated"]
additionalProperties = false                # unbekannte Felder → als Warnung gemeldet
[frontmatter.properties]
type    = { enum = ["fact", "recipe", "plant"] }
updated = { type = "string", format = "date" }
status  = { enum = ["draft", "stable"] }
tags    = { type = "array", items = { type = "string" } }

[types.fact]                                # Default-Typ; Homelab-Seiten sind Tabellen
paths    = ["**"]

[types.recipe]
paths    = ["kitchen/**"]
sections = ["Zutaten", "Zubereitung"]
max_age_days = 3650                         # Rezepte veralten nicht

[types.plant]
paths    = ["garden/**"]
sections = ["Facts"]
keys     = ["Lateinisch", "Lage"]
max_age_days = 730
```
Der Typ folgt dem spezifischsten passenden Glob (meiste feste Zeichen, dann der längere Glob, dann
der Typname). Abschnittsnamen werden tolerant verglichen (Groß-/Kleinschreibung, abschließender
Doppelpunkt, abschließende Klammer wie in `Zutaten (3 Personen):`). Steht im Front Matter ein
`type`, muss er zum Glob-Typ passen. Jede `README.md` und jede `INDEX.md` ist eine Indexseite: Für
sie gelten nur `TITLE`, `LINK` und `PLACEHOLDER`, und nur sie zählen als Linkquelle für `INDEX`.
`skip_rules = ["PLACEHOLDER"]` in `[types.<typ>]` meldet diese Codes für Seiten des Typs nicht (Spine:
Chats zitieren `<…>` wörtlich); ein unbekannter Code ist ein Fehler beim Laden. Indexseiten haben keinen
Typ, für sie greift `skip_rules` nie.

**Front Matter per JSON Schema:** `[frontmatter]` ist Standard-JSON-Schema; ein Typ kann ein
eigenes Fragment `[types.<typ>.frontmatter]` mitbringen, das per `allOf` dazukommt und die Basis
nur verschärfen kann (mit `additionalProperties = false` gehört ein neues Feld in die Basis).
Abgelehnt werden `$ref`, `$dynamicRef` und `$recursiveRef` in `[frontmatter]` und den Typ-Fragmenten
sowie eine
`wiki-schema.toml`, die ein Symlink ist: Der Validator liest nichts außerhalb des Klons und
nichts aus dem Netz. Geprüft wird
mit `jsonschema` und `iter_errors`, also alle Fehler auf einmal (wichtig für Write-Tools: ein
Agent korrigiert alles in einer Runde). Das Schema lässt sich Agents vor dem Schreiben als JSON
mitgeben. Der YAML-Loader wandelt Datumsangaben nicht automatisch um, sonst wäre
`updated: 2026-06-03` ein Datumsobjekt statt eines Strings.

### 10.3 Regeln (base 1)
| Code | Prüfung | Schwere |
|---|---|---|
| `FM` | Front Matter fehlt/unparsebar oder verletzt das JSON Schema (je Verstoß ein Issue) | Fehler |
| `FM_UNKNOWN` | unbekanntes Feld laut `additionalProperties` (fängt Tippfehler) | Warnung |
| `TITLE` | nicht genau ein H1 am Anfang | Fehler |
| `SECTION` | Pflichtabschnitt fehlt / ist leer | Fehler / Warnung |
| `KEYS` | erwarteter Fakten-Key fehlt | Warnung |
| `LINK` | relatives Linkziel (exakte Schreibweise) oder Anker fehlt (Hinweis auf neuen Pfad per §9.5) | Fehler |
| `INDEX` | Seite ist von keiner `README.md` und keiner `INDEX.md` verlinkt | Warnung |
| `FRESH` | `updated` älter als `max_age_days` | Hinweis |
| `NAME` | Dateiname nicht kebab-case ASCII | Warnung |
| `PLACEHOLDER` | Template-Reste wie `<…>`, `YYYY-MM-DD`, `TODO` (außerhalb von Code) | Warnung |

Ein Issue enthält Code, Schwere, Pfad, Zeile, Meldung, Fix-Hinweis. `LINK`: Ziele werden
URL-dekodiert und relativ zur Seite aufgelöst (`/x.md` vom Repo-Root); ein Ziel außerhalb des Repos ist
ein Fehler; Schemata (`https:`, `mailto:` …) und `//host/…` werden übersprungen; Links in ignorierte
Dateien werden geprüft. Anker werden nur in `.md`-Zielen geprüft und aus dem Rohtext der Überschrift
so gebildet wie bei Forgejo (Buchstaben, Ziffern und `_` in Kleinschreibung, jede andere Folge wird ein
`-`; Wiederholungen `-1`, `-2`; eine Überschrift mit Link weicht ab, weil Forgejo nur den Linktext nimmt), mit
`anchors = "gitlab"` wie bei GitLab (Kleinschreibung, alles außer Buchstaben, Ziffern, `_`, `-` und Leerzeichen
entfällt, dann jedes Leerzeichen ein `-`, ohne `-`-Folgen zusammenzufassen). `PLACEHOLDER` übergeht
Autolinks, Kommentare,
schließende und gängige Inline-HTML-Tags (`<br>`, `<details>` …), Vergleiche, Pfeile und Linkziele in
spitzen Klammern.

### 10.4 Aufruf
`kp validate <repo> [--changed-since <sha>] [--format md|json]`
Mit `--changed-since` prüft er geänderte Seiten plus alle Seiten, die auf sie verlinken
(die Auswahl vergleicht `<sha>` mit HEAD, Änderungen im Arbeitsbaum zählen dafür nicht; geprüft
wird der Arbeitsbaum; Umbenennungen zählen als alter und neuer
Pfad; eine geänderte `wiki-schema.toml` prüft alle Seiten). Das braucht `.git` im angegebenen Ordner;
Revisionen mit führendem `-` werden abgelehnt, git läuft isoliert und sucht nicht oberhalb des Ordners.
Bekannte Lücke: Wer einen Eintrag aus einer `README.md` entfernt, bekommt die `INDEX`-Warnung der
betroffenen Seite nur im vollen Lauf; ebenso einen Link auf einen ganz gelöschten Ordner.
Exit-Code 1 bei Fehlern, bei fehlender oder ungültiger `wiki-schema.toml` und wenn `--changed-since`
nicht nutzbar ist, sonst 0 (Aufruffehler: 2). Dieselbe Funktion nutzen die Write-Tools (Plan 4, §9.6:
nach dem lokalen Commit mit `changed_since=<origin/<branch>>`, Issues als Liste an den Agent), der Wiki-Check
(Plan 5, §9.7: das ganze Wiki pro neuem HEAD im Hintergrund, Notice, `<wiki>_check`, `kp smoke`; er ersetzt den
früher geplanten Maintenance-Report) und später die Forgejo Action.

### 10.5 Migration
`scripts/migrate_wiki_v2.py` läuft einmal lokal (Trockenlauf, dann `--apply`): `Last updated`-Zeile
→ Front Matter, Typ aus dem Pfad, Dateinamen normalisieren (ä → ae, `_` → `-`) inkl.
Link-Anpassung, danach Validator als Report. Seiten ohne gültiges Datum bekommen das letzte
Commit-Datum und `status: draft`. Vorhandenes Front Matter bleibt unverändert (Umbenennung und
Link-Anpassung gelten auch für diese Seiten), die Templates bekommen
`updated: YYYY-MM-DD`, `skill/**` bleibt unberührt. Vor jeder Änderung bricht das Skript ab bei
schmutzigem Arbeitsbaum, vorhandenem Branch oder Namenskollision; alte Dateinamen, die es nicht
umschreiben kann (Referenz-Links, HTML), meldet es als `check`. Ergebnis ist ein Branch
`migrate-wiki-v2` mit **einem** Commit für **einen** PR (das Skript pusht nie, Exit 0 auch bei
Validator-Fehlern: sie sind die Review-Liste); weitere unfertige Ecken markierst du im Review als
`draft`. Danach versteht der Validator nur v2. **Erledigt am 2026-10-07** (Facts-Wiki-PR #2,
Merge-Commit `f016da4`); Skript und `facts-wiki-schema.toml` sind danach gelöscht und liegen nur
noch in der git-Historie (zuletzt in `8ca236f`).

## 11. Drift-Erkennung

- Pro Quelle mit Upstream-Vertrag eine eingecheckte `contract.lock.json` (neben dem Adapter): `server_version`
  und nur die **genutzten** Upstream-Tools (`used_by`), bei Hindsight (MCP) mit `description`, `input_schema`,
  `output_schema` und `annotations`, bei LightRAG (REST, Plan 6) die genutzten Operationen aus `/openapi.json`
  mit Request- und Response-Schema (§8a); im Lock stehen beide unter `tools`. Es gibt keinen Hash: Verglichen
  wird pro Eintrag das kanonische JSON (`drift.py` `_canon`, `compare`).
- Nur genutzte Tools zählen als `missing` (fehlt upstream) oder `changed` (weicht vom Lock ab; ein
  genutztes Tool, das im Lock fehlt, ist `changed`). Neue Upstream-Tools, Änderungen an ungenutzten
  Tools und eine neue Server-Version bleiben unbeachtet; die Version steht nur als Info im Report
  von `kp upstream diff`.
- Prüfung beim Start und danach alle `drift_check_interval` (Default `1h`) im Hintergrund (Task aus
  `Source.start`, im Lifespan; die Schleife liegt ab Plan 6 in `core/drift.py` und dient beiden Quellen); kein Call wartet darauf. Nach einem Fehlschlag (z. B. Upstream nicht
  erreichbar) folgt der nächste Versuch nach höchstens 60 s (`RETRY_AFTER_FAILURE`).
- **Genutztes Tool fehlt oder geändert:** jeder Envelope der Quelle trägt die Notice
  `upstream_drift`: `Upstream tools changed (<tools>): facade update due – kp upstream diff
  <quelle>`. Es wird nichts ausgeblendet: die Facade-Tools bleiben gelistet; ruft jemand ein Tool,
  dessen Upstream-Tool fehlt, scheitert der Aufruf mit dem üblichen `SourceError` des
  Upstream-Aufrufs. Log: fehlt → `error`, geändert → `warning`, kein Lock → `warning`.
- **Unbrauchbarer Lock** (unlesbar oder ohne `tools`-Objekt): `load_lock` wirft `ConfigError`. Kein
  Sonderfall: die Drift-Schleife loggt „drift check failed“ und versucht es wie nach jedem
  Fehlschlag erneut; `kp upstream diff` bricht mit `config error` ab (Exit 1).
- `kp upstream diff <quelle>` erzeugt einen Markdown-Report (Text-Diff der Tool-Definitionen,
  betroffene Facade-Tools, Adapter-Verzeichnis) als Arbeitsauftrag für eine AI. Ohne Lock zeigt
  er den vollständigen Vertrag der genutzten Tools (Exit 2). `kp upstream accept <quelle>`
  schreibt den Lock neu (atomar, `drift.py` `pin`): `server_version` und nur die genutzten Tools.
  Ein bewusstes Upgrade ist damit ein sichtbarer Commit.
- `accept` schreibt in das Paketverzeichnis; im Image ist es read-only (site-packages), dort schlägt
  `accept` fehl (Exit 1). `accept` ist eine Repo-Aktion, danach neu bauen.
- LightRAG ab Plan 6 (drei Operationen aus `/openapi.json`, §8a). Später gleich für Radar.

## 11a. `memory_search_all` (Plan 8)

**Zweck.** Einstieg, wenn nicht erkennbar ist, welche Quelle eine Frage beantworten kann („was weiß ich über X?“): eine
Suche über alle Quellen, alle Treffer gemeinsam gerankt, jeder mit Quelle, Trust und Datum. Ziel ist Sichtbarkeit,
nicht Stimmigkeit: Ein veraltetes Wiki neben einer neueren Hindsight-Erinnerung fällt dem Agenten auf. Passt eine Frage
erkennbar zum `purpose` einer Quelle (die Bücher des Users → LightRAG, ausdrücklich Hindsight oder das
Langzeitgedächtnis, ein harter aktueller Fakt → Facts-Wiki), geht der Agent direkt zu deren Tools (Entscheidung des
Users). Kein Router (§2): Die Tools pro Quelle bleiben auch zum Nachbohren. Mit dem User entworfen am 2026-10-13
(Auslöser: die dritte Quelle LightRAG; Skizze vom 2026-10-12 in §3).

**Config.** Optionale Sektion `[search_all]`; ohne sie gibt es weder das Tool noch den Scope, und nichts ändert sich.
```toml
[search_all]
purpose = """When it is unclear which source knows the answer: one search across all memory sources \
you may read, hits reranked together, each with source, trust and date. If a question clearly fits \
one source's purpose (the user's books, explicitly long-term memory, a hard current fact), use that \
source's tools directly. Follow up on hits with the source tools."""
timeout        = "20s"   # pro Quelle (Default); mit langsamem Reranker erhöhen, Hindsight und LightRAG reranken intern
rerank_timeout = "15s"   # gemeinsamer Rerank (Default); ~64 Texte statt 20 wie bei der Wiki-Suche
rerank_texts   = 64      # höchstens so viele Texte pro Rerank (Default 64, 1–256); für einen langsamen Reranker senken
# source_min_score = 0.1 # optional, Float ohne Grenzen (die Skala hängt vom Reranker ab); ohne Eintrag reine Punktzahl-Reihenfolge
#                        # mit: jede antwortende Quelle zeigt ihren besten Treffer, wenn er mindestens so viel erreicht (Ablauf 3);
#                        # 0.1 passt zu bge-reranker-v2-m3 über vLLM/LiteLLM (Werte 0–1)
```
- `purpose` ist handgepflegt wie bei den Quellen (§6): erster Absatz der Tool-Beschreibung und eine Zeile in den
  Server-`instructions` (`- memory_search_all (all sources you may read): <purpose>`). Der `purpose` von Hindsight sagt
  dazu „For Hindsight alone, start with hindsight_explore“ (Config und Beispiel-Config, kein Code; §6).
- `[search_all]` braucht `[semantic]` (sonst `ConfigError` `[search_all] needs [semantic] (the common reranker)`):
  Ohne Reranker wäre das Tool nur eine Aneinanderreihung von Treffern.
- Keine Quelle darf `memory` heißen (sonst `ConfigError`): Tool `memory_search_all` und Scope `memory:read` wären
  nicht mehr eindeutig.

**Tool.** `memory_search_all(query, limit=10, max_trust=4)`: `query` mindestens 3 Zeichen (LightRAG lehnt kürzere ab;
so entsteht dort keine Warnung), `limit` 1–30, `max_trust` Rang 1–5. Der Default 4 lässt `external` weg (Websuche und
Radar nur auf ausdrücklichen Wunsch, Entscheidung vom 2026-10-05; heute gibt es keine externe Quelle). Scope
`memory:read`. `Capability.timeout` = `timeout` + `rerank_timeout` + 5 s (mit den Defaults 40 s); länger ist kein
Fehler, Clients mit `wait` bekommen einen Abholschein (§7). Die Tool-Beschreibung ist für alle Clients gleich und nennt
deshalb keine Quellen; sie erklärt die drei Datumsschlüssel, `score` und `synthesized`.

**Rechte.** Kein Client sieht über `memory_search_all` etwas, das er über die Tools der Quellen nicht sehen dürfte,
auch nicht, welche Quellen es gibt.
- Das Tool sieht nur ein Client mit `memory:read` (ausdrücklich wie jeder Scope, §7). Der Scope wird angeboten, sobald
  `[search_all]` gesetzt ist; die strenge Startprüfung kennt ihn damit.
- Gefragt werden pro Aufruf nur Quellen, die (a) `Searchable` implementieren (unten), (b) für die der Client
  `<quelle>:read` hat und (c) deren Trust-Rang höchstens `max_trust` ist. Den Client liefert `core.auth.CLIENT` (§7),
  seine Scopes `ClientRegistry.scopes_for`. Ohne Identität (stdio) lehnt das Tool ab (`SourceError` `memory_search_all
  needs a client identity`).
- Treffer, Warnungen und Server-Log nennen nur Quellen aus dieser Menge; eine Quelle ohne Leserecht erscheint nirgends,
  auch nicht als „übersprungen“. Ist die Menge leer: `SourceError` `no sources to search (check max_trust and this
  client's scopes)`.

**Was jede Quelle beisteuert.** Optionales Protokoll `Searchable` (`name`, `trust`, `async search_hits(query) ->
Envelope`) in `core/search_all.py`, wie `HasContract` in `core/drift.py`: eine begrenzte Liste von Kandidaten mit
ungekürztem Text in der Reihenfolge der Quelle, mit ihren eigenen Warnungen (`sync_failed`, `upstream_drift`,
`semantic_unavailable`, `wiki_issues`) und `stale` wie bei ihren Tools. Jede Quelle nutzt dafür ihre eigenen Helfer;
keine importiert eine andere (§4).

| Quelle | Aufruf | Kandidaten | Datum |
|---|---|---|---|
| Wiki | `hybrid_search(query, 10, …)` wie `<wiki>_search`, mit eigenem Rerank | bester Abschnitt je Seite, als Inhalt der ganze Abschnitt statt des Ausschnitts; `meta` und URL wie `<wiki>_search`, Drafts herabgestuft | `updated` (zuletzt geprüft) |
| Hindsight | `recall(query, budget="mid", max_tokens=2000)` | Erinnerungen, Abbildung wie `hindsight_recall` (gemessen: `mid` mit 4.096 Tokens 31 Treffer in ~2 s) | `date` (Ereignis oder Erwähnung), `until` (Ende des Zeitraums), `mentioned` (Erwähnung, wo `date` das Ereignis zeigt; Plan 12) |
| LightRAG | `POST /query/data` mit `mode="mix"` und dem Budget `max_tokens` der Config (8.000) wie `<name>_search`, samt dessen Zeichensicherung | Entitäten und Beziehungen (`synthesized`), Textstellen | `indexed` an Entitäten und Beziehungen (eingespielt); Textstellen ohne Datum |

- Die Daten bleiben unter ihren eigenen Schlüsseln: Ein gemeinsames `date` würde den Unterschied verwischen, den der
  Agent zum Abwägen braucht.
- LightRAG im Modus `mix` (Entscheidung des Users): Bei Büchern beantwortet eine Entitätsbeschreibung eine
  Überblicksfrage meist besser als ein Prosa-Abschnitt, und `indexed` kommt mit. Preis: ein LLM-Aufruf pro Frage (~3 s,
  LightRAGs LLM-Warteschlange), auch für Fragen ohne Bezug zu den Büchern, und die Query geht an LightRAGs LLM (§16.20).
  Ein kleineres Budget statt der Kürzung im Proxy geht nicht: Unter ~5.000 Tokens liefert LightRAG keine Textstellen
  mehr (§8a). Der Modus ist eine Konstante der Quelle; ein Config-Feld ginge ohne Bruch.

**Ablauf** (`core/search_all.py`):
1. **Fan-out.** Pro Quelle ein Task; nach `timeout` werden die übrigen abgebrochen, ohne auf ihr Aufräumen zu warten
   (Hindsights Session-Abbau kann nach einem Abbruch noch laufen, §8); wird der Aufrufer selbst abgebrochen (Client
   trennt, der Job-Store schließt beim Herunterfahren), bricht der Fan-out ebenfalls jeden Task ab und holt dessen späte
   Exception ab (kein „Task exception was never retrieved“ im Log). Eine fehlende Quelle wird eine Warnung mit ihrem
   Namen vorneweg: `source_timeout` (`stories: no answer within 20 s`) oder `source_failed` (der Text des
   `SourceError`, laut Vertrag für Clients bestimmt; jede andere Exception als `<name>: failed`, Details ins Log). Dazu
   zählt eine Quelle, deren Treffer sich nicht umwandeln lassen (die Umwandlung gehört zu ihrem Task): Sie liefert weder
   Treffer noch Warnungen noch `stale`, die anderen antworten normal. Die Warnungen der Quellen gehen mit Präfix durch
   (`stories: …`); `stale`, sobald eine Quelle stale ist.
2. **Fenster.** Jeder Kandidatentext wird in Fenster zerlegt, sodass Titel (als Kontext vorangestellt, höchstens 100
   Zeichen und höchstens ein Viertel von `rerank_max_chars`) plus Fenster höchstens `rerank_max_chars` (`[semantic]`,
   heute 1.000, mindestens 20) lang sind, geschnitten möglichst an einer Wortgrenze. Ein Treffer ohne Titel und ohne Text
   entfällt (mancher Reranker lehnt ein leeres Dokument ab); mit Titel, aber ohne Text, nimmt er mit dem Titel teil. Höchstens `rerank_texts` Texte: Sind es mehr, verlieren zuerst die längsten Kandidaten Fenster (welche, steht
   unten); reicht es nicht einmal für ein Fenster pro Kandidat, kommen die Kandidaten in der Reihenfolge des Fallbacks
   (Schritt 4) dran, der Rest entfällt. Welche Fenster ein Kandidat behält (Inbetriebnahme 2026-10-14: bei 60–80
   Kandidaten gegen 64 Texte bleibt meist ein Fenster je Treffer, und das erste verlor einem langen Wiki-Abschnitt seine
   relevante Zeile): Hat er mehr Fenster, als ihm bleiben, behält er die mit den meisten Query-Wörtern. Query-Wörter sind
   die verschiedenen kleingeschriebenen Wörter der Query mit mindestens 4 Zeichen; ein Fenster hat jedes, das in
   seinem kleingeschriebenen Text als Teilstring vorkommt (trifft deutsche Komposita, „Sauerteigansatz“). Ein Wort
   zählt so viele Punkte, wie der Treffer Fenster ohne dieses Wort hat: Je seltener es in den Fenstern steht, desto
   mehr zählt es, und eines in jedem Fenster zählt nichts („Port“ steht in den meisten Fenstern von `homelab/ports.md`,
   „LiteLLM“ nur in einem, und das ist das gesuchte). Bei Gleichstand gewinnt das frühere Fenster, und enthält keines
   ein Query-Wort, bleiben die ersten wie bisher. Kein weiterer Dienstaufruf: Eine Wahl über Embeddings kostete ~230 ms je 1.000-Zeichen-Fenster auf dem TEI (64 Fenster
   15 s) und wurde verworfen.
3. **Rerank.** Ein Aufruf des `[semantic]`-Rerankers mit der Query (auf `rerank_max_chars` gekürzt) und allen Fenstern,
   unter `rerank_timeout`. Die Punktzahl eines Kandidaten ist die seines besten Fensters; gezeigt wird dieses Fenster
   (mit `…` an den Schnitten). Sortierung nach Punktzahl, dann `limit`. `meta.score` (zwei Nachkommastellen) zeigt dem
   Agenten, wo die Relevanz abbricht (die Wiki-Suche füllt `limit` auch mit Treffern ohne Bezug); eine Schwelle auf die
   Ergebnisse gibt es nicht. Optional `source_min_score` (Entscheidung des Users 2026-10-14 nach der Inbetriebnahme:
   Hindsights viele kurze Aussagen füllten in jeder Probe alle zehn Plätze, der kuratierte Wiki-Fakt kam nie vor): Jede
   Quelle, die mit Treffern geantwortet hat, aber keinen unter den `limit` Ergebnissen hat, bekommt ihren besten Treffer
   ins Ergebnis, wenn seine Punktzahl mindestens `source_min_score` beträgt. Er ersetzt das niedrigste Ergebnis einer
   Quelle mit mindestens zwei Ergebnissen (Quellen nach Trust-Rang); ist kein solches mehr übrig, gilt das `limit`, und
   die Garantie endet. Danach nach Punktzahl sortiert. Ohne Eintrag bleibt es bei der reinen Punktzahl-Reihenfolge. Keine
   Grenzen für den Wert: Die Skalen unterscheiden sich (vLLM/LiteLLM mit bge-reranker-v2-m3: 0–1, Relevantes 0,14–0,98,
   Fremdes 0,00–0,02; llama-server kann Rohwerte bis ins Negative liefern).
4. **Fallback.** Scheitert der Rerank oder läuft `rerank_timeout` ab: abwechselnd je Quelle, die Quellen nach Trust-Rang
   (Rang 1 zuerst, bei gleichem Rang in Config-Reihenfolge), jede in ihrer eigenen Reihenfolge; jeder Treffer mit seinem
   besten Fenster nach Query-Wörtern (Schritt 2; ohne Query-Wort das erste), ohne `score`, dazu die Warnung
   `semantic_unavailable`. `source_min_score` greift hier nicht: Der Fallback wechselt ohnehin zwischen den Quellen.

Schlimmster Fall: `timeout` + `rerank_timeout`.

**Ergebnis.** Ein Envelope mit `source` `memory_search_all` und `trust` `None` („gemischt“, §5): Jedes Item trägt den
wirksamen Trust seiner Quelle (herabgestuft mit `trust_reason`, z. B. Draft-Seiten), `meta.source` und `meta.score`. Im
Textblock steht der Kopf ohne Trust, jedes Item mit Quelle, Datum, Score und Trust:
```
<source name="memory_search_all" as_of="2026-10-13T12:00:00+00:00">
<item ref="homelab/ports.md" title="Ports used on myhost" url="…" source="facts_wiki" type="fact" updated="2026-09-03" section="Assigned Ports" commit="d75caf397f" score="0.91" trust="curated">
…
</item>
```
Scheitern alle Quellen: keine Treffer, nur Warnungen (`(no results)`), kein Fehler. Das Call-Log bleibt, wie es ist
(§12).

**Verdrahtung.** `SemanticConfig` und `TeiClient` (TEI-Embeddings, Rerank gegen einen Cohere/Jina-Server: llama-server
oder LiteLLM/vLLM, optional mit `rerank_model`) ziehen aus `sources/wiki/` nach
`core/semantic.py` um (reiner Umzug); die Wiki behält Embedding-Cache, Vektoren und `hybrid_search` und importiert den
Client aus dem Core. Neu ist dort nur `semantic_client(section)`: der Client samt Rerank-Key aus der rohen Sektion,
genutzt von jeder Wiki und von `memory_search_all` (jeder Nutzer hat seinen eigenen Client, eigene Verbindungen, eigene
Slots). `core/search_all.py` liefert aus Config und Quellen ein `SearchAll` (`build_search_all`, ohne `[search_all]`
keines) mit eigenem Client. `kp serve` gibt es an `build_server`: Der registriert das Tool, nimmt den
`purpose` in die `instructions` und schließt den Client im Lifespan; die Startprüfung der Scopes bekommt `memory:read`
dazu. `SearchAll` ist keine Quelle (kein eigener Trust, kein Smoke).

**Reranker-Last und Messung.** Geschätzt ~55–60 Texte pro Aufruf (Wiki ~10–15, Hindsight ~15, LightRAG ~28, davon die
zwei Textstellen ~12), also zwei Batches; die Wiki-Suche rerankt 20 Texte in 0,2–1 s insgesamt (Call-Log 2026-10-13).
Hindsight, LightRAG (mit Reranker) und die Wiki reranken intern über denselben llama-server auf einer GPU, die Anfragen
seriell abarbeitet; das Fan-out stößt sie gleichzeitig an. Knöpfe für einen langsamen Reranker: `rerank_max_chars`
(`[semantic]`), `rerank_texts`, `timeout`, `rerank_timeout`. Pro Aufruf eine Info-Zeile im Server-Log: Zeit und
Trefferzahl je gefragter Quelle (oder `timeout`/`failed`), Zahl und Dauer der Rerank-Texte; ohne Query und Inhalte.
Die Live-Probe (Plan 8, Task 7, 2026-10-14) hat die Defaults bestätigt (sie bleiben) und statt einer `score`-Schwelle
`source_min_score` und die Fensterwahl nach Query-Wörtern gebracht (Ablauf 2 und 3); mehr als 40 s sind für den User in
Ordnung, wenn die Treffer dadurch besser werden.

**Bewusst nicht in v1.**
- Anreicherung (zu Treffern einer Quelle passende Treffer der anderen, z. B. Wiki-Fakt plus Vorgeschichte aus
  Hindsight): bräuchte eine zweite Runde Abfragen und mehr Reranker-Last; die gemischte Liste stellt beides schon
  nebeneinander, wenn beides zur Frage passt. Auslöser: Das Call-Log zeigt, dass Agenten nach `memory_search_all` oft
  zum selben Thema nachfragen.
- Eine `score`-Schwelle auf die Ergebnisse (die Live-Probe 2026-10-14 brachte stattdessen `source_min_score`, Ablauf 3), ein `mode` pro LightRAG-Instanz, eine eigene Zeile in `kp smoke`
  (Quellen und Reranker prüft der Smoke schon), `hindsight_explore` im Fan-out (ein `reflect` wäre zu langsam), eine
  Wasserfall-Kaskade nach Trust (§3).

## 12. Observability

Eine Middleware in `interfaces/mcp/server.py` (`on_call_tool`) übergibt pro Call einen Eintrag
an `core/observability.py`, der eine JSONL-Zeile schreibt nach `$KP_DATA_DIR/logs/calls.jsonl`
(Rechte 0600, Rotation nach Größe). Felder: `ts` (UTC, ISO, Millisekunden), `client` (Client-Name),
`tool`, `args` (inkl. Query), `outcome` (`ok`, `error` oder `cancelled`), `ms`. Bei `ok` zusätzlich
`items` (Trefferzahl), `warnings` (Liste der Notice-Codes) und `stale`; bei `error`/`cancelled`
`error` (Klasse der eigentlichen Ursache, z. B. `SourceError`, nicht `ToolError`). Keine
Ergebnis-Inhalte. Rotation ab 10 MB (`max_bytes`), es bleiben 3 alte Dateien
(`calls.jsonl.1` … `.3`, `keep`). Ein defektes Call-Log bricht keinen Aufruf (Warnung im Log).
Strings in `args` (Werte und Schlüssel) über 200 Zeichen werden auf 200 gekürzt (mit Angabe der Restlänge),
auch in Listen und Objekten: Write-Tools tragen ganze Seiten in ihren Argumenten (Plan 4).
Ein Aufruf mit Abholschein hat `outcome: "pending"` und `job`; das Ende des Jobs schreibt eine
eigene Zeile (`job`, `outcome`, `ms`, ggf. `error` und `items`; siehe
`2026-10-06-slow-tool-tickets-design.md` §6).

## 13. CLI und Smoke-Test

| Befehl | Zweck |
|---|---|
| `kp serve` | Server starten |
| `kp smoke` | pro Quelle die `smoke_query`: erreichbar, Auth ok, Vertrag ok, Ergebnis ohne Fehler, Latenz; dazu TEI, falls konfiguriert, und bei einem Wiki mit `forge` dessen `check()` (dem Bot-User fehlt das Schreibrecht → Fehler, Admin → Warnung; nicht der Token-Scope; schreibt nichts); bei einem Wiki der Wiki-Check (Validator-Fehler → Warnung, §9.7); bei LightRAG die Dokumentliste (Status `failed` → Warnung; mit `workspace` der Vergleich mit dem Default-Workspace) und `smoke_query` als `naive`-Suche (§8a). Exit 0 ok, 1 Fehler, 2 Warnungen (z. B. Drift, TEI weg, Validator-Fehler) |
| `kp upstream diff/accept <quelle>` | §11 |
| `kp validate …` | §10.4 |
| `kp token new <client>` | Token erzeugen, Hash ausgeben |

## 14. Deployment

- **Container:** zweistufiges Alpine-Image (Python 3.13); die Laufzeit-Stage enthält nur das venv
  und `git` (Wiki-Spiegel), kein uv und keine Repo-Quellen. Start `kp serve` als `kp` (uid 10001),
  ohne Root, mit `container run --init` (räumt git-Kindprozesse ab); Speicherlimit z. B. `-m 512M`.
- **Netze:** `--network ai_shared --network ai_internal`. Das erste Netz (`ai_shared`) bekommt
  Gateway, DNS und Port-Forwarding: LAN-Port für Laptop/Handy, Egress zu Forgejo und TEI.
  Hindsight und LightRAG werden über `ai_internal` per Name erreicht; Fallback ist die IP in der Config (§18).
  Brauchen ein Host-Prozess (Pipeline) oder eine WebUI auf dem Host ihre Ports, dann nur an `127.0.0.1`; der Proxy
  nutzt diese Host-Ports nie.
- **Mounts:** Volume für `/data`; Config read-only unter `/config/knowledge-proxy.toml`;
  Secrets als Dateien unter `/run/secrets/` oder per Env.
- **LAN-Port** aus deinem API-Band (30000–39999), festgelegt beim Deployment.
- Code ist deployment-agnostisch: keine Host-Pfade, alles über Env und Config.

## 15. Härtung und Migration (wird README-Abschnitt)

**Hindsight**
- [ ] Container nur in `ai_internal`; kein LAN-Port mehr. Braucht ein Host-Prozess (z. B. die
      Pipeline) Zugriff: `-p 127.0.0.1:30007:8888`.
- [ ] `HINDSIGHT_API_MCP_ENABLED_TOOLS` auf Read-Tools beschränken; die Facade braucht
      `recall`, `reflect`, `get_knowledge_base_tree`, `search_knowledge_base` und `get_knowledge_page`.
- [ ] API-Key rotieren; neuer Key nur in Facade und Pipeline.

**LightRAG**
- [ ] Nativ nur an `127.0.0.1` gebunden, im Container nur `ai_internal`, kein LAN-Port; für die WebUI auf dem
      Host `-p 127.0.0.1:<port>:9621` (zur Entwicklung von Plan 6 war LightRAG vorübergehend im LAN, seit
      2026-10-14 nicht mehr). Die WebUI lässt sich nicht so gut absichern wie die API.
- [ ] `LIGHTRAG_API_KEY` gesetzt und `WHITELIST_PATHS=/health` (sonst ist `/api/*` ohne Auth; Prüfung:
      `/api/tags` ohne Key → 401 oder 403, so am 2026-10-13 und 2026-10-14). Den Key haben nur die Facade und du als Admin; den
      Entwicklungs-Key aus Plan 6 danach rotieren.
- [ ] `/openapi.json` für die Facade erreichbar lassen (mit Key genügt): Der Drift-Check braucht es (§8a).
- [ ] Mehrere Workspaces in einem Container teilen einen Key: Die Trennung ziehen dann nur die Scopes; `kp smoke`
      warnt, wenn LightRAG den Workspace einer Instanz ignoriert (§8a).

**Forgejo**
- [ ] Wiki-Repos privat.
- [ ] Alle Forgejo-Tokens des Proxys gehören einem **Bot-User ohne Adminrechte**, der nur auf den
      Wiki-Repos Collaborator ist (Lesen; Schreiben nur bei Wikis mit `mode`). Forgejo-Tokens
      gelten pro Kategorie (`read:repository`/`write:repository`), nicht pro Repo: Die Repo-Grenze
      ziehen die Collaborator-Rechte des Bots. Ein Token pro Quelle (`token_*`); mehrere Quellen
      dürfen dieselbe Token-Datei nutzen; ein Bot pro Wiki, wenn Wikis voneinander getrennt sein
      sollen. Ein Token deines Hauptkontos liest alle deine privaten Repos: ersetzen.
- [ ] Jedes Wiki mit `mode` braucht eine gültige `wiki-schema.toml` im Repo (ohne sie lehnt das
      Write-Tool jedes Schreiben ab), und vorhandene Validator-Fehler sollten vorher behoben sein: Sie
      blocken jede Änderung an der Seite selbst und an jeder Seite, auf die sie verlinkt (keine Baseline).
- [ ] `main` des Facts-Wikis (`pr_only`) per Branch Protection geschützt: Push für den Bot gesperrt,
      Merge nur mit mindestens einer Freigabe (ohne diese Regel könnte der Bot mit Schreibrecht seinen
      eigenen PR mergen), später Status-Check des Validators.
- [ ] `main` des Agenten-Wikis (`direct_write`): Push für den Bot, kein Force-Push, kein Löschen.
- [ ] `kp smoke` mit `forge`: Bot-User ohne Schreibrecht auf dem Repo (`permissions.push` der API, nicht
      die Branch Protection) → Fehler, mit Admin → Warnung. Den Token-Scope (`write:repository`) zeigt
      erst der erste PR bzw. Commit („… (write permission or branch protection?)“).

**Hermes**
- [ ] In `ai_shared`; Hindsight-Key und Forgejo-Token entfernen (einen LightRAG-Zugang hatte Hermes nie);
      Facade-Token eintragen, für LightRAG `<name>:read` pro Instanz; die Memory-Skills (Hindsight-Zugriff,
      Wiki-Lookup) durch die Facade-Tools ersetzen. Die Routing-Hinweise daraus wandern in die
      `purpose`-Felder.

**Clients**
- [ ] Laptop (Claude Desktop) und Handy: Facade-URL mit eigenem Token; alten Hindsight-Token
      aus `claude_desktop_config.json` entfernen.

**Rotation und Leak-Check**
- [ ] Alle betroffenen Tokens rotiert; in Hindsight und Hermes-Logs nach alten Token-Strings
      suchen.

**Prüfung aus dem Hermes-Container**
- [ ] Hindsight und LightRAG über LAN-IP, Gateway und Container-IP: muss scheitern (auch von einem anderen
      Rechner im LAN).
- [ ] Facade ohne Token: 401. Mit Token: Tool-Liste nur mit den erlaubten Tools.

**Apple Container**
- [ ] Netze nicht löschen (Bug #2051: Abbau eines NAT-Netzes kann Egress anderer Netze stören).

## 16. Risiken und Edge Cases

**Sicherheit**
1. Restliche Zugangswege Hermes → Hindsight (LAN-Port, gemeinsames Netz, alte Tokens):
   Netztrennung, keine LAN-Ports, Rotation, Prüfung laut §15.
2. Die Facade ist das wertvollste Ziel; ihr Hindsight-Key kann per REST auch schreiben. Die
   Facade ruft REST nie auf, läuft ohne Root, hat wenige Abhängigkeiten, einziger Subprozess ist
   git mit festen Argumenten.
3. Prompt-Injection über Memory-Inhalte (alle Quellen; Hindsight enthält auch Chats über
   Web-Inhalte): Envelope und Hinweis helfen, verhindern muss es der Client. Trust ist ein Rat.
4. Header-Weiterleitung, falls später jemand `ProxyClient` nutzt: Test mit Fake-Upstream.
5. Git-Fallback auf fremde Credentials: §9.2 plus Test.
6. Path Traversal in `<wiki>_read` und den Write-Tools: Normalisierung, `.git` in jeder Schreibweise
   abgelehnt (auf APFS schrieb `.Git/…` sonst ins Repo-Verzeichnis des Schreib-Klons), plus Tests.
7. Logs enthalten Queries: 0600, Rotation, keine Inhalte.
8. Klartext-HTTP in LAN/VPN: bewusst akzeptiert; TLS über nginx, falls nötig.
9. Radar lauscht im LAN (`:8765`): beim Anbinden eigenes Token nur für die Facade oder anderes
   Netz.
10. Prompt-Injection wird zum Schreiben (Plan 4): Ein Agent, der fremde Inhalte gelesen hat, kann
    zu einem schädlichen Schreibaufruf gebracht werden. `pr_only`: Du prüfst jeden PR vor dem Merge
    (serverseitig erzwungen, §15). `direct_write`: Trust höchstens `unverified`, Grenzen pro Aufruf,
    jede Änderung per git-Historie umkehrbar; der Validator blockt Formfehler, nicht falschen Inhalt.
11. Das Token eines Wikis mit `mode` kann schreiben, auch beim Lesen: Grenze sind der Bot-User und
    die Branch Protection (§15). Die Facade pusht nur Refspecs, die sie selbst baut, nie mit Force.

**Betrieb**
12. Upstream-Drift und Protokoll-Mix (FastMCP-4-Client gegen FastMCP-3-Server): gepinnte
    Versionen, Smoke-Test, Drift-Check.
13. `explore` ist langsam (~5 LLM-Calls, im Test > 60 s): Timeout-Deckel, danach direkt
    `recall` mit Warnung.
14. Forgejo nicht erreichbar oder Clone defekt: §9.1. TEI oder Reranker nicht erreichbar: Suche fällt auf FTS
    zurück (§9.3); ein Modellwechsel in TEI macht den Embedding-Cache ungültig (Modellname im
    Schlüssel), der Neuaufbau läuft nach einem Neustart automatisch (die `model_id` wird einmal
    pro Prozess gelesen).
15. Nur ein Prozess, kein Multi-Worker (Pull-Lock und Schreib-Lock sind prozesslokal).
16. Apple Container gibt VM-Speicher nicht an macOS zurück: Speicherlimit, gelegentlicher
    Neustart.
17. Format-Migration bricht externe Verweise: abgefedert durch §9.5.
18. Tool-Wahl der Agents hängt an `purpose` und Descriptions: Call-Log auswerten, Purpose in der
    Config nachschärfen.
19. Write-Tools (Plan 4): Ein Wiki mit `mode` hat zwei Klone (Lese-Spiegel, Schreib-Klon). Ein
    SIGKILL oder ein Server-Stopp mitten im Schreiben kann wie beim Sync einen git-Lock hinterlassen
    (`stop()` wartet auf keinen laufenden Schreibvorgang); dann scheitern Schreibaufrufe mit einem
    Hinweis darauf, bis man ihn löscht. Bricht ein Client nach dem Push ab, sieht er PR oder Commit
    nicht (Server-Log, Forge); ein erneuter Aufruf öffnet einen zweiten PR. Scheitert nach dem Push nur
    der PR, bleibt ein Branch ohne PR (Meldung und Server-Log nennen ihn).

**LightRAG (Plan 6)**
20. Fragen an `<name>_ask` und `<name>_search` (außer `mode = "naive"`) gehen an das LLM, das LightRAG nutzt (Stand
    2026-10-13 ein externer LiteLLM): Was ein Agent in die Query schreibt, verlässt damit gegebenenfalls das
    Heimnetz. Das liegt an LightRAGs Konfiguration, nicht an der Facade.
21. Prompt-Injection über Dokumente: `selected` heißt „von dir ausgewählt“, nicht „von dir geschrieben“
    (fremde Bücher, Paper). Wie §16.3; Entitäten und Beziehungen sind zudem LLM-Zusammenfassungen (`synthesized`).
22. LightRAG fällt bei einem Rerank-Fehler still auf die ursprüngliche Reihenfolge zurück: Die Suche wird
    schlechter, ohne Fehler; weder Facade noch `kp smoke` sehen es (nur LightRAGs Log).

**`memory_search_all` (Plan 8)**
23. Leck über das Sammel-Tool: Ein Client könnte Treffer oder Namen von Quellen sehen, die er nicht lesen darf. Das
    Fan-out fragt nur Quellen mit `<quelle>:read` des Clients, und Treffer, Warnungen und Log nennen nur diese; Tests
    prüfen beides (§11a, §17).
24. Last auf dem Reranker: Ein Aufruf stößt die internen Reranks von Hindsight, LightRAG und Wiki gleichzeitig an, dazu
    den gemeinsamen Rerank, alles auf einer GPU. Deckel `rerank_texts`, Fristen `timeout`/`rerank_timeout`, Fallback
    ohne Rerank; die Info-Zeile im Server-Log zeigt, wo die Zeit bleibt.
25. Über `<name>_search` und `<name>_ask` erreichen LightRAGs LLM nur Fragen, die ein Agent dorthin schickt, also
    meist solche zu den Dokumenten (§16.20). Über `memory_search_all` (`mix`) erreicht es jede Frage, auch eine ohne
    Bezug zu den Dokumenten. Das betrifft nur Fragen, bei denen unklar ist, welche Quelle sie beantwortet (§11a).

## 17. Teststrategie

- **Core:** Config-Validierung (unbekannte Scopes → Start verweigert), Token-Prüfung,
  Sichtbarkeit (ein Client sieht nur erlaubte Tools; FastMCP-In-Memory-Client), Rendering.
- **Hindsight:** Fake-Upstream als echter HTTP-MCP-Server im Test: protokolliert Header und
  beweist, dass kein Client-Header und kein Client-Token upstream ankommt. Dazu `explore` inkl.
  Degradierung und Drift-Fälle (fehlt, geändert).
- **Wiki:** Fixture-Repo (`git init` im Temp-Verzeichnis) als Remote: TTL, Lock bei parallelen
  Requests, Stale bei totem Remote, Trigram-Suche, Path Traversal, Umbenennung (§9.5),
  Git-Isolation (kein Credential-Helper wirksam). Semantische Suche gegen einen Fake-TEI
  (`httpx2.MockTransport`): Rerank-Reihenfolge, Cache-Treffer, Fallback auf FTS.
- **Validator:** je Regel eine Fixture-Seite mit erwarteten Issues; JSON-Schema-Fälle inkl.
  mehrerer Verstöße pro Seite und Datum ohne Auto-Umwandlung.
- **Write-Tools:** echtes git gegen ein Bare-Repo als Remote, die Forge als `httpx2.MockTransport`:
  jede Op samt Fehlerfällen, Abweisungen (ignorierter Pfad, Symlink, Grenzen, keine Änderung,
  `base`-Konflikt, Validator-Fehler → nichts gepusht), `pr_only` (neuer Branch, PR-Payload,
  vorhandener Branch, PR-Fehler), `direct_write` (Push, Spiegel fällig, bewegter Branch), Config
  (`mode`, `forge`, Trust-Wache, Scope nur mit `mode`), Client-Identität auch über Jobs, gekürzte
  Call-Log-Argumente.
- **Wiki-Check:** Notice nur bei Fehlern und nur für den HEAD des Ergebnisses (nicht während des Laufs für einen neuen
  HEAD), der Lauf hält den Spiegel-Lock (ein Sync wartet, kein Ergebnis aus einem halb umgesetzten Arbeitsbaum),
  ungültige und fehlende `wiki-schema.toml`, Tool-Ausgabe (Reihenfolge, Grenze), Warnung in `kp smoke`.
- **LightRAG:** Upstream als `httpx2.MockTransport`, Fixtures in der Form der echten Antworten von 1.5.7 mit
  erfundenen Inhalten (keine Auszüge aus den Büchern): Config (Pflichtfelder, Defaults, Token optional,
  `workspace`), Request (`mode`, Budget-Felder, `X-API-Key` und `LIGHTRAG-WORKSPACE` nur wenn gesetzt), Abbildung
  der drei Item-Arten (`synthesized`, `<SEP>`, `indexed`, übersprungene Einträge), Zeichengrenze mit `truncated`,
  zu kurze Query, `ask` und `documents` (mehr als 200 → `truncated`), Fehler (403, 500, `status: failure`, kaputtes
  JSON, keine Verbindung, Timeout → generischer Text ohne Upstream-Text), Vertrag (`$ref` aufgelöst, fehlende
  Operation, geändertes Schema), Drift-Notice über die Schleife im Core (Hindsights Drift-Tests bleiben grün), Smoke
  (ok, `failed`-Dokumente, ignorierter Workspace, fehlende Operation, kein Lock), zwei Instanzen mit getrennten Tool-Namen.
- **`memory_search_all`:** Fake-Quellen mit `Searchable`, der Reranker als `httpx2.MockTransport`: Rechte (eine Quelle
  ohne `:read` wird nie gefragt und nie genannt, `max_trust`, leere Menge, keine Identität), Timeout und Fehler pro
  Quelle als Warnung mit Namen (andere Exceptions maskiert), eine hängende Quelle wird nicht abgewartet und ihr spätes
  Ende nicht geloggt, ebenso keine Fehler fertiger Quellen, wenn der Aufrufer abgebrochen wird, Warnungen der Quellen
  mit Präfix, `stale`, Fenster (Wortgrenze, Titel als Kontext, bestes Fenster, `score`), Deckel `rerank_texts` (längste
  Kandidaten zuerst, zu wenig Texte → Reihenfolge des Fallbacks), Fallback bei Rerank-Fehler und -Timeout, `limit`,
  Mindestlänge der Query, Treffer ohne Text, Log-Zeile ohne Query. Config (`[search_all]` ohne `[semantic]`, Defaults,
  Grenzen, Quellname `memory`), Server (Tool nur mit `[search_all]` und nur mit `memory:read` sichtbar, `purpose` in
  Beschreibung und `instructions`, Timeout, Abholschein fragt nur die Quellen des Clients, Client im Lifespan
  geschlossen), gemischter Trust in Envelope und Render, `search_hits` jeder Quelle (Wiki: ganzer Abschnitt, Draft
  herabgestuft; Hindsight: `mid`, 2000; LightRAG: `mix`, Budget).
- **Gegen echte Dienste:** `kp smoke`, manuell bzw. nach Deployment.

## 18. Offene Punkte

1. **DNS über Netzgrenzen** in Apple Container ist unverifiziert (innerhalb eines Netzes
   funktioniert `hindsight:8888` laut Hermes-Skill): beim Setup prüfen, sonst IP.
2. **Wo die Pipeline läuft:** nativ auf dem Mini → `127.0.0.1:30007`. Anderswo braucht Hindsight
   bis zum Umzug der Pipeline einen LAN-Port, dann ist auf diesem Weg das Token die einzige
   Grenze.
3. **LAN-Port der Facade** aus dem API-Band wählen (30007–30009 sind belegt).
4. **LightRAG-Workspace pro Request:** Mit einem nicht eingerichteten Namen lieferte 1.5.7 den Default-Workspace
   (Probe 2026-10-13). Ob der Header für eingerichtete Workspaces wirkt, zeigt die erste zweite Sammlung; `kp smoke`
   warnt, wenn nicht (§8a).

**Geklärt:**
- LightRAG 1.5.7 (Probe 2026-10-13): `max_total_tokens` in `/query/data` begrenzt auch die Textstellen (§8a).
- Hermes nutzt Hindsights nativen Memory-Provider nicht, weil er schreiben kann. Der Zugriff
  läuft über einen Skill, es geht also kein passiver Auto-Recall verloren.
- Der `explore`-Ablauf entspricht der Reflect-First-Policy aus dem Hermes-Skill.
- Hermes verliert die Statistik-Endpunkte von Hindsight (stats, audit-logs; nur REST). Bei
  Bedarf später als eigene Read-Tools.
- Embeddings: TEI mit `BAAI/bge-m3` unter `:30008`; Reranker: llama-server mit `bge-reranker-v2-m3`
  (GGUF) unter `:30009`, Cohere/Jina-API mit API-Key; beide mehrsprachig (geprüft: „Apfelbaum
  schneiden“ ↔ „apple tree pruning“ Kosinus 0,73). Die Facade erreicht TEI über die LAN-IP.

## 19. Komplexitätsbudget (grob)

| Baustein | ~LOC | Entscheidung |
|---|---|---|
| Core (Config, Auth, Envelope/Render, Registry, Call-Log, CLI) | 400 | v1 |
| Drift-Check | 80 | v1 |
| Hindsight (Client, 3 Tools inkl. `explore`) | 120 | v1 |
| Wiki (Sync, Git-Isolation, Index, Tools, Umbenennung) | 320 | v1 |
| Semantische Suche (TEI-Client, Cache, Vektorsuche, Rerank) | 120 | v1, optional per Config |
| Validator (inkl. JSON Schema für Front Matter) | 240 (umgesetzt ~395) | v1 |
| Migrationsskript (außerhalb des Pakets) | 120 (umgesetzt ~175) | v1, einmalig; nach der Migration gelöscht |
| Write-Tools (Schreib-Klon, Ops, Validierung, Forgejo, 2 Tools, Config, Identität) | 350 (umgesetzt ~600) | Plan 4 |
| Wiki-Check (Lauf pro HEAD, Notice, Tool, Smoke-Warnung) | 80 (umgesetzt ~150) | Plan 5 |
| LightRAG (REST-Client, Vertrag aus OpenAPI, 3 Tools, Budget, Smoke; Drift-Schleife nur verschoben) | 220 (umgesetzt ~449; Prototyp ~420 Zeilen ohne Leerzeilen, davon ~45 Tool-Texte) | Plan 6 |
| `memory_search_all` (Fan-out, Fenster, Rerank, Config, `search_hits` der drei Quellen, gemischter Trust; Reranker-Client nur verschoben) | 200 (umgesetzt ~300; `core/search_all.py` 260 Zeilen ohne Leer- und Kommentarzeilen, dazu netto ~40 in Core, Server, CLI und Quellen) | Plan 8 |
| **Summe Dienst** | **~2.150** | plus Tests |
| Anreicherung, Radar, weitere Forges | – | später, mit Auslöser |
