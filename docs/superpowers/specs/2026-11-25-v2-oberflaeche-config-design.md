# knowledge-proxy V2 („Thalamus“): eigene Oberfläche, neue Config, lebender Stand — Design

> **Neuer Name (Nutzer, 2026-11-25): Thalamus.** Der Text unten nennt Dateien, Befehle und Pakete noch mit ihren
> alten Namen (`knowledge-proxy`, `kp`, `knowledge_proxy`); die Zuordnung steht in §5.15. Umbenannt wird in einem
> eigenen Schritt am Ende von Plan 15.

**Datum:** 2026-11-25
**Status:** Im Brainstorming mit dem Nutzer abgestimmt und vom Nutzer freigegeben (2026-11-25).
**Vorlage:** `knowledge-pipeline` `v2/develop`, `docs/superpowers/specs/2026-11-24-v2-proxy-kompatibilitaet-design.md`
(freigegeben 2026-11-24), dort §5.1–§5.7, §5.9 und §6. Was dort entschieden ist, gilt; dieses Dokument führt den
Proxy-Teil weiter und weicht an zwei markierten Stellen ab (§5.3 `include`, §5.6 Rechte).
**Stand:** Proxy `main` `8c90745` (Plan 14: `INDEX.md`, `anchors`, `managed_by`, `skip_rules`, GitLab lesend,
Windows). Spine `v2/develop` `e7e2d70` (neue Config-Form mit `[sinks.*]`, `[wikis.*]`, `[hindsight.*]`).

Markierungen: **(Nutzer)** = vom Nutzer entschieden, **(Claude)** = Claudes Entscheidung, vom Nutzer nicht
widersprochen; ohne Markierung = aus der Vorlage übernommen.

## 1. Worum es geht

Der knowledge-proxy ist der MCP-Endpunkt, über den Agenten Hindsight, git-Wikis und LightRAG lesen und in eigene
Agenten-Wikis schreiben. V1 läuft als Container auf dem Mini, konfiguriert von Hand in einer TOML, mit einem Token je
Client.

V2 hat zwei Gründe:

1. **Lokale Nutzung, neben der Pipeline-App.** Jede Person, die die Pipeline-App nutzt, kann einen lokalen Proxy
   haben. Er macht die eigenen Wikis und Banken in Claude Desktop und Claude Code nutzbar (Claude lässt Token-geprüfte
   MCP-Server nur so zu: Code direkt, Desktop über eine lokale Brücke) und ist das Werkzeug, um neue Quellen und
   Konfigurationen auszuprobieren und weiterzuentwickeln. Die Pipeline-App installiert und startet ihn und verlinkt
   auf seine Oberfläche; alles Weitere passiert in der Proxy-Oberfläche.
2. **Später zentral, im Container, für viele Nutzer.** Ein Admin konfiguriert, Nutzer sind stille Nutzer: Sie
   bekommen ein Token und erreichen die Quellen, für die sie freigegeben sind. Erster Verbraucher dort wird nicht
   Claude sein, sondern OpenWebUI, im ersten Prototypen-Lauf über LiteLLM.

**Fokus dieser Version (Nutzer): der lokale Proxy.** Der Containerbetrieb mit Login wird im Design so weit bedacht,
dass er ohne Umbau dazukommt, aber nicht gebaut. Die Seiten für Nutzer und Gruppen gibt es trotzdem schon lokal
(Nutzer: „hilfreich, die Seiten schon zeigen zu können“), nur eben ohne Anmeldung und nur mit Tokens.

V2 darf weitgehend von V1 abweichen (Nutzer). Kompatibel bleibt die **MCP-Seite**: gleicher Endpunkt `/mcp`, gleiche
Werkzeuge, gleiche Ergebnisse. Die Config bricht; einen Loader für das alte Format gibt es nicht.

## 2. Ziele, Nicht-Ziele, Anti-Ziele

**Ziele**
- Eine Wiki oder Bank, die in der Pipeline-App angelegt wird, steht im lokalen Proxy ohne weitere Eingabe als Quelle
  bereit; Änderungen und Entfernungen kommen von selbst nach, **ohne Neustart und ohne getrennte Verbindungen**.
- Claude Desktop und Claude Code lassen sich in der Oberfläche anbinden: fertiger Befehl bzw. Config-Schnipsel zum
  Kopieren, Token genau einmal gezeigt.
- Rechte je Nutzer über Gruppen und eigene Freigaben; Änderungen wirken sofort.
- Ein Betrieb ohne Oberfläche, nur Terminal und TOML, ein Token je Client wie in V1, für den Nutzer als Entwickler
  (Nutzer), mit derselben TOML wie der Oberflächen-Betrieb.
- Das Aussehen der Pipeline-App (Nutzer: „das gleiche Design“).
- macOS, Linux und Windows; Windows gilt als „gebaut, nicht erprobt“, bis ein Tester es im Prototypen-Lauf ausprobiert.

**Nicht-Ziele (diese Version)**
- Login, Admin-Konten mit Passwort, der Containerbetrieb mit Oberfläche (§5.14: nur bedacht).
- OAuth: weder als Prüfung fremder Tokens (Entra) noch als eigener Autorisierungsserver für Claude-Remote-Connectors
  (§5.14).
- Nutzer, die sich selbst Tokens erzeugen (§5.14).
- Schreiben in Pipeline-Wikis (§5.11).
- Migrationshilfen von V1 (Nutzer). Der Umbau auf dem Mini ist ein späterer, einmaliger Schritt von Hand (§7).
- Eine gemeinsame Bibliothek mit der Pipeline-App; die Projekte importieren einander nie.

**Anti-Ziele** (ein Fehlschlag, auch wenn es technisch läuft)
- Der Proxy startet nicht, weil in der Pipeline eine Wiki entfernt wurde oder die `spine.toml` gerade halb
  geschrieben ist.
- Eine Änderung durch eine Person trennt die Verbindungen aller anderen.
- Ein Client sieht ein Upstream-Token, die Werkzeuge oder auch nur die Namen von Quellen, für die er nicht
  freigegeben ist.
- Die Oberfläche ohne Login ist von außerhalb des eigenen Rechners erreichbar, oder eine fremde Webseite im selben
  Browser kann über sie Tokens anlegen.
- Zwei Oberflächen schreiben in dieselbe Datei.
- Die Pipeline muss das Config-Format des Proxys kennen, oder der Proxy Interna der Pipeline über den Vertrag (§6)
  hinaus.

## 3. Ausgangslage (Befunde vom 2026-11-25)

- **Werkzeuge werden einmal beim Start angemeldet** (`interfaces/mcp/server.py`, `build_server`): je Quelle und
  Fähigkeit ein `mcp.tool(...)` mit `require_scopes`; der Anleitungstext (`build_instructions`) listet **alle**
  Quellen für jeden Client. Die Rechte selbst stehen pro Anfrage im `AccessToken` (`RegistryTokenVerifier`).
- **FastMCP 4.0.11** bietet, was ein lebender Stand braucht: Provider (`FastMCP.add_provider`, Werkzeuge pro Anfrage
  gelistet), `remove_tool`, die Middleware-Haken `on_initialize`, `on_list_tools`, `on_call_tool`. Eine Nachricht
  `tools/list_changed` geht nur an die Sitzung der laufenden Anfrage, nicht an alle.
- **Quellen starten ohne Wartezeit:** `Source.start()` darf nichts Langes erwarten; die Wiki wärmt im Hintergrund auf
  und versucht es nach `pull_ttl` erneut (`sources/wiki/__init__.py`). Ein Start „scheitert“ also nie hart.
- **Clients stehen in der TOML** als `[clients.<n>] token_sha256, scopes, wait`; `kp token new` gibt Token und Hash
  aus. Scopes sind `<quelle>:read`, `<wiki>:write`, `memory:read`; ein unbekannter Scope stoppt den Start.
- **Aufruf-Log:** JSONL, `0600`, rotiert nach Größe, ohne Ergebnisinhalte (`core/observability.py`).
- **Pipeline-App** (`spine_app/`): Flask, Jinja2, vendored htmx, `app.css` (305 Zeilen), Seitenleiste, Sprachen
  Deutsch und Englisch aus `spine_app/i18n/{de,en}.toml`. Instanz-Ordner je Betriebssystem (`spine_app/instance.py`,
  `default_home`), Sperre mit `flock`/`msvcrt`, Geheimnis in `secrets/app.secret`, Start-URL mit Schlüssel, Cookie
  je Start, Wächter für Host, Origin und Frames (`spine_app/web/security.py`), `spine-app [--no-browser | --quit]`.
  Die Datenbank von Spine: `sqlite3` aus der Standardbibliothek, WAL, `CREATE TABLE IF NOT EXISTS` je Modul.
- **`spine.toml.example`** (Spine `v2/develop`) ist die Beispieldatei des gemeinsamen Vertrags. Spine erlaubt als
  `repo_url` auch `git@…`, `ssh://` und `file://`; der Proxy klont heute nur `http(s)://` und `file://`.
- **Authentifizierung der künftigen Verbraucher** (Recherche 2026-11-25, für §5.14):
  - Claude Code: Bearer-Header direkt. Claude Desktop: lokal über `npx mcp-remote … --header` mit Bearer.
    Claude-Remote-Connectors (Desktop, Web, Mobile): nur OAuth 2.1 (Discovery über
    `/.well-known/oauth-protected-resource`, Client per DCR, CIMD oder statisch eingetragen).
  - OpenWebUI (Doku vom 2026-07-28): MCP-Server trägt nur ein Admin ein. Auth-Arten je Verbindung: *None*, *Bearer*
    (ein fester Schlüssel für alle Nutzer), *Session* (das OpenWebUI-Sitzungstoken des Nutzers), *OAuth* (das
    SSO-Token des Nutzers, etwa von Entra), *OAuth 2.1* (DCR) und *OAuth 2.1 (Static)*. Nutzer-Header
    (`X-OpenWebUI-User-*`) kommen bei MCP-Verbindungen laut Issue #21134 nicht an.
  - Folge: Mit Tokens je Nutzer kann OpenWebUI nur als **eine** Identität anfragen. Rechte je Person brauchen
    *OAuth* mit einer eigenen App-Registrierung im Entra-Tenant der Organisation (das Token muss für den Proxy ausgestellt sein, nicht
    für Microsoft Graph). Für den Prototypen-Lauf übernimmt LiteLLM die Zuordnung: Es trägt den Proxy je Team mit
    einem eigenen Proxy-Token ein, der Proxy sieht Teams als Nutzer.

## 4. Ansätze

### 4.1 Wie Änderungen in den laufenden Proxy kommen

| Weg | Kern | Pro | Contra |
|---|---|---|---|
| 1. Neustart | Jede Änderung baut den MCP-Server im Prozess neu auf | kaum neue Mechanik | trennt alle Verbindungen; Claude Desktop hinter `mcp-remote` verbindet nicht immer sauber neu; im Container stört jede neue Nutzerin alle |
| 2. Rechte live, Quellen per Neustart | Nutzer und Tokens sofort, Quellen per Neustart | häufige Änderungen stören nicht | zwei Wege; lokal löst jede neue Pipeline-Wiki einen Neustart aus |
| **3. Lebender Stand** | Ein unveränderlicher Stand aus Quellen und Config; bei Änderung neuer Stand, nur Neues und Geändertes gestartet, dann umgeschaltet; Werkzeugliste und Anleitung pro Anfrage aus Stand und Rechten | ein Weg; nichts wird getrennt; unveränderte Wikis werden nicht neu geklont oder indiziert; Anleitung je Nutzer fällt ab | neue Mechanik in `server.py`; laufende Aufrufe auf entfernten Quellen müssen zu Ende laufen dürfen |

**Gewählt: 3 (Nutzer).** Eine Proxy-Instanz je Nutzer (Frage des Nutzers) wurde verworfen (Claude): Jede Wiki würde
je Nutzer geklont und indiziert, und dutzende Prozesse wären zu verwalten.

### 4.2 Wo Nutzer, Gruppen und Tokens liegen

| Weg | Kern | Pro | Contra |
|---|---|---|---|
| A. Alles in der TOML | Oberfläche schreibt mit tomlkit | eine Datei, von Hand lesbar | unhandlich bei vielen Nutzern, gleichzeitiges Schreiben heikel |
| **B. TOML für Quellen, SQLite für Zugänge** | Verbindungen und Quellen in der TOML (der Vertrag mit Spine), Nutzer, Gruppen und Tokens in einer Datenbank | trägt viele Nutzer; wie Spine (dort auch eine DB) | zwei Speicher |

**Gewählt: B (Nutzer).** Dazu **(Nutzer)**: Für den Betrieb ohne Oberfläche bleiben Clients in der TOML möglich, ein
Token je Client wie in V1 (§5.5).

### 4.3 Technik der Oberfläche

Vorgegeben: server-gerendert, Jinja2, vendored htmx, handgeschriebenes CSS, Aussehen der Pipeline-App; CSS darf
kopiert werden. **(Claude):** Die Oberfläche ist eine Starlette-App im selben Prozess und auf demselben Port wie
`/mcp` (Starlette kommt mit FastMCP); neue Abhängigkeiten: `jinja2`, `tomlkit`. Kein Flask im Proxy.

## 5. Entwurf

### 5.1 Zwei Betriebsarten, ein Programm

| | `kp app` (mit Oberfläche) | `kp serve` (Terminal) |
|---|---|---|
| Für | jede Person, lokal; gestartet von der Pipeline-App oder von Hand | den Nutzer als Entwickler; später der Container vor dem Login |
| Zugänge | Nutzer, Gruppen, Tokens in `knowledge-proxy.db` | `[clients.<n>]` in der TOML, ein Token je Client |
| Adresse | immer `127.0.0.1`; `[server] host` wird übergangen | `[server] host` frei, auch `0.0.0.0` |
| Oberfläche | ja | keine |
| Config | `knowledge-proxy.toml` im Instanz-Ordner (oder `--config`) | `--config`, `$KP_CONFIG`, sonst `./knowledge-proxy.toml` wie heute |
| Token anlegen | in der Oberfläche | `kp token new <client>` gibt Token und Hash aus, wie heute |

- **Dieselbe TOML für beide (Nutzer).** `kp app` übergeht `[clients.*]` **leise**; `kp serve` übergeht die Datenbank.
  So kann der Nutzer eine Datei für beides verwenden.
- Alles andere ist für beide gleich: Config-Sprache, Einbinden, lebender Stand, Rechte-Prüfung, MCP-Seite,
  Aufruf-Log.
- `kp smoke`, `kp upstream diff|accept` und `kp validate` bleiben und lesen die neue Config.

### 5.2 Die TOML: Verbindungen und Rollen

Aufbau wie in der Vorlage §5.2: **Verbindungen** (wo etwas liegt) und **Quellen** (was der Proxy damit tut). Alles,
was einen Namen hat, ist eine Tabelle mit dem Namen als Schlüssel. **Namen** überall `[a-z][a-z0-9_]{0,39}`, ohne
Umwandlung; der Quellenname ist das Präfix der Werkzeuge (`team_homelab_search`). Geheimnisse nie in der Datei, nur
`token_file`/`token_env`; relative Pfade gelten relativ zu der Datei, in der sie stehen.

```toml
include = ["~/Library/Application Support/spine/spine.toml"]   # §5.3

[server]
name = "knowledge-proxy"   # MCP-Servername
port = 8700                # fest: die Clients tragen ihn in ihrer Config
host = "127.0.0.1"         # nur kp serve
job_ttl = "1h"
max_running_jobs = 3
max_jobs = 20

# --- Verbindungen: gleiche Schlüssel wie in Spine (gemeinsamer Vertrag, §6) ---
[wikis.facts]
web_url     = "https://git.example.com/tcgoellnitz/facts"       # Seite des Repos
repo_url    = "https://git.example.com/tcgoellnitz/facts.git"   # Klon-URL, Pflicht
forge       = "forgejo"                                          # oder "gitlab", Pflicht
branch      = "main"
token_file  = "secrets/facts-read"                               # oder token_env
description = "Kuratierte Fakten: Ports, Configs, Rezepte"       # optional

[hindsight.mini]
url        = "http://192.0.2.10:30007"   # Server; MCP-Adresse <url>/mcp/<bank>/ leitet der Proxy ab
token_file = "secrets/hindsight"

[lightrag.books]                              # nur im Proxy (Claude)
url        = "http://127.0.0.1:20005"
token_file = "secrets/lightrag"

# --- Quellen ---
[sources.facts_wiki]
wiki    = "facts"
trust   = "curated"
purpose = """…"""
# pull_ttl, smoke_query, ignore, mode, max_changes, max_page_kb wie in V1

[sources.hindsight]
hindsight = "mini"
bank      = "knowledge"
purpose   = """…"""
# timeout, reflect_timeout, sources_max_tokens, drift_check_interval, explore wie in V1

[sources.stories]
lightrag  = "books"
workspace = "stories"                         # optional, wie in V1
purpose   = """…"""

[sources.team_homelab]                        # Überschreibung einer eingebundenen Quelle (§5.4)
trust = "selected"

# --- nur kp serve (§5.5) ---
[clients.hermes]
token_sha256 = "…"
read = ["facts_wiki", "@included"]
max_trust = "conversational"
wait = "40s"

[semantic]      # wie in V1
[search_all]    # wie in V1
```

**Verbindungen**
- `[wikis.<n>]`: `web_url` (Seite des Repos, `http(s)`), `repo_url` (Klon-URL, Pflicht, ohne abgeleitete Vorgabe),
  `forge` (`forgejo` | `gitlab`, Pflicht), `branch` (Vorgabe `main`), `token_file`/`token_env` (optional für
  öffentliche Repos), `description` (optional). Aus `web_url` und `forge` leitet der Proxy die API-Adresse und den
  Präfix seiner Seiten-URLs ab (Forgejo `…/src/branch/<branch>/`, GitLab `…/-/blob/<branch>/`). Eine eigene
  `api_url` gibt es nicht mehr; `forge = { type, api_url }` aus V1 entfällt.
- **`repo_url` im Proxy nur `https://`, `http://` oder `file://` (Claude).** Spine erlaubt auch `git@…` und
  `ssh://`; eine solche eingebundene Wiki wird **keine** Quelle, sondern eine Warnung („klont nur über http(s)“). Der
  Proxy authentifiziert sich mit dem Token, nicht mit SSH-Schlüsseln.
- `[hindsight.<n>]`: `url` (Server, `http(s)`, Pfad erlaubt), `token_file`/`token_env`.
- `[lightrag.<n>]`: `url`, `token_file`/`token_env` (Claude: gleiche Form, damit eine Regel für alle Arten gilt).

**Quellen** `[sources.<n>]`
- **Der Name bleibt `sources` (Nutzer, 2026-11-25):** Seit Spine `2b19691` heißen in der `spine.toml` die
  Eingangsordner `[[sources]]`. Das passt: In jedem Programm ist `sources`, woraus es liest (Spine aus Chat-Ordnern,
  der Proxy aus Wikis und Banken). Der Proxy übergeht Spines `[[sources]]` wie alles außerhalb des Vertrags.
- Eine **eigene** Quelle nennt genau eine Verbindung: `wiki = "<n>"`, `hindsight = "<n>"` mit Pflicht-`bank`, oder
  `lightrag = "<n>"` mit optionalem `workspace`. Daran erkennt der Proxy ihre Art; `type` aus V1 entfällt.
- Pflicht: `purpose` bei eigenen Quellen. Optional: `trust` (Vorgaben wie in V1: Wiki `curated`, Hindsight
  `conversational`, LightRAG `selected`), eigenes `token_file`/`token_env` (überschreibt das der Verbindung,
  Vorlage §5.6), `enabled` (Vorgabe `true`), dazu die art-eigenen Schlüssel aus V1 (`pull_ttl`, `mode`, `explore`,
  …).
- **Die Verbindung darf aus einer eingebundenen Datei stammen (Claude)**, etwa eine zweite Bank auf Spines
  `[hindsight.server]`. Verschwindet sie dort, ist das **kein** Config-Fehler: Die Quelle fällt mit Warnung weg und
  kommt wieder, wenn die Verbindung zurückkommt (wie bei Rechten und Überschreibungen). Nennt eine eigene Quelle eine
  Verbindung, die es nirgends gibt, gilt dasselbe. So startet der Proxy auch dann, wenn Spine eine Verbindung
  entfernt.
- Ein Block **ohne** Verbindungs-Schlüssel ist eine **Überschreibung** einer eingebundenen Quelle (§5.4). Er darf nur
  `trust`, `purpose`, `enabled` und `token_file`/`token_env` setzen; andere Schlüssel sind ein Config-Fehler. Nennt er
  keinen eingebundenen Namen, ist das eine Warnung („Überschreibung ohne Quelle“), kein Fehler: Die Quelle kann
  später wiederkommen.
- Schreib-`mode` (`pr_only`, `direct_write`) nur bei eigenen Wiki-Quellen. `pr_only` braucht eine Forge, die
  Pull Requests kann; heute nur `forgejo` (GitLab bleibt lesend, die Forge-Schnittstelle bleibt für GitLab offen).

**Strenge (Claude):** Die eigene Datei ist streng wie heute: unbekannte Schlüssel und Abschnitte sind Fehler (außer
`[clients.*]` unter `kp app`, siehe §5.1). Eingebundene Dateien sind nachsichtig, siehe §5.3.

### 5.3 Einbinden

- **Form (Claude):** ein Schlüssel `include` auf oberster Ebene, eine Liste von Pfaden. `~` wird aufgelöst, relative
  Pfade gelten relativ zur eigenen Datei. Eine eingebundene Datei bindet selbst nichts ein (ein `include` dort wird
  übergangen).
- Aus einer eingebundenen Datei liest der Proxy **nur** `[wikis.*]`, `[hindsight.*]` und aus `[sinks.*]` die Paare
  `hindsight` + `bank`. Alles andere übergeht er ohne Fehler, auch unbekannte Schlüssel **innerhalb** dieser Blöcke
  (Spine darf dort Neues ergänzen). Ein Block mit ungültigem Wert (etwa fehlende `repo_url`) fällt allein weg, mit
  Warnung; die übrigen Blöcke der Datei gelten weiter.
- Relative `token_file` einer eingebundenen Verbindung gelten relativ zur eingebundenen Datei.
- **Gleiche Namen:** Eine Verbindung oder Quelle der eigenen Datei schlägt eine gleichnamige aus einer eingebundenen;
  Warnung. Verdeckt eine eigene `[wikis.x]` eine eingebundene, bleibt die abgeleitete Quelle `x` bestehen und nutzt
  die eigene Verbindung (Claude): Abgeleitet wird aus den Namen der eingebundenen Verbindungen, aufgelöst gegen die
  gewinnende. Zwei eingebundene Dateien mit gleichem Namen: die zuerst genannte gewinnt; Warnung.
- **Wie der Pfad in die Datei kommt (Claude, Abweichung von der Vorlage §5.3):** Die Vorlage lässt die Pipeline-App den
  Pfad in die Proxy-Datei eintragen. Damit müsste die Pipeline das Format des Proxys kennen (Anti-Ziel). Stattdessen
  startet die App `kp app --include <pfad>`; der Proxy trägt den Pfad selbst in `include` ein, falls er dort noch
  fehlt (mit tomlkit, Kommentare bleiben), und tut sonst nichts. Der Vertrag ist der Aufruf (§5.10).
- Spine liest die Proxy-Datei nie. Jede Oberfläche schreibt nur ihre eigene Datei.

### 5.4 Quellen aus eingebundenen Verbindungen

- Jede eingebundene `[wikis.<n>]` wird ohne Nachfrage eine Quelle namens `<n>`, auch beim ersten Start.
- Jedes eingebundene Paar aus `hindsight` und `bank` (aus `[sinks.*]`) wird **eine** Quelle, auch wenn mehrere Sinks
  dieselbe Bank nutzen. Sie heißt wie der erste Sink der Datei, der diese Bank nennt.
- Lokale Home-Wikis (Sinks ohne `wiki`) und der Radar-Sink ergeben nichts.
- Vorgaben: Trust `conversational`, Modus `read`, das Token der Verbindung, `purpose` aus einer Vorlage.
- **`purpose`-Vorlagen (Claude)**, englisch wie alle Routing-Texte; `{description}` entfällt samt Leerzeichen, wenn die
  Verbindung keine hat:
  - Wiki: *"Wiki {name}, maintained by the knowledge pipeline: LLM summaries of the user's AI chats, organized by
    topic, plus the chat files. {description} Conversational: a summary can be wrong or dated, and `updated` is the
    date of the newest source chat, not of a review. On conflict, curated sources win."*
  - Hindsight: *"Hindsight memory bank {bank}, filled by the knowledge pipeline from the user's AI chats: past
    decisions, discussions, experience. Experience, not current truth: cross-check hard facts in a curated source.
    Start with {name}_explore; use {name}_recall for specifics and {name}_reflect for analysis."*
- Eine Überschreibung in `[sources.<n>]` ändert einzelne Felder (§5.2); `enabled = false` schaltet die Quelle ab.
- Eingebundene Quellen schreiben nie (§5.11).

### 5.5 Zugänge und Rechte

**Modell (beide Betriebsarten)**
- Ein **Nutzer** hat Rechte und ein oder mehrere **Tokens**. Ein Token hat genau die Rechte seines Nutzers.
- **Rechte** haben eine Form, überall gleich (Gruppe, Nutzer, Client):
  - `read`: Liste aus Quellennamen und den festen Mengen `@all` (alle Quellen) und `@included` (alle eingebundenen).
    Das `@` kommt in keinem Namen vor, deshalb braucht es keine reservierten Wörter (Claude).
  - `max_trust` (optional, ein Trust-Name): beschränkt das `read` **desselben** Bündels auf Quellen bis zu dieser
    Stufe; „bis Trust 3“ ist `max_trust = "conversational"`.
  - `write`: Liste aus Quellennamen. **Schreibrecht schließt Leserecht ein (Claude).** Es wirkt nur auf eigene Wikis
    mit Schreib-`mode`; sonst Warnung.
- Die Rechte eines Nutzers sind die Vereinigung seiner Gruppen und seiner eigenen.
- **Unbekannte Namen** (Tippfehler, verschwundene Quelle) sind eine Warnung, nie ein Startfehler. Sie bleiben
  gespeichert und wirken wieder, wenn die Quelle zurückkommt.
- **Abweichung von V1 (Claude):** Die Scopes `<quelle>:read|write` und `memory:read` gibt es in der Config nicht mehr.
  `memory_search_all` bekommt jeder Nutzer, der mindestens eine Quelle lesen darf, über genau seine Quellen, sofern
  `[search_all]` gesetzt ist. `fetch_result` bekommt, wer ein Token mit `wait` hat.

**Im Oberflächen-Betrieb (`kp app`), Datenbank:**
- Nutzer: Name, `email` (optional, für ein späteres OAuth, §5.14), `admin` (lokal ohne Wirkung, für den Container
  vorgesehen), Gruppen, eigene Rechte.
- Gruppen: Name, Rechte. Beispiel des Nutzers: Gruppe 1 liest Wiki 1, 2 und Hindsight 1; Gruppe 2 liest Wiki 2, 3
  und Hindsight 2; Nutzer 10 hat zusätzlich eine eigene Hindsight-Quelle als eigenes Recht.
- Tokens: Name (Namensregel, je Nutzer eindeutig), SHA-256 des Tokens, `wait` (optional), Art (`claude_code`,
  `claude_desktop`, `other`; steuert nur Vorgaben und den Anbinde-Schnipsel), erstellt, zuletzt benutzt. Das Token
  selbst wird nie gespeichert. Ein Token wird gesperrt, indem man es löscht.

**Im Terminal-Betrieb (`kp serve`), TOML:**
- `[clients.<n>]` = ein Nutzer mit genau einem Token und eigenen Rechten, ohne Gruppen: `token_sha256`, `read`,
  `write`, `max_trust`, `wait`. Zwei Clients mit gleichem Hash sind ein Config-Fehler wie heute.

**Prüfung:** Beide Speicher bedienen dieselbe kleine Schnittstelle: aus einem Token den Nutzer, den Token-Namen,
`wait` und die **aufgelösten** Rechte (Quellen zum Lesen und Schreiben) gegen den aktuellen Stand. Die Rechte-Prüfung
der Werkzeuge, die Werkzeuglisten und die Anleitung sind für beide Betriebsarten derselbe Code.

### 5.6 Die Datenbank

- `knowledge-proxy.db` im Instanz-Ordner, `sqlite3` aus der Standardbibliothek, WAL, `CREATE TABLE IF NOT EXISTS`
  wie in Spine. Inhalt: Nutzer, Gruppen, Mitgliedschaften, Rechte, Tokens. **Nicht** das Aufruf-Log (§5.8).
- Nur die Oberfläche schreibt; sie läuft im selben Prozess, deshalb wirken Änderungen an Rechten und Tokens bei der
  nächsten Anfrage. Die Datenbank wird nicht auf Dateiänderungen überwacht.
- **Abweichung von der Vorlage §5.5 (Nutzer):** Die Vorlage spricht von Gruppen von Quellen; hier sind Gruppen
  **Nutzergruppen**, die Rechte tragen. Die Mengen „alle Pipeline-Quellen“ und „bis Trust 3“ aus der Vorlage leben als
  `@included` und `max_trust` in diesen Rechten weiter.

### 5.7 Der lebende Stand

- **Stand** = die geladene Config (eigene Datei plus eingebundene) mit den gebauten, gestarteten Quellen, den
  Werkzeugen und den Warnungen. Ein Stand ändert sich nie; Änderungen erzeugen einen neuen.
- **Erkennen (Claude):** Alle 2 s vergleicht der Proxy Änderungszeit und Größe der eigenen und jeder eingebundenen
  Datei. Ohne neue Abhängigkeit, auf allen Systemen gleich. Speichert die Oberfläche die eigene Datei, baut sie den
  neuen Stand sofort, ohne auf die Prüfung zu warten. Ein Knopf „Neu einlesen“ ist nicht nötig.
- **Umschalten:** Der neue Stand vergleicht jede Quelle mit der gleichnamigen des alten anhand ihrer wirksamen
  Einstellungen samt aufgelöster Verbindung und Token-Angabe (`token_file`-Pfad bzw. `token_env`-Name). Ein neuer
  Token-**Inhalt** unter demselben Pfad wirkt wie in V1 erst nach einem Neustart (Claude, Abschluss-Review 2026-11-25:
  Token-Dateien werden nicht beobachtet). Gleiche Quellen werden übernommen, ohne Neustart,
  ohne neues Klonen oder Indizieren. Entfernte und geänderte Quellen laufen zuerst aus: Neue Aufrufe auf sie
  bekommen kurz „wird umgestellt, gleich nochmal versuchen“, laufende (auch Abholschein-Jobs und Teile von
  `memory_search_all`) enden normal, spätestens nach dem Zeitlimit ihrer Werkzeuge werden sie abgebrochen. Erst dann
  starten die neuen Instanzen und der neue Stand wird umgeschaltet. So fassen nie zwei Instanzen desselben Namens
  gleichzeitig ihren Ordner an, und kein Aufruf muss auf etwas warten (Claude, nach dem Plan-Review 2026-11-25:
  einfacher und ohne Verklemmungen als ein früheres Umschalten mit wartenden Aufrufen).
- **Kaputte Dateien:** Ist die eigene Datei beim Start ungültig, startet der Proxy nicht (wie heute). Wird sie zur
  Laufzeit ungültig, oder ist eine eingebundene Datei nicht lesbar oder kaputt (halb geschrieben), bleibt der letzte
  gute Stand mit einer Warnung. Eine eingebundene Datei, die schon beim Start fehlt oder kaputt ist, ergibt eine
  Warnung und keine Quellen aus ihr; der Proxy startet.
- **Werkzeug-Kollisionen** (zwei Quellen bieten denselben Werkzeugnamen): In der eigenen Datei ein Config-Fehler wie
  heute; zwischen eigener und eingebundener Quelle fällt die eingebundene mit Warnung weg.
- **Hinweise:** Was ein Stand gegenüber dem alten verliert, erscheint in der Oberfläche als Hinweis, etwa
  „team_homelab entfällt (aus spine.toml), war freigegeben in Gruppe pipeline_lesen und für Nutzer hermes“. Gefragt
  wird nicht. Hinweise liegen im Speicher (seit dem Start), stehen außerdem im Log und sind nicht persistent.

### 5.8 Die MCP-Seite

- **Kompatibel mit V1:** Endpunkt `/mcp` (Streamable HTTP), Bearer-Token, dieselben Werkzeuge mit denselben Namen,
  Parametern und Ergebnissen (`<quelle>_search`, `_read`, … , `memory_search_all`, `fetch_result`), dieselben
  Abholscheine für langsame Aufrufe.
- **Werkzeugliste je Anfrage:** Ein Client sieht nur die Werkzeuge der Quellen, die er lesen bzw. beschreiben darf, im
  aktuellen Stand. Ein Aufruf eines Werkzeugs, das nicht (mehr) erlaubt ist oder nicht mehr existiert, wird
  abgelehnt. Neue Werkzeuge sieht ein Client, sobald er die Liste neu holt (meist beim Neuverbinden).
- **Anleitung je Sitzung:** Der Anleitungstext (heute `build_instructions`) wird beim Verbindungsaufbau aus dem Stand
  und den Rechten des Nutzers gebildet und nennt **nur** seine Quellen. Er bleibt für die Sitzung, wie er war.
- **Schreib-Werkzeuge** benennen Zweige und Commits nach dem Nutzer (heute: Client).
- **Aufruf-Log (Claude):** bleibt JSONL wie in V1 (`0600`, Rotation, keine Ergebnisinhalte), in beiden
  Betriebsarten; so gibt es nur einen Log-Weg. Neu je Eintrag: `user` und `token` (statt `client`). Die Log-Seite
  liest die letzten Einträge und filtert in Python.

### 5.9 Die Oberfläche

**Aussehen:** wie die Pipeline-App (Nutzer). `app.css`, Seitenleiste mit Einklappen, Formular- und Hinweis-Muster,
Icons und die Sprachumschaltung Deutsch/Englisch werden kopiert und angepasst, nicht geteilt. Marke in der
Seitenleiste (Nutzer): **„Thalamus“** mit dem Zusatz „lokal“, parallel zu „Spine“ in der App (seit Spine `0dea3b2`;
zuerst war „Proxy“ gewählt, dann der neue Name, §5.15). **Logo (Nutzer):** `icon/thalamus-logo.svg`, ein Gehirn in
Seitenansicht mit glühendem Thalamus-Kern, Mint als Standard wie bei Spine; die violette Variante liegt daneben
(`icon/thalamus-logo-violet.svg`), Generator `icon/thalamus_logo.py [mint|violet]`. Die früheren Tor-Icons
(`icon/proxy-logo.svg` mint, `icon/proxy-logo-violet.svg`, Generator `icon/proxy_logo.py`) bleiben als Alternative im
Repo.
Texte in `i18n/{de,en}.toml` wie in der App.

**Seiten**

```
┌ Knowledge · Proxy ─────────────────────────────────────────────────┐
│ Quellen          │ ⚠ team_old entfällt (aus spine.toml), war in 1 Gruppe │
│ Zugänge          │ team_homelab  Wiki       spine.toml  conversational ✓  │
│ Nutzer & Gruppen │ test_install  Hindsight  spine.toml  conversational ✓  │
│ Log              │ facts_wiki    Wiki       eigene      curated        ✓  │
└────────────────────────────────────────────────────────────────────┘
```

1. **Quellen:** alle Quellen des Stands mit Art, Herkunft (eigene Datei oder welche eingebundene), Trust, Zustand
   (bereit, wärmt auf, Fehler aus Aufwärmen oder Wiki-Prüfung), `purpose` und den Werkzeugen. Oben Warnungen und
   Hinweise des Stands (§5.7). Eigene Verbindungen und Quellen anlegen, bearbeiten, löschen. Eingebundene: nur die
   Überschreibung (`trust`, `purpose`, `enabled`, eigenes Token). `[server]`, `[semantic]` und `[search_all]` nur
   anzeigen; die ändert man von Hand (Claude).
   - **Umfang der Formulare (Nutzer: alle Einstellungen, nicht nur der Kern):** Verbindungen vollständig; Quellen
     oben mit dem Kern (Verbindung, eigene und eingebundene zur Auswahl, `bank`/`workspace`, `purpose`, `trust`,
     `enabled`, eigenes Token, bei Wikis der Schreib-`mode`), darunter ein eingeklapptes „Erweitert“ mit allen
     übrigen art-eigenen Schlüsseln (`pull_ttl`, `ignore`, `smoke_query`, `max_changes`, Zeitlimits, `explore`, …).
     **„Erweitert“ wird aus den Config-Modellen der Quellen erzeugt (Claude)**, nicht je Feld von Hand gebaut:
     Feldname, Typ, Vorgabe und eine kurze Hilfe aus dem Modell. So bleibt die Seite ohne Zusatzarbeit vollständig,
     wenn eine Quelle einen Schlüssel bekommt. Ein Feld, das der Vorgabe entspricht, wird nicht in die TOML
     geschrieben (die Datei bleibt kurz).
   - **Vorgaben sichtbar (Nutzer):** Jedes Feld zeigt seine Vorgabe („Vorgabe: 5m“), ein geänderter Wert ist als
     solcher markiert und lässt sich mit einem Klick auf die Vorgabe zurücksetzen (der Schlüssel verschwindet dann aus
     der TOML). Gerade lokal soll man Werte bewusst verstellen können, auch so, dass eine Quelle nicht mehr
     funktioniert (etwa ein Zeitlimit von 1 s); abgelehnt wird nur, was das Modell als ungültig ablehnt.
   - **Upstream-Tokens eingeben (Claude, wie die App):** Ein Feld nimmt das Token entgegen, der Proxy schreibt es nach
     `secrets/<name>-token` (`0600`) und setzt `token_file`. Alternativ lässt sich ein `token_env` angeben. Ein
     gespeichertes Token zeigt die Oberfläche nie wieder an, nur „gesetzt“.
2. **Zugänge:** die Tokens aller Nutzer. „Claude Code anbinden“, „Claude Desktop anbinden“, „Anderer Client“: wählt
   Nutzer und Namen, erzeugt das Token und zeigt es **einmal** zusammen mit dem fertigen Befehl bzw. Schnipsel zum
   Kopieren (§5.12). Danach nur noch Name, Art, erstellt, zuletzt benutzt; Löschen sperrt.
3. **Nutzer & Gruppen:** Nutzer mit `email`, `admin`, Gruppen und eigenen Rechten; Gruppen mit Rechten. Die
   Rechte-Auswahl bietet die Quellen des Stands, `@all`, `@included` und `max_trust`; unbekannte Namen erscheinen
   markiert (§5.5). Lokal ist ein erster Nutzer vorhanden (Claude: angelegt beim ersten Start, Name aus dem Kontonamen
   des Betriebssystems, falls er der Namensregel folgt, sonst `me`), mit `read = ["@all"]`.
4. **Log:** die letzten Aufrufe (Zeit, Nutzer, Token, Werkzeug, gekürzte Argumente, Ergebnis, Anzahl, Dauer), Filter
   nach Nutzer, Werkzeug und Ergebnis, Aktualisieren per htmx.

**Schreiben der TOML durch die Oberfläche (Claude):** Beim Speichern liest sie die Datei frisch, ändert den Block mit
tomlkit (Kommentare bleiben), lädt das Ergebnis probehalber als Config; nur wenn das gelingt, schreibt sie atomar
(Entwurf, dann ersetzen) und baut den neuen Stand. Sonst zeigt sie den Fehler und schreibt nichts. Eingebundene Dateien
schreibt sie nie.

**Wächter, ohne Login (wie die App, `spine_app/web/security.py`):** Host muss `127.0.0.1:<port>` oder
`localhost:<port>` sein; ändernde Anfragen nur mit eigenem Origin bzw. Referer; außer Start-URL, Health-Check und
statischen Dateien nur mit dem Cookie dieses Starts, den nur die Start-URL mit dem Geheimnis der Instanz setzt;
keine Frames. `/mcp` ist davon ausgenommen und prüft wie heute das Bearer-Token.

### 5.10 Lokaler Start und Instanz

- **Instanz-Ordner** `knowledge-proxy` am Ort, den die App für ihren nutzt (`default_home` mit eigenem Namen):
  `~/Library/Application Support/knowledge-proxy`, `%LOCALAPPDATA%\knowledge-proxy`,
  `$XDG_DATA_HOME/knowledge-proxy` bzw. `~/.local/share/knowledge-proxy`. Mit `--config PATH` ist der Ordner dieser
  Datei die Instanz (so kann der Entwickler `kp app` und `kp serve` auf dieselbe TOML richten).
- Inhalt: `knowledge-proxy.toml` (beim ersten Start minimal angelegt: Kommentar, `[server] port`), `knowledge-proxy.db`,
  `secrets/` (`0700`; darin das Geheimnis der Oberfläche), `data/` (Klone, Caches, Aufruf-Log), `logs/`.
- **`kp app [--config PATH] [--include PATH] [--no-browser | --quit | --url]`**, angelehnt an `spine-app`:
  - startet den Proxy auf `127.0.0.1:<port>`, nimmt die Sperre der Instanz und öffnet die Start-URL im Browser;
    läuft er schon, öffnet er nur die Start-URL;
  - `--include PATH` trägt den Pfad ein, falls er fehlt (§5.3);
  - `--url` gibt die Start-URL des laufenden Proxys aus (Exit 1, wenn keiner läuft);
  - `--quit` beendet den laufenden Proxy.
- **Vertrag mit der Spine-Karte (Claude):** genau diese Aufrufe. Die Karte startet `kp app --include <spine.toml>
  --no-browser`, öffnet die Ausgabe von `kp app --url` in einem neuen Tab, zeigt „läuft“ an Exit 0 von `--url` und
  stoppt mit `--quit`. Wie sie den Proxy installiert (`uv tool install`), ist Sache der Pipeline.
- Ein belegter Port ist ein klarer Startfehler („Port 8700 belegt, `[server] port` ändern“); der Port wird nicht
  zufällig gewählt, weil die Clients ihn kennen müssen.

### 5.11 Schreiben in Pipeline-Wikis: nein (Nutzer, 2026-11-25)

Die offene Frage der Vorlage §5.9 ist entschieden: Der Proxy schreibt nicht in Wikis, die die Pipeline führt. Die in
Plan 14 gebaute Verweigerung (`managed_by = "spine"`) bleibt, wie sie ist. Agenten schreiben in eigene Agenten-Wikis
ohne diese Markierung. Eingebundene Quellen haben ohnehin nur den Modus `read`.

### 5.12 Tokens

- **Upstream (Vorlage §5.6):** Lokal nutzt der Proxy das Token der eingebundenen Verbindung mit; eine Quelle kann ein
  eigenes Lese-Token setzen (§5.2). Im Container gibt es keine eingebundene Datei, jede Verbindung hat dort ihr
  eigenes Token. Clients sehen nie ein Upstream-Token.
- **Client-Tokens:** 32 Zufallsbytes, gespeichert nur als SHA-256 (wie V1).
- **Anbinde-Schnipsel**, mit dem einmal gezeigten Token:
  - Claude Code: `claude mcp add-json knowledge-proxy '{"type":"http","url":"http://127.0.0.1:<port>/mcp","headers":{"Authorization":"Bearer <token>"},"timeout":600000}'`
    (10 Minuten wie heute im README; Art `claude_code`, kein `wait`).
  - Claude Desktop: der Block für `claude_desktop_config.json` mit `npx mcp-remote http://127.0.0.1:<port>/mcp
    --allow-http --header "Authorization:${KP_AUTH}"` und `env: { KP_AUTH: "Bearer <token>" }` (das Muster aus V1);
    Art `claude_desktop`, `wait = "40s"` als Vorgabe (Desktop bricht nach 60 s ab). Mit dem Hinweis, dass Claude
    Desktop die Datei beim Beenden neu schreibt: erst beenden, dann einfügen. Braucht Node (`npx`).
  - Anderer Client: URL und Header.
  - Die Befehle passen zum Betriebssystem, auf dem der Proxy läuft (PowerShell unter Windows).

### 5.13 Windows

Was Plan 14 gebaut hat, bleibt (git-Prozesse beenden, Schreibschutz beim Löschen, `core.longpaths`, `fchmod`). Neu
für V2: Instanz-Ordner in `%LOCALAPPDATA%`, Sperre der Instanz mit `msvcrt` (wie die App), Dateiüberwachung per
Zeitstempel (§5.7), Browser öffnen mit `webbrowser`, Befehle in §5.12 für PowerShell. Weiter „gebaut, nicht
erprobt“, bis ein Tester unter Windows es im Prototypen-Lauf ausprobiert; die Doku sagt das.

### 5.14 Später, im Design bedacht

- **Container mit Oberfläche:** Login nur für Nutzer mit `admin`; Passwort-Hashes in der Datenbank; Sitzungs-Cookie
  statt Start-URL; die Oberfläche hinter TLS (nginx wie heute bei Hindsight). Stille Nutzer melden sich nicht an.
  Bis dahin: `kp serve` im Container, Zugänge als `[clients.*]`.
- **Austauschbare Prüfung:** Die Prüfung „Token → Nutzer und Rechte“ (§5.5) ist die Stelle, an der später weitere
  Wege dazukommen, ohne das Rechte-Modell zu ändern:
  - Entra-JWT prüfen (OpenWebUI im Modus *OAuth*): `email` bzw. eine Entra-ID am Nutzer ordnet zu; braucht eine
    App-Registrierung im Entra-Tenant der Organisation.
  - Ein eigener OAuth-2.1-Autorisierungsserver für Claude-Remote-Connectors.
  - OpenWebUI im Modus *Session* (das Sitzungstoken bei OpenWebUI prüfen).
- **Nutzer erzeugen eigene Tokens:** braucht Login für Nicht-Admins; das Modell (Tokens gehören Nutzern) trägt das.
- **Prototypen-Lauf:** LiteLLM vor dem Proxy, ein Proxy-Nutzer je Team, ohne neue Mechanik im Proxy.
- **News-Radar** (Vorlage §5.11): eigener Dienst, nicht Teil des Proxys.

### 5.15 Name: Thalamus (Nutzer, 2026-11-25)

Spine sammelt die Informationen fürs Gehirn; der Thalamus ist dort die Schaltstation, die Signale an das zuständige
Areal weiterleitet und filtert, was durchkommt („thalamic gating“): ein Endpunkt, Routing auf die Quellen, Rechte.
„Proxy“ war zu allgemein. Umbenannt wird **komplett** (Nutzer):

| Bisher | Neu |
|---|---|
| Python-Paket `knowledge_proxy`, Projekt `knowledge-proxy` (`pyproject.toml`) | `thalamus` |
| CLI `kp` (`kp serve`, `kp app`, `kp token new`, …) | `thalamus` (`thalamus serve`, `thalamus app`, …) |
| MCP-Servername `knowledge-proxy` (`[server] name`; Clients sehen `mcp__knowledge-proxy__…`) | `thalamus` (`mcp__thalamus__…`) |
| `knowledge-proxy.toml`, `knowledge-proxy.db`, Instanz-Ordner `knowledge-proxy` | `thalamus.toml`, `thalamus.db`, `thalamus` |
| Umgebungsvariablen `KP_CONFIG`, `KP_DATA_DIR` | `THALAMUS_CONFIG`, `THALAMUS_DATA_DIR` |
| Oberfläche, README, Beispiel-Config, Image-Name im README | Thalamus |

- **Gleich bleiben** die Werkzeugnamen selbst (`facts_wiki_search`, `memory_search_all`, `fetch_result`, …) und der
  Endpunkt `/mcp`; nur das Präfix, das ein Client vor die Werkzeuge setzt, folgt dem Servernamen.
- Der Vertrag mit der Spine-Karte (§5.10) lautet damit `thalamus app [--include PATH] [--no-browser | --quit | --url]`.
- Nicht Teil dieses Schritts: das Umbenennen des git-Repos auf der Forge und der Ordner auf der Platte (Sache des
  Nutzers); die Configs der Clients (Claude Desktop, Claude Code, Hermes) passt man beim Wechsel auf V2 ohnehin neu an.

## 6. Rahmen

- **Branch (Vorlage, Nutzer):** V2 entsteht auf einem eigenen langlebigen Branch `v2/develop` (Claude: Name wie in der
  Pipeline). `main` bleibt V1 und läuft auf dem Mini weiter. Merge und Push nur nach Rückfrage.
- **Keine Migrationshilfen:** kein Loader für die V1-Config, kein Import von V1-Clients.
- **Gemeinsamer Vertrag:** die Schlüssel von `[wikis.*]` und `[hindsight.*]` und das Paar `hindsight`/`bank` in
  `[sinks.*]`. Der Proxy hält eine Kopie von Spines `spine.toml.example` (Stand `v2/develop` beim Bau, mindestens
`630cb79`) unter `tests/fixtures/` und prüft im Test,
  dass sie eingebunden (mit allen kommentierten Schlüsseln einkommentiert, wie Spines eigener Test) die erwarteten
  Quellen ergibt. Weicht Spine ab, fällt es auf, sobald die Kopie erneuert wird.
- Die Projekte importieren einander nie; Python 3.14; Alles in der TOML bleibt ohne Oberfläche verständlich und von
  Hand änderbar.
- KISS: keine Sonderfälle ohne Bedarf. Wo die Oberfläche etwas nicht kann (`[semantic]`), bleibt die Hand-Bearbeitung.

## 7. Reihenfolge (Vorschlag)

Eine Spec, drei Pläne, alle auf `v2/develop`:

1. **Config und lebender Stand, ohne Oberfläche,** am Ende die Umbenennung in Thalamus (§5.15): neue TOML (§5.2), `include` (§5.3), abgeleitete Quellen (§5.4),
   Rechte-Modell mit `[clients.*]` (§5.5), Stand und Umschalten (§5.7), MCP-Seite (§5.8). Ergebnis: `kp serve` mit
   V2-Config; der Nutzer kann damit lokal entwickeln.
2. **Lokale Oberfläche:** `kp app`, Instanz, Wächter, Datenbank (§5.6, §5.10), die vier Seiten (§5.9), Anbinden
   (§5.12).
3. **Doku und Feinschliff:** README und `config.example.toml` neu, Windows-Hinweise (§5.13).

Danach, nicht Teil dieser Spec: die Karte „Agenten-Zugang“ in der Pipeline-App (Pipeline-Repo); der Umbau auf dem
Mini (V2 mit `kp serve` und `[clients.*]`, einmalig von Hand, Clients bekommen neue Tokens); Login im Container.

## 8. Dem Builder überlassen

- Wie der lebende Stand in FastMCP eingehängt wird (eigener Provider, Middleware, `remove_tool`), solange §5.8 gilt.
- Wie ein Stand den Vergleich seiner Quellen ausdrückt (Hash der wirksamen Einstellungen o. Ä.).
- Ob und wie oft „zuletzt benutzt“ eines Tokens geschrieben wird (etwa höchstens einmal pro Minute).
- Ob eine Sitzung bei einer Änderung `tools/list_changed` bekommt, wo FastMCP das erlaubt.
- Tabellen und Spalten der Datenbank.
- Wie viele Log-Einträge die Log-Seite liest.
- Aufteilung der Module; die Grenze `core` / `sources` / `interfaces` aus V1 bleibt.

## 9. Claudes Entscheidungen im Überblick

Zum Prüfen beim Lesen: Ablehnung „eine Instanz je Nutzer“ (§4.1); Starlette statt Flask, `jinja2` und `tomlkit` als
neue Abhängigkeiten (§4.3); `[lightrag.*]` als Verbindung (§5.2); nur `http(s)`/`file` als `repo_url` (§5.2);
Strenge eigene Datei, Nachsicht eingebundene (§5.2, §5.3); eigene Quellen auf eingebundenen Verbindungen, deren
Wegfall nur warnt (§5.2); eine verdeckte eingebundene Wiki bleibt Quelle auf der eigenen Verbindung (§5.3); `include`
als Liste, `--include` statt Schreiben durch
die App (§5.3); die `purpose`-Vorlagen (§5.4); `@all`/`@included`, Schreiben schließt Lesen ein, Scopes entfallen,
`memory_search_all` für jeden Leser (§5.5); Prüfung alle 2 s (§5.7); Aufruf-Log bleibt JSONL (§5.8); Seiten, erster
Nutzer, `[server]`/`[semantic]`/`[search_all]` nur von Hand, „Erweitert“ aus den Modellen erzeugt, Upstream-Tokens
per Einfügen nach `secrets/` (§5.9); Port 8700 fest, Vertrag mit der Karte (§5.10);
Branch-Name `v2/develop` (§6).
