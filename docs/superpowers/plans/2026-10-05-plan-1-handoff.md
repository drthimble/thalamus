# Übergabe: knowledge-proxy (Stand 2026-10-15, `hindsight_explore`: gemessen, Umbau zurückgenommen)

Für die nächste Session. Specs: `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md`,
`docs/superpowers/specs/2026-10-06-slow-tool-tickets-design.md`. Pläne in Reihenfolge:
`docs/superpowers/plans/2026-10-06-plan-1b-slow-tool-tickets.md`, dann
`2026-10-05-plan-2-wiki-source.md`, dann `2026-10-05-plan-3-wiki-format-v2.md`, dann
`2026-10-12-plan-4-wiki-write-tools.md`, dann `2026-10-12-plan-5-wiki-check.md`, dann
`2026-10-13-plan-6-lightrag.md` (umgesetzt, gemergt und gepusht; „Stand Plan 6“ unten), dann
`2026-10-13-plan-7-hardening.md` (umgesetzt und gemergt; „Stand Plan 7“ unten), dann
`2026-10-13-plan-8-search-all.md` (umgesetzt; „Stand Plan 8“ unten).

## Nächste Schritte

**Reihenfolge (User, 2026-10-07, ergänzt 2026-10-12):** 1. ~~Wiki-Write-Tools~~ (umgesetzt, in Betrieb) →
1b. ~~Wiki-Check~~ (umgesetzt, Plan 5; unten) → 2. ~~LightRAG als Quelle~~ (umgesetzt und im Abschluss-Review geprüft,
Plan 6, gemergt und gepusht; in Betrieb seit 2026-10-13, die Härtung folgt mit dem Container, unten „Stand Plan 6“) →
2b. ~~`memory_search_all`~~ (umgesetzt und am 2026-10-14 in Betrieb genommen, Plan 8; unten „Stand Plan 8“, der Entwurf unter
„Stand Etappe 2b“) → 3. Websuche, ausgelagert
ins eigene Projekt `knowledge-radar` (User, 2026-10-13; Entwurf und Übergabe dort in `docs/`), im Proxy bleibt nur die
Anbindung als Upstream → 4. ~~Container~~ (Plan 2, Task 13, Schritt 7, dazu die Härtung; erledigt 2026-10-14, unten
„Stand Etappe 4“) → 5. ~~Config-Feintuning `[semantic]` erst nach dem Container~~ (zurückgestellt 2026-10-14, unten
„Stand Etappe 5“).
Jede neue Etappe startet in einer neuen Session; vor dem ersten Task fragen.

**Reihenfolge jetzt:** Etappe 5 ist am 2026-10-14 bewusst zurückgestellt (unten „Stand Etappe 5“); die Werte bleiben.
Keine Etappe fest geplant. Kandidaten (vor dem ersten Schritt fragen): die Anbindung von `knowledge-radar` als
Upstream, sobald es dort so weit ist, und die offenen Punkte der Pläne 6 bis 8.

**Stand `hindsight_explore` (2026-10-15):** Die Ausgabe (~66–95k Zeichen, in Claude Code als Datei) bleibt, wie sie
ist. Gemessen per Wegwerf-Spike (Scores in `meta`) mit drei Fragen: Hindsights `max_tokens` füllt auf (lange, oft
aktuelle Observations fallen, kurze Dubletten rücken nach, z. B. neunmal „The Mac Mini runs Apple Container.“); ein
Schnitt nach Rang oder eine relative Schwelle `min + f·(max − min)` verlor bei halbierter Größe die meisten wichtigen
Memories (Rang 15–25), die Schwelle misst zudem nur die Streuung; Dubletten-Filter im Proxy brachte 2–9 %; Fragen
statt Stichwort-Queries halfen nur, wenn die Frage das Thema genau trifft. Ein Umbau ohne Deckel
(`explore.prefer_observations`, Reißverschluss nach Rang, `meta.query`/`meta.score`; `d5221b5`, `fa2fc66`) lief live
und wurde auf Wunsch des Users zurückgenommen (Revert): wenig Gewinn für mehr Code, und `prefer_observations` blendet
Welt-Fakten hinter veralteten Observations aus (Q2: „von Podman auf Apple Container gewechselt“ weg, eine Observation
aus der Podman-Zeit auf Rang 1; Q3: „immer Opus“ auf Rang 3, die neuere Sonnet-Regel auf Rang 78). Observations
untereinander bleiben redundant (Q3: 33-mal dieselbe Vorliebe). `explore.prefer_observations` allein kam am
2026-10-16 auf Wunsch des Users zurück (Default `true`, Spec §8 Schritt 2): Arbeitsteilung explore = Überblick aus
Observations, `hindsight_recall` = einzelne, auch neueste Fakten; Hindsight dedupliziert Observations teilweise,
Fakten bewusst nicht. Folgefrage Zeitstempel, per zweitem Spike geklärt:
`meta.date` (`occurred_start`, sonst `mentioned_at`) ist bei Observations der Anfang des abgedeckten Zeitraums,
`mentioned_at` ihre letzte Überarbeitung; deshalb tragen Observations jetzt `meta.updated` (Spec §8). Alt gegen neu
gewichtet der Agent: Wie stark das Alter zählt, hängt an Frage und Thema. Danach (2026-10-15, auf
Wunsch des Users): Die JSON-Form (`structuredContent`, die Claude Code dem Modell gibt) lässt leere Item-Felder weg
wie der Textblock: `title`/`url`/`meta` nur gefüllt, `synthesized` nur `true`, `trust` nur, wenn er vom Quell-Trust
abweicht (spart 8–13 % eines Hindsight-Ergebnisses; Spec §5).

**Wiki-Front-Matter (2026-10-14, `20d57bc`, in `main`):** Schreibende Wiki-Tools setzen `updated: <heute>` selbst: jede
Seite, deren Bytes ein `put` oder `edit` ändert, nach der letzten Änderung, auch über Moves hinweg (`page.with_updated`).
Das Datum kostet keine eigene Änderung im 20er-Limit, Agents müssen die Zeile nicht kennen. Auslöser: Der erste echte
`facts_wiki_propose` (11 Seiten) ließ `updated` stehen, 11 Extra-Edits hätten das Limit gesprengt. `<wiki>_read` liefert
die ganze Datei samt Front Matter (Listenfelder wie Tags waren unsichtbar, ein `put` verlor sie). Wirkt auf dem Mac
Mini erst mit einem neu gebauten Image.

**Stand Etappe 5, Config-Feintuning (2026-10-14):** Entscheidung des Users: erst einmal so laufen lassen. Der Reranker
ist jetzt schnell, weil extern (vLLM bge-reranker-v2-m3 hinter LiteLLM); der User will bei Bedarf zum langsameren
zurückwechseln können. Die heutigen Werte (`rerank_candidates = 20`, `rerank_max_chars = 1000`, `[search_all]` 20 s /
15 s / 64 Texte, Hindsight `timeout` 60 s) lassen Platz für einen langsameren Reranker und passen auch zum schnellen; ein
Feintuning auf den schnellen hätte den Rückweg erschwert (größere `rerank_max_chars` brauchen am llama-server ein
größeres `-ub`/`-b`). Hindsight und LightRAG reranken über ihre eigene Config mit demselben Dienst (User), deshalb
bleiben auch die Hindsight-Timeouts des Proxys. Nichts gemessen, kein Code. Doku: README „Operations notes“ → „Switching
the reranker“ (was beim Wechsel zu ändern ist: `rerank_url`, Key, `rerank_model`; `source_min_score` hängt an der Skala
des Rerankers, vLLM/LiteLLM 0–1, llama-server Rohwerte bis ins Negative: beim Wechsel streichen oder neu setzen; die
Wiki-Suche nutzt nur die Reihenfolge), dazu eine Kommentarzeile bei `source_min_score` in `config.example.toml`.
- ~~**Offen, Kandidat:** `hindsight_explore` liefert ~75.000 Zeichen~~ (Etappe 4): entschieden 2026-10-15, kein
  Deckel, Umbau probiert und zurückgenommen (oben „Stand `hindsight_explore`“).

**Stand Etappe 4, Container (2026-10-14):** Der Proxy läuft auf dem Mac Mini unter Apple Container (dort Image
`knowledge:latest`, Container `knowledge`, Volume `knowledge_data`, LAN-Port 30010; die README behält neutrale Namen),
Claude nutzt ihn (`http://192.0.2.10:30010/mcp`). Kein Code; Doku in README („Deployment“, Härtungs-Checkliste) und
Spec §14/§15. Mit dem User, er führte die Befehle auf dem Mini aus:
- **Schritt 7:** `container exec knowledge env KP_DATA_DIR=/tmp/kp-smoke kp smoke` gegen die echten Upstreams: alle OK
  (Hindsight 2,5 s, 45 Treffer; `facts_wiki` 69 Seiten, 229 Abschnitte, Rerank ohne Warnung; `agent_wiki`; `stories`
  2 Dokumente). Hindsight und LightRAG per Containername über das interne Netz, Forgejo, TEI und Reranker über Egress.
  SQLite 3.53.4 mit FTS5-Trigram. `--init` unter Apple Container: PID 1 `.cz-init`, `kp` PID 2, keine Zombies. Volume:
  alles uid 10001, `calls.jsonl` 0600, `lost+found` (ext4) gehört root, harmlos; der `chown` aus der README war nötig
  (57d922a). Der eigene `KP_DATA_DIR` lässt die Spiegel des Servers in Ruhe (jetzt so in der README).
- **Härtung** (Plan 6 Task 6 Schritt 5, README-Checkliste): Vorher waren LightRAG (20005) und Hindsight (30007) aus dem
  LAN erreichbar (vom Laptop geprüft, `/health` 200). Jetzt `-p 127.0.0.1:20005:9621` (die LightRAG-WebUI nutzt der User
  lokal auf dem Mini) und `-p 127.0.0.1:30007:8888` (die Knowledge-Pipeline läuft nativ auf dem Mini); aus dem LAN
  beide ohne Verbindung, der Proxy ohne Token 401. Hindsights Webinterface (20008, lokal) spricht die API im eigenen
  Container an (`HINDSIGHT_CP_DATAPLANE_API_URL`, Default `http://localhost:8888`, Doku 0.9), braucht 30007 also nicht.
  Keys von Hindsight und LightRAG rotiert, `WHITELIST_PATHS=/health` bestätigt (`/api/tags` ohne Key 403).
- **Forgejo:** Der Smoke warnte erst „the token's user has admin rights“, obwohl `forge.api_url` (`tcgoellnitz/facts`)
  und Karl (Write, restricted, kein Site-Admin) stimmten; welcher Token auf dem Mini lag, ist nicht geklärt. Der User
  hat für Karl einen neuen Token angelegt (beide Repos, schreibend), danach Smoke ohne `forge`-Zeile. `main` von
  `facts` ist für Karl gesperrt; im Agenten-Wiki (`direct_write`) muss Karl auf `main` pushen dürfen.
- **Proben über den Proxy auf dem Mini (Claude, Client `desktop`):** alle Lese-Tools (`hindsight_recall`, `_reflect`
  16 s, `_explore` 89 Einträge; `stories_documents`, `_search` naive, `_ask` mix; `<wiki>_check` beide: Facts 0 Fehler,
  16 Warnungen, Agenten 0/0; `memory_search_all` „Auf welchem Port läuft LiteLLM?“ mit dem `ports.md`-Fenster, Score
  0,66). Schreiben: Probe-Commit ins Agenten-Wiki (`d8123227a2`, sofort lesbar) und wieder gelöscht (`cec81442dd`);
  Probe-PR facts#4 (Branch `kp/desktop/2026-10-14-probe-…`), der User schließt ihn und löscht den Branch. Der Client
  `desktop` auf dem Mini hatte erst kein `facts_wiki:write` (bewusst); für die Proben hat der User es ergänzt.
- **Stolperstein Claude Desktop:** Die App schreibt `claude_desktop_config.json` beim Beenden zurück; eine Änderung
  während sie läuft, geht verloren. Erst ⌘Q, dann ändern, dann starten. Der alte direkte Hindsight-Eintrag ist raus.
- **Bewusst offen:** `HINDSIGHT_API_MCP_ENABLED_TOOLS` (der User erweitert den Proxy dort wahrscheinlich noch). Der
  native `kp serve` auf dem Laptop erreicht nach Härtung und Rotation weder Hindsight noch LightRAG, und sein Wiki-Token
  ist gelöscht (nur für Entwicklungsläufe relevant). `hindsight_explore` liefert ~75.000 Zeichen, mehr als Claude Code
  inline zeigt (landet in einer Datei); entschieden 2026-10-15: bleibt so (oben „Stand `hindsight_explore`“). In `homelab/ports.md` (Inhalt des Users) nennt die
  Zeile Hindsight 30007 noch „LAN / Hermes“; den Port des Proxys hat der User korrigiert.

**Stand Plan 8 (2026-10-14):** Etappe 2b ist umgesetzt: `memory_search_all` (Spec §11a, dem Code nachgezogen). Die Umsetzung
entstand im Branch `claude/agitated-dijkstra-2239de` (Worktree, Basis `main` = `c18e907`, 640 passed). **688 passed**, 43,6 s
(vorher 640 passed, 42 s; die 683 des Plans plus 2 aus `rerank_model` auf `main` plus 1 Regressionstest des Review-Fixes
plus 2 Tests des Robustheits-Commits).
Gegen echte Dienste lief nichts (nur Fakes); die erste echte Probe war Task 7 (User, 2026-10-14, unten).
- **Task 7, Inbetriebnahme (User, 2026-10-14, gegen die echten Dienste):** Pro Aufruf ~60–80 Kandidaten (Facts-Wiki 10,
  Agent-Wiki 3, Hindsight 16–21, LightRAG `mix` 12–51) gegen `rerank_texts = 64`: ein Fenster je Treffer, bisher immer das
  erste. Zeiten: Rerank von 64 Texten 0,29–0,42 s; je Quelle Wiki 0,26–0,34 s, Hindsight 1,6–2,0 s (`recall` 3,3 s in
  `kp smoke`), LightRAG 4,3–8,1 s. Scores (vLLM bge-reranker-v2-m3 über LiteLLM) 0–1: Relevantes 0,14–0,98, Fremdes
  (Romanstellen, Wiki-README) 0,00–0,02; ein anderer Reranker (llama-server) kann Rohwerte bis ins Negative liefern.
  Befunde: Für „Auf welchem Port läuft LiteLLM?“ kam `homelab/ports.md` (die Zeile „20003 | LiteLLM“ steht im langen
  Abschnitt) mit dem ersten Fenster, dem Tabellenkopf, Score 0,02, Rang 21; Hindsights viele kurze Aussagen füllten in
  jeder Probe alle zehn Plätze, der kuratierte Wiki-Fakt kam nie vor. Verworfen: die Fenster per Embedding wählen
  (~230 ms je 1.000-Zeichen-Fenster auf dem TEI, 64 Fenster 15 s). Entscheidungen des Users: `timeout`, `rerank_timeout`
  und `rerank_texts = 64` bleiben (der Proxy soll auch mit einem langsamen Reranker laufen); `source_min_score = 0.1` in
  seiner Config; dazu zwei Commits: ein langer Treffer behält die Fenster mit den meisten Query-Wörtern statt der ersten
  (ein Wort zählt umso mehr, in je weniger Fenstern des Treffers es steht, eines in jedem Fenster nichts: „Port“ stand in
  fünf von sieben Fenstern von `homelab/ports.md`, „LiteLLM“ in einem; der Review fand es), und die optionale
  Sichtbarkeitsgarantie `source_min_score` (Spec §11a, Plan „Abweichungen nach Review“), +12 Tests, **718 passed**.
  Zweite Probenrunde damit (2026-10-14): „Auf welchem Port läuft LiteLLM?“ zeigt `homelab/ports.md` mit dem Fenster der
  Zeile „20003 | LiteLLM“, Score 0,66 statt 0,02, über `source_min_score` auf Platz 5 neben vier Hindsight-Treffern;
  bei „Was weiß ich über Sauerteig?“ bleibt das beste Wiki-Fenster bei 0,04 (Rezeptschritte passen für den Reranker
  schlecht zur Frageform), Unpassendes lag bei 0,00–0,02; der User lässt 0,1.
  Beobachtung für den User (Inhalt, nicht Code): Drei Facts-Wiki-Seiten tragen den Titel „Saurer
  Franzose“ (`kitchen/bread/saurer-franzose.md`, `jaehzorniger-franzose.md`, `saure-stueuetkes.md`).
- Reviews: Jeder Task 1 bis 5 hatte Spec-Review (Sonnet) und Code-Review (Opus für Task 3 und 5, sonst Sonnet), alle
  bestanden. Der einzige Fund, der Code geändert hat (Task 3, Important, `8a578a6`): Wurde der Aufrufer während des
  Fan-outs abgebrochen, loggte asyncio für schon gescheiterte Quellen „Task exception was never retrieved“; `_ask` holt
  jetzt jede Exception ab, dazu ein Regressionstest. Der Abschluss-Review des ganzen Branches (Opus, 2026-10-14) ist
  erledigt: „mit Korrekturen“, kein Critical. Ein Important, eine Testlücke: Kein Test prüfte, dass die Fan-out-Quellen nach
  `timeout` oder beim Abbruch des Aufrufers wirklich abgebrochen werden; behoben im Folge-Commit nach dem Abschluss-Review
  (`StubbornSource` hält den Abbruch fest, Mutationsprobe `task.cancel()` → `pass` rot), dazu fünf Doku- und Wortlautzeilen.
  Testzahl danach unverändert 686.
- Robustheits-Commit (vom User am 2026-10-14 aus den zurückgestellten Review-Funden freigegeben, +2 Tests, Mutationsprobe
  rot): Die Umwandlung der Treffer läuft im Task der Quelle, eine Quelle mit kaputten Treffern scheitert allein
  (`<name>: failed`) statt den ganzen Aufruf zu kippen; ein Treffer ohne Titel und Text entfällt (nie `""` an den Reranker);
  der Test der Argumentgrenzen prüft den Fehlertext.
- Abweichungen vom Plan-Text (sechs, Details im Plan unter „Abweichungen nach Review“): `rerank_model` und die allgemeine
  Reranker-Formulierung aus `a9b7002` (+2 Tests), der Review-Fix (+1 Test), in Task 6 zwei Spec-Zeilen (§4, Abhängigkeiten)
  über den Auftrag hinaus, der Robustheits-Commit (+2 Tests) und die Änderungen nach Task 7 (Fenster nach Query-Wörtern,
  `source_min_score`; +12 Tests auf `main`).
- **Bewusst offen** (Minor aus den Reviews, nicht behoben; eine Auswahl mit Details steht im Plan unter „Abweichungen nach
  Review“): Randfälle in `core/search_all.py`, Wortlaut von Tool-Beschreibung und Warnungen, Platzierung von `search_hits`
  in den Quellen, Absicherung von Start und Stopp in der Verdrahtung, schwache oder fehlende Asserts. Dazu „Bewusst nicht im
  Plan“: Anreicherung, `score`-Schwelle auf die Ergebnisse (stattdessen `source_min_score`, oben), `mode` pro LightRAG-Instanz, eine Zeile in `kp smoke`, ein
  Deckel für riesige Kandidatentexte, der eigene Rerank der Wiki-Suche im Fan-out, die Doku-Diät; `pytest-xdist`: nein.

**Stand Etappe 2b, `memory_search_all` (2026-10-13):** Mit dem User entworfen (Brainstorming 2026-10-13), Spec §11a
(dazu §3, §4, §5, §6, §7, §8a, §16.23–25, §17, §19) und Plan 8 (`docs/superpowers/plans/2026-10-13-plan-8-search-all.md`).
Der Plan-Code stammt aus einem grünen Prototyp; der Plan-Text ist Task für Task rot/grün auf einer frischen Kopie
nachgespielt (638 → 638 → 641 → 665 → 668 → 683 → 683 passed), das Ergebnis ist Datei für Datei gleich dem Prototyp.
Entschieden:
- **Rolle:** Einstieg, wenn nicht erkennbar ist, welche Quelle eine Frage beantwortet; passt eine Frage erkennbar zum
  `purpose` einer Quelle (Bücher → LightRAG, ausdrücklich Langzeitgedächtnis → Hindsight, harter aktueller Fakt →
  Facts-Wiki), geht der Agent direkt dorthin. Kein Router, die Tools der Quellen bleiben.
- **Ansatz A:** optionales Protokoll `Searchable` (`search_hits`) pro Quelle, Logik in `core/search_all.py`; der
  Reranker-Client zieht nach `core/semantic.py` (mit `semantic_client`). „Nicht alle User dürfen alles“: eigener Scope
  `memory:read`; gefragt werden nur Quellen mit `<quelle>:read` des Clients; Treffer, Warnungen und Log nennen nur
  diese.
- **Config:** optionale Sektion `[search_all]` mit handgepflegtem `purpose` (wie die Quellen), `timeout` (20 s pro
  Quelle), `rerank_timeout` (15 s) und `rerank_texts` (64), alles konfigurierbar für einen langsamen Reranker; braucht
  `[semantic]`. Mehr als 40 s sind für den User in Ordnung, wenn die Treffer dadurch besser werden.
- **LightRAG im Modus `mix`** (Wunsch des Users; Entitätsbeschreibungen beantworten Überblicksfragen zu Büchern besser
  als Prosa): Budget der Config (8.000), gekürzt im Proxy. Preis: jede Frage über `memory_search_all` erreicht
  LightRAGs LLM (§16.25). Textstellen ohne Datum.
- **Fenster per Reranker** mit Deckel `rerank_texts` (die längsten Treffer verlieren zuerst Fenster, welche: siehe Task 7 oben),
  `meta.score` sichtbar, Fallback in Trust-Reihenfolge; Daten unter ihren eigenen Schlüsseln (`updated`, `date`,
  `indexed`).
- **Nicht in v1:** Anreicherung (Auslöser: Call-Log), `score`-Schwelle (stattdessen `source_min_score`, siehe Task 7 oben), `mode` pro Instanz.

**Plan 7, Härtung nach dem Projekt-Review (2026-10-13):** Drei Reviewer (Komplexität, Bugs/Sicherheit, Tests/Doku)
haben das ganze Projekt geprüft: Code dem Zweck angemessen (3.764 logische Zeilen gegen ~2.100 geplant, gleichmäßig
verteilt), kein kritischer Sicherheitsfund, ein wichtiger: `<wiki>_search` begrenzte die Zahl der Wörter, nicht ihre
Länge (ein Agent mit `:read` blockierte mit überlangen Wörtern die Event-Loop). Der User hat Paket 1 (Härtung,
Testlücken, Beispiel-Config) und Paket 3 (gemeinsame Helfer im Core) beauftragt; daraus ist Plan 7
(`docs/superpowers/plans/2026-10-13-plan-7-hardening.md`, aus einem Prototyp rot/grün nachgespielt: 628 → 637 passed)
geworden, vom User freigegeben, Subagent-driven umgesetzt und gemergt (siehe „Stand Plan 7“ direkt darunter).
`pytest-xdist`: nein (User). Offen beim User: die Doku-Diät aus dem Review (Pläne archivieren, Übergabe kürzen, Spec
entschlacken).

**Stand Plan 7 (2026-10-13):** Plan 7 ist umgesetzt und gemergt. Er entstand im Branch
`claude/xenodochial-mcnulty-3b9495` (Worktree, Basis war `c6edd61`, darauf der Plan `d97b042` und die Übergabe
`7e21182`). **637 passed**, 40,3 s (vorher 628 passed, 41,9 s). Nachtrag zum Merge: gemergt als `9780434` (Merge-Commit
auf `399536d`, keine umgeschriebenen SHAs), danach 637 passed auf `main`.
- Anlass: Projekt-Review vom 2026-10-13, drei Reviewer (Komplexität, Bugs/Sicherheit, Tests/Doku). Urteil: Code dem Zweck
  angemessen, kein kritischer Sicherheitsfund, ein wichtiger Fund (I-1): `<wiki>_search` begrenzte die Zahl der Wörter,
  nicht ihre Länge.
- Umgesetzt, Paket 1 (Härtung, Testlücken, Beispiel-Config): Die Wiki-Suche kürzt jedes Wort auf 64 Zeichen (`7392d33`;
  das Quellen-README der Wiki nennt die Kürzung, `3d67d18`), der Hindsight-HTTP-Client ignoriert Proxy-Einstellungen aus
  der Umgebung und folgt keinen Redirects, und ein Test sichert, dass sein Token nie im Log steht (`5e7ad63`); dazu
  Tests für die echte Drift-Schleife, den Lock-Wächter ohne Versions-Pin und den git-Header, der nie im Log steht
  (`9179dcb`); die Beispiel-Config gibt jeder Quelle einen Leser (`stories:read`), und das README nennt `check`
  (`37ab147`).
  Paket 3 (gemeinsame Helfer): `elapsed_ms`, `describe`, `one_line`, `parse_section` und `section_secret` im Core ersetzen
  die Kopien in den drei Quellen, der CLI und dem Server (`77bdff6`).
- Reviews: Jeder Task 1 bis 5 hatte Spec-Review (Sonnet) und Code-Review parallel (Opus für Task 1, 2 und 5, Sonnet für
  Task 3 und 4). Alle: Spec bestanden, Code „Approved“, kein Critical, kein Important, also keine Fix-Runden. Mutationsproben
  wie im Plan (Task 2: 1 failed, Task 3: 2 failed). Das Opus-Review von Task 5 verglich alten und neuen Code direkt: 284
  `build()`-Fälle ohne Unterschied in Fehlertyp, Text und Verkettung. Abschluss-Review des ganzen Branches (Opus): „mit
  Korrekturen“, kein Critical, ein Important (die Übergabe war gegenüber `main` veraltet und mehrdeutig), behoben in der
  Fix-Welle (`a0d376d` und `01263f0`): `parse_section` generisch, die Token-im-Log-Tests prüfen ab INFO, §9.3 und §8
  genauer.
- Abweichungen vom Plan-Text (drei; Details im Plan unter „Abweichungen nach Review“, dort als vierter Eintrag die
  Fix-Welle): der zusätzliche Commit `3d67d18` (Quellen-README der Wiki), ein Prüfbefehl in Task 5, der nicht leer sein
  kann, und ein sichtbarer Text, der sich doch ändert: `kp smoke` druckt für eine Quelle, deren `smoke()` eine Exception
  ohne Meldung wirft, jetzt „smoke raised X“ statt „smoke raised X: “ (`describe` in `cli.py`; bewusst so gelassen, der
  Pfad greift nur, wenn eine Quelle gegen „smoke wirft nie“ verstößt, und kein Test prüfte die Zeile; seit `c5a0ef7`
  prüft einer sie). Alle anderen Texte (Smoke-Details, `ConfigError`, Logs) sind gleich.
- Review-Funde der Umsetzung (alle „Minor“; zwei behob die Fix-Welle, sie sind gestrichen; was `c5a0ef7` nach dem Merge
  behob, ist als behoben markiert; der Rest ist offen), nach Thema:
  - Wiki-Suche (`sources/wiki/index.py`): Die Dedupe der Wörter ist case-sensitiv; 32 Schreibvarianten desselben
    64-Zeichen-Worts sind der schlimmste Fall (gemessen 0,37 s und +59 MB auf 1.500 Abschnitten; er wächst linear mit dem
    Index, §9.3); kein Test pinnt „Satzzeichen weg, dann kürzen“; ein Wort über 64 Zeichen trifft auch Seiten, die nur die
    ersten 64 teilen (§9.3 nennt die Kürzung und den Aufwand).
  - Hindsight-Client (`sources/hindsight/upstream.py`, Tests): ~~`trust_env=False` ignoriert auch `SSL_CERT_FILE` und
    `SSL_CERT_DIR` (eine private CA gehört dann in den System-Trust-Store; Docstring und Spec nennen nur Proxies)~~
    (behoben nach dem Merge, `c5a0ef7`: Docstring und Spec §8 nennen es); der Redirect-Test prüft ein Attribut statt eines
    Redirects; `**_` würde ein künftiges sicherheitsrelevantes Argument von FastMCP still verwerfen (FastMCP ist auf
    `<4.1` begrenzt, der Lock hält 4.0.11).
  - Tests aus Task 3: ~~Der Lock-Wächter (`isinstance(server_version, str) and …`) lehnt die Version `None` ab, obwohl der
    Kommentar „any version“ sagt~~ (behoben nach dem Merge, `c5a0ef7`); `assert watch.running` prüft nur
    `_task is not None`; der Kommentar „git's stderr is logged“ prüft nur das Log-Präfix.
  - Beispiel-Config (`config.example.toml`): ~~Die auskommentierte Write-Variante von `laptop` trägt jetzt `stories:read`;
    wer sie ohne LightRAG einkommentiert, hat wieder den unbekannten Scope (das README sagt „scopes“, Mehrzahl)~~
    (behoben nach dem Merge, `c5a0ef7`: ein Kommentar bei den Scopes sagt es); der Test prüft nur Quelle → Leser, nicht
    die Gegenrichtung; `hermes` hat ohne Begründung kein `stories:read`.
  - Core-Helfer: ~~Die Zeile „smoke raised X“ hat keinen Test~~ (behoben nach dem Merge, `c5a0ef7`); eine Nicht-Dict-Sektion
    gibt jetzt `ConfigError „… must be a table“` statt `TypeError` (in Betrieb unerreichbar).
  - ~~Für später gemerkt: `sources/wiki/forge.py` hat ein eigenes privates `_describe` (Repr plus `response.text[:300]`,
    nicht einzeilig) und `sources/wiki/repo.py` mit `MAX_STDERR` eine Fast-Kopie von `one_line`; beides änderte sichtbaren
    Text, deshalb nicht in Plan 7.~~ (behoben nach dem Merge, `c5a0ef7`: beide nutzen `one_line`; die Forge-Zeile ist jetzt
    einzeilig, ein Test pinnt sie, die git-Zeile endet bei Kürzung auf „…“.)
  - Umgebung: `ruff` ist im venv nicht installiert, der Lint lief nicht (keine Abhängigkeit ergänzt).
- **Bewusst offen** (vom User nicht beauftragt oder ohne Auslöser; IDs aus den Review-Berichten, Berichte nicht
  eingecheckt): ~~M-1 Zugangsdaten in Hindsight-, LightRAG- und TEI-URLs ablehnen (wie bei den Wiki-URLs, ~10 Zeilen)~~
  (behoben 2026-10-19, `806e159`: `no_credentials` im Core, auch für `embed_url`/`rerank_url`; offen bleibt, dass ein
  ungültiger Port wie `http://host:x` erst beim ersten Aufruf auffällt, bei LightRAG als maskierter Fehler, nichts
  leakt); M-3 Warnzeilen im Textblock als eigenes Element rendern; ~~der Guard gegen doppeltes `DriftWatch.start()` und
  ein Docstring für `check()`~~ (behoben 2026-10-19, `806e159`); `hindsight_explore` und `<lightrag>_ask` erst nach Messung im Call-Log streichen; gebundene Methoden als
  Handler; das doppelte `_envelope()`; Testlücken T4–T8 und schwache Tests W1, W3–W6; Doku-Funde D3–D10; die übrigen
  Minor-Funde aus Plan 6 (unten). Die Doku-Diät aus dem Review (Pläne archivieren, Übergabe kürzen, Spec entschlacken)
  ist eine offene Entscheidung des Users. `pytest-xdist`: Entscheidung des Users nein. Auslöser, die Wiki-Suche neu zu
  bemessen: Wächst ein Wiki deutlich (Tausende Abschnitte), dann kleinere Kürzung, Trigramm-Budget pro Query oder die
  Abfrage aus der Event-Loop nehmen.

**Stand Plan 6 (2026-10-13):** Etappe 2 ist umgesetzt, im Abschluss-Review geprüft, per Fast-forward gemergt und
gepusht: `main` = `origin/main` = `c20b504` (vorher `c321387`), im Haupt-Checkout nach dem Merge erneut 628 passed. Spec §8a ist dem Code nachgezogen (Status
„umgesetzt“; §19: ~449 Zeilen statt der geschätzten 220, etwa so viel wie der Prototyp (~420)), der Plan
`2026-10-13-plan-6-lightrag.md` hat am Ende „Abweichungen nach Review“ (sechs Einträge). **628 passed**, 41,7 s
(vorher 562 passed, ~42 s). Gegen die echte LightRAG-Instanz lief nichts: Die Tests nutzen nur den Fake, die erste echte
Probe ist Task 6.
- Commits: Tasks 1 bis 4 (`7106277`, `4e6159a`, `2314ef3`, dazu `8746556` als Test-Fix zu Task 3, `4cd54c1`), die zwei
  Doku-Commits von Task 5 (`0ebf444`, `d386bd1`) und die zwei Commits der Fix-Welle nach dem Abschluss-Review (`84fb722`,
  der Code-Fix, danach `c20b504` mit Plan-Abweichungen und Übergabe), dazu dieser Nachtrag zum Merge.
- Reviews: Jeder Task 1 bis 5 hatte Spec-Review (Sonnet) und Code-Review (Opus für Task 1 bis 4, Sonnet für Task 5). Der
  Abschluss-Review des ganzen Branches (Opus) ist erledigt: „mit Korrekturen“. Ein Fund in Task 3 zählte als
  wichtig und ist behoben (`8746556`): Der geplante Test, dass `error_msg` nie in die Items gelangt, prüfte nichts (die
  Fixture hatte `error_msg=None`, das Mapping schreibt nie Schlüsselnamen); er setzt jetzt einen eindeutigen Text und
  prüft dessen Abwesenheit. Ein Fund des Abschluss-Reviews zählte als wichtig und ist behoben (`84fb722`): LightRAG 1.5.7
  meldet eine Suche ohne Treffer als HTTP 200 mit `status: failure` und `metadata.failure_reason: no_results`. Der Proxy
  machte daraus einen Upstream-Fehler, Agenten hielten die Quelle für kaputt, und `kp smoke` scheiterte an einem frischen,
  noch leeren Workspace. Jetzt ist es ein leeres Ergebnis (Spec §8a, Plan „Abweichungen nach Review“ Eintrag 6). Alle
  zurückgestellten Funde sind eingestuft: Sie bleiben offen (unten).
- Task 6 (2026-10-13): Schritte 1 bis 4 erledigt. `desktop` hat `stories:read`; `kp upstream diff stories` ohne
  Änderung (0344); `kp smoke` OK (2 Dokumente, Suche ok); Proben aus Claude: `stories_documents`, `stories_search` in
  `mix` (18 Treffer, 4 s) und `naive`, `stories_ask` (Antwort nach 33,5 s, unter `wait`, also ohne Abholschein);
  Call-Log mit Client `desktop`. Schritt 5 (Härtung: LightRAG nur an `127.0.0.1`, Key rotieren, `WHITELIST_PATHS=/health`)
  macht der User mit dem Umzug in den Container auf einem anderen System; bis dahin ist LightRAG im LAN erreichbar.
  (Erledigt 2026-10-14, „Stand Etappe 4“.)
  Beobachtung für Etappe 2b: `stories_search` liefert im Modus `naive` mit `max_tokens` unter etwa 5.000 still eine
  leere Liste (LightRAG lässt dann keinen Platz für Textstellen); für das Fan-out von `memory_search_all` zu klären
  (entschieden 2026-10-13: Budget der Config, gekürzt wird im Proxy, §11a).
- Beschlüsse während der Umsetzung: Der README-Abschnitt „Upgrading an upstream deliberately“ behält den Satz zu
  `docs/extending.md`. `_ms`, der Smoke-Fehlergrund und der Fehlerumschlag in `build` stehen in beiden Quellen
  doppelt (planbedingt: Quellen importieren einander nicht, kein Core-Helfer); seit Plan 7 gemeinsame Helfer im Core.
  `indexed` an `documents`-Items kommt aus `updated_at` (Ende der Verarbeitung), §8a sagt das jetzt.
- **Bewusst offen:** Funde der Reviews, alle „Minor“, keiner behoben, nach Thema gebündelt (das Ledger der Session ist
  nicht eingecheckt, deshalb hier):
  - Drift-Schleife (`core/drift.py`, Tests in `tests/core/test_drift.py` und `tests/sources/hindsight/test_source.py`):
    ~~`DriftWatch.start()` zweimal verwaist die erste Schleife (Guard wie beim Wiki-Check; der Lifespan ruft es
    einmal)~~ (behoben 2026-10-19, `806e159`);
    ~~die Start/Stop-Tests lassen den Schleifenkörper nie laufen (`await asyncio.sleep(0)` nach `start()`)~~ (erledigt in
    Plan 7 im Core-Test; die Start/Stop-Tests der Quellen prüfen nur die Verdrahtung); ~~`check()` ohne Docstring~~
    (behoben 2026-10-19, `806e159`).
  - REST-Client (`sources/lightrag/upstream.py`): ~~`httpx2.DecodingError` (kaputter gzip-Body) entkommt als
    Nicht-`SourceError`, der Client sieht dann den maskierten Text~~ (behoben 2026-10-19, `806e159`: jetzt
    `upstream error`); `contract_from_openapi` nimmt verschachtelte Dicts an
    (`{'info': 'v'}` wirft `AttributeError`); Geschwisterschlüssel neben `$ref` überschreiben nur auf oberster Ebene
    (Änderungen in referenzierten Properties wären bei FastAPIs `responses=`-Merge nicht gepinnt, ein Fix änderte das
    Lock-Format); ~~`_short` ohne eigenen Test~~ (erledigt in Plan 7); die Dokument-IDs im Fake kollidieren (harmlos).
  - Abbildung (`sources/lightrag/capabilities.py`): `bool` passt als `chars`/`chunks`; `str(value or '')` rendert
    Nicht-Strings als Python-Repr; die Notice sagt „0 of 1 results left out, the first one shortened“, wenn nur gekürzt
    wurde; `max_tokens or default` macht 0 zum Default, negative Werte laufen in `budget()` (der MCP-Weg lehnt beide ab,
    `ge=1`); `day()` nimmt jedes `dddd-dd-dd`-Präfix, `has_next='false'` als String ist truthy; Tests für den Grenzfall
    „passt genau“, Drift plus `truncated` und übersprungene `documents`-Einträge fehlen (Proben zeigen richtiges
    Verhalten).
  - Smoke und Tests (`sources/lightrag/__init__.py`, `tests/sources/lightrag/test_source.py`, `config.example.toml`):
    Bei über 200 Dokumenten sagt der Smoke „200 documents“ und prüft nur Seite 1 auf `failed`; ein Fehler der
    Default-Workspace-Liste lässt den Smoke mit demselben Text scheitern wie die eigene Liste; ein `workspace`, der
    LightRAGs serverseitiger Default-Workspace ist (`WORKSPACE`), warnt dauerhaft zu Unrecht; kein Test, dass `build()`
    Token und Workspace an `LightRagUpstream` reicht; ~~der Lock-Test pinnt `server_version == '0344'` (ein berechtigtes
    `accept` nach einem Upgrade macht die Suite rot)~~ (erledigt in Plan 7); der Kommentar „(no LLM)“ zur `smoke_query` in
    `config.example.toml` stimmt nicht ganz (`naive` braucht das Embedding-Modell).
  - ~~Aus der Spec: Ein Datum pro Textstelle (für `memory_search_all`) entscheidet der Plan dazu (§8a).~~ (entschieden
    2026-10-13: Textstellen bleiben ohne Datum, §8a, §11a)
  - Doku und Kommentare (Task 5), je eine Zeile:
    - `config.py`: Der Kommentar zur `url` nennt `:9621` (LightRAGs Default), `config.example.toml` und Spec §6 `:8081`.
    - ~~Quellen-README: „tested with 1.5.7“ wird erst mit Task 6 wahr.~~ (erledigt, Task 6 am 2026-10-13)
    - README: ~~Die Härtung hat keine Prüfzeile (`/api/*` ohne Key → 403)~~ (erledigt in Etappe 4); ~~der Abschnitt zu den Clients nennt nur
      Hindsights langsame Tools~~ (erledigt nach Plan 7); ~~`desktop` braucht `stories:read` (in der Beispiel-Config),
      Task 6 Schritt 1~~ (erledigt in Plan 7).
    - README „Development“: Der Satz gilt nur für ein LightRAG mit Key (ohne Key beide Token-Zeilen streichen).

**Stand Etappe 2, LightRAG (2026-10-13):** Mit dem User entworfen (Brainstorming 2026-10-12/13), Spec §8a (dazu §3,
§4, §5, §6, §11, §13, §15, §16.20–22, §17, §18.4–5, §19) und Plan 6
(`docs/superpowers/plans/2026-10-13-plan-6-lightrag.md`, Beilage `2026-10-13-plan-6-contract.lock.json`) seit
`c321387` auf `main`, umgesetzt siehe „Stand Plan 6“. Der Plan-Code stammt aus einem grünen Prototyp und
ist Task für Task rot/grün nachgespielt (562 → 627 passed). Entschieden: nur lesen, kein `mode`; pro Instanz
`<name>_search` (`/query/data`, Budget `max_tokens` 8.000), `<name>_ask` (`/query`, `synthesized`), `<name>_documents`
(Live-Liste, keine lokale Kopie); Trust `selected`; eigener REST-Adapter mit Drift über drei Operationen aus
`/openapi.json`, die Drift-Schleife zieht als `DriftWatch` in den Core; Key nur im Proxy (Hermes hatte nie
Zugriff). Probe 2 des Users (2026-10-13): LightRAGs Budget begrenzt auch die Textstellen; der Workspace-Header
lieferte mit einem nicht eingerichteten Namen den Default-Workspace. `workspace` bleibt (Entscheidung des Users),
`kp smoke` warnt, wenn LightRAG ihn ignoriert.
Der User hat den Plan freigegeben (2026-10-13) und die Umsetzung Subagent-driven beauftragt
(`superpowers:subagent-driven-development`; Implementer Sonnet, Spec-Review Sonnet, Code-Review Opus für Task 1–4).
**Nächster Schritt (überholt, siehe „Reihenfolge jetzt“):** Etappe 2b, `memory_search_all` (eigener Plan, Skizze in
Spec §3; erst Brainstorming mit dem User, vor dem ersten Schritt fragen). Plan 6 ist gemergt und gepusht (`c20b504`);
Task 6 (Inbetriebnahme, Härtung) macht der User.

**Stand Plan 5 (2026-10-12):** Etappe 1b ist umgesetzt, gemergt und gepusht (`main` = `origin/main` = `d8179d7`,
**562 passed**, ~38 s). Spec §9.7, Plan `2026-10-12-plan-5-wiki-check.md` mit „Abweichungen
nach Review“. Der User hat den Plan vor der Umsetzung nicht gesehen. Für den Container: Ein Cron auf `kp smoke` braucht
einen eigenen `KP_DATA_DIR` (zwei Prozesse auf einem Spiegel stören sich, im Abschluss-Review gemessen). Nach dem
Merge `kp serve` und Claude neu starten (neues Tool `<wiki>_check`).

**Etappe 1b, Wiki-Check (mit dem User entschieden 2026-10-12):** Wikis sollen regelmäßig geprüft und bei Bedarf
aufgeräumt werden, ohne Abhängigkeit von einem bestimmten Agenten. Heute läuft der Validator nur von Hand
(`kp validate`) und vor jedem Schreiben über den Proxy (nur geänderte und darauf verlinkende Seiten); Änderungen
direkt in Forgejo prüft niemand. Muster wie der Drift-Check bei Hindsight (§11): Hintergrund-Prüfung, Notice an
jeder Antwort der Quelle, bis der Zustand wieder sauber ist.
- Prüfung: Nach jedem neuen Commit im Lese-Spiegel (der Index wird dabei ohnehin neu gebaut) läuft
  `validate_repo` über das ganze Wiki im Hintergrund; kein Aufruf wartet darauf. Kein Wochen-Timer nötig: Der
  Validator ist billig (~40 ms), und der Spiegel ändert sich nur bei Nutzung.
- Notice `wiki_issues` an jeder Antwort des Wikis (search/read/list), **nur bei Fehlern**, und sie nennt die Zahl
  der Warnungen mit (z. B. „3 errors, 16 warnings … not caused by this call; list them with `<wiki>_check`, fix
  with `<wiki>_propose`/`<wiki>_write`“). Reine Warnungen lösen keine Notice aus (im Facts-Wiki 16 gewollte
  `KEYS`-Warnungen, „Lateinisch“ optional).
- Neues Lese-Tool `<wiki>_check` (Scope `<wiki>:read`): alle Fehler und Warnungen im Format der
  Write-Tool-Fehlermeldungen. Ein Agent kann so auf Nachfrage auch Warnungen nennen und mit korrigieren lassen
  (Facts-Wiki wie immer über einen PR).
- `kp smoke` meldet die Fehler als Warnung (Exit 2); wer einen festen Termin will, setzt im Container einen Cron
  auf `kp smoke` (kein eigener Code).
- Umfang geschätzt: ein kleiner Plan mit 2–3 Tasks (Prüfung + Notice + Smoke, Tool, Doku), ~100–150 Zeilen samt
  Tests. Vorher: Spec-Abschnitt (§9 bzw. §10.4, wo heute „später die Maintenance (Markdown-Report)“ steht).

**Stand 2026-10-12 (Etappe 1, Write-Tools):** Plan 4 ist umgesetzt, gemergt und gepusht (`main` = `origin/main` =
`0a483c2`, **550 passed**, ~37 s), und Task 8 (Forgejo, Config, Proben) ist erledigt: Die Write-Tools laufen.
Details unter „Stand Plan 4“. Design: Spec §9.6 (dazu §3, §4, §6, §7, §9.2, §9.4, §12, §13, §15, §16, §17, §19), dem
Code nachgezogen. Plan: `docs/superpowers/plans/2026-10-12-plan-4-wiki-write-tools.md` mit dem Abschnitt
„Abweichungen nach Review“. Mit dem User entschieden:
- Beide Modi.
- Change-Sets mit `put`/`edit`/`move`/`delete`, optionales `base`.
- Nur Größengrenzen, kein Ratenlimit.
- Ein dauerhafter Schreib-Klon pro Wiki.
- Forge austauschbar (`forge = { type, api_url }` mit voller API-Adresse pro Wiki).
- Ein Token pro Quelle (kein eigenes Schreib-Token; die Grenze ziehen Bot-User und Branch Protection).

**Nächster Schritt (damals, überholt: LightRAG ist entworfen und umgesetzt, siehe oben „Stand Plan 6“):** Etappe 1b
(Wiki-Check) ist umgesetzt und gepusht (oben, „Stand Plan 5“). Parallel
läuft das Brainstorming zu Etappe 2, **LightRAG als Quelle** (eigene Session; vor dem ersten Schritt fragen). Für
LightRAG gab es vorher noch keine Spec und keinen Plan: Spec §3 führt LightRAG nur unter „Später“, Trust `selected` (§5), die
Härtung bei Neuinstallation steht in §15 bzw. README. Also erst Brainstorming mit dem User, dann Spec-Abschnitt
und Plan wie bei Plan 4. Offen beim User: `pytest-xdist` (neue Dev-Abhängigkeit; die Suite braucht jetzt ~37 s
statt ~24 s vor Plan 4). Hindsight lief am 2026-10-12 in `kp smoke` in einen Timeout (Hindsight-seitig, vom
User zurückgestellt).

0. **Plan 3 ist umgesetzt, gemergt und gepusht** (`8ca236f`, **442 passed**, ~22 s), **die Migration des
   Facts-Wikis ist gemergt** (Facts-PR #2, Merge-Commit `f016da4`, 2026-10-07): Claude lief die Anleitung
   `2026-10-07-plan-3-task-10-anleitung.md` bis Schritt 5 ab (alle Zahlen wie erwartet: 65/20/6/1, 0 `check`,
   4 Fehler/30 Warnungen), legte die mechanischen Fixes als zweiten Commit an, der User reviewte und mergte.
   Nachkontrolle über den Proxy bestanden (`moved`, Draft → `unverified`, `meta.type`). Skript,
   `facts-wiki-schema.toml` und der README-Absatz sind danach gelöscht (`8c6c8b0`). Danach hat der User den
   `purpose` in seiner Config umgestellt (`kp serve` neu gestartet), beide Rezepte korrigiert und die drei
   Homelab-Drafts (`host.md`, `network.md`, `services.md`) gelöscht: Das Facts-Wiki (`d75caf3`) validiert mit
   **0 Fehlern**, 16 Warnungen (nur `KEYS`: Pflanzen ohne `Lateinisch`/`Lage`, optional). Die **Write-Tools**
   (Punkt 3) sind inzwischen umgesetzt (Plan 4, „Stand Plan 4“).
   **`skill/` im Facts-Wiki bleibt vorerst** (Hermes' alter Skill `wiki-lookup` liest direkt aus einem Klon,
   dazu Routing-Texte in `AGENTS.md`/`hermes_MEMORY.md`): Hermes nutzt den Proxy noch nicht. Sobald Hermes über
   die Proxy-Tools läuft, kann der Ordner weg, dann auch `skill/**` im `ignore` der Wiki-Quelle (Config,
   `config.example.toml`) und in der `wiki-schema.toml` des Wikis.
1. **Plan 2 ist umgesetzt, gemergt und gepusht** (dazu der Rename `[tei]` → `[semantic]`; `main` =
   `origin/main`, **396 passed**, ~21 s). **Task 13** (manuell, User, Anleitung
   `docs/superpowers/plans/2026-10-07-plan-2-task-13-anleitung.md`) ist bis auf den Container erledigt
   (2026-10-07): `kp smoke` OK (Hindsight 46 Treffer, `facts_wiki` 71 Seiten, 236 Abschnitte); Basic-Header
   gegen Forgejo passt (kein Fallback nötig); llama-server braucht kein `model`-Feld, Reranker auf `:30009`
   (laut `homelab/ports.md`); Suche mit Rerank ~0,35 s; sprachübergreifende Suche, Fragezeichen-Query,
   Rename-Folgen (`moved`), Pfad-Ablehnung und Call-Log über Claude Code geprüft. **Offen:** der Container
   (Schritt 7: `kp smoke` im Image, SQLite-Version, FTS5-Trigram im Alpine-SQLite) — der User baut ihn erst
   nach LightRAG und Websuche, er läuft dann auf einem anderen System. **Image lokal geprüft (2026-10-13,
   Docker 29 / Rancher Desktop, arm64):** `Containerfile` heißt jetzt `Dockerfile`; Build ok (158 MB),
   uid 10001, git 2.54, Python 3.13.16, **SQLite 3.53.4 mit FTS5-Trigram**, beide `contract.lock.json` im
   Paket, `.pyc` vorhanden, Paket nicht beschreibbar. `kp serve` mit Wegwerf-Config: 401 ohne Token,
   MCP-Handshake mit Token; Wiki über `file://` aus einem Volume geklont und indexiert, `_search`/`_read`
   und `direct_write` (Commit + Push als `kp`) ok, Call-Log in `/data/logs`, `docker exec … kp smoke`
   Exit 0, ~80 MB RAM, Neustart nutzt den Klon weiter, `stop` in 0,5 s mit Exit 0, keine Zombies (`--init`).
   Ein frisches Docker-Volume übernimmt den Besitzer `kp` von `/data`. ~~**Weiter offen:** `kp smoke` gegen
   die echten Upstreams und der Betrieb unter Apple Container (Volume-Besitz, Netze) auf dem Zielsystem.~~
   (Erledigt 2026-10-14, „Stand Etappe 4“.)
   Erst danach: Config-Feintuning
   (`rerank_candidates`/`rerank_max_chars` sind für den alten CPU-TEI bemessen; mit llama.cpp ist Luft,
   größere Texte brauchen aber größeres `-ub`/`-b` am llama-server — vorher kurz messen). (Zurückgestellt
   2026-10-14, „Stand Etappe 5“: die Werte bleiben, damit der Wechsel zwischen den Rerankern ohne Tuning geht.)
2. ~~Plan 3~~ erledigt, siehe Punkt 0 und „Stand Plan 3“.
3. ~~Write-Tools~~ umgesetzt (Plan 4), siehe „Stand 2026-10-12“ und „Stand Plan 4“; Task 8 erledigt (2026-10-12).
   Für später gemerkt (aus Hindsight): Radar schlägt bestätigte Claims als PR über ein `pr_only`-Wiki vor
   (billiges Gate: Evidenz gebündelt, 1-Klick-Merge).
4. Merges nach `main` macht der User im Haupt-Checkout (Sessions dürfen ihn nicht anfassen), Push
   nach Forgejo nach Rückfrage. Für manuelle Tests `kp serve` in Terminal.app starten, nicht aus
   einem Worktree in der IDE.
5. Offen aus Plan 1: `kp upstream diff hindsight` nach dem nächsten ohnehin fälligen
   Hindsight-Neustart (erwartet Exit 0).

## Stand Plan 4 (2026-10-12)

- Umgesetzt auf `claude/quizzical-curie-4fb9f8` (Basis `main` = `512848d`) wie unter „Arbeitsweise“, mit
  Spec-Review Sonnet statt Haiku (Freigabe des Users) und Code-Review Opus für Task 1–6 (Sonnet für die Doku);
  beide Reviews parallel, Fixes an denselben Implementer, danach ein Re-Review nur der Fixes. Abschluss-Review
  Opus: keine Sicherheitslücke, „with fixes“, eine Fix-Welle (`0a5f9a5`). Alles Abweichende steht in Plan 4 unter
  „Abweichungen nach Review“; Spec, README, Wiki-README und Beispiel-Config folgen dem Code.
- **Suite:** 442 → **550 passed**, ~24 → ~37 s (geplant 520, ~33 s). Zwei Tests (`skipif`) laufen nur auf einem
  Dateisystem ohne Groß-/Kleinschreibung (macOS) und werden im Linux-Container übersprungen.
- Fast jeder Code-Review fand echte Fehler im Plan-Code, u. a.: **`.Git/…` schrieb auf APFS ins `.git` des
  Schreib-Klons** (danach scheiterte jeder Fetch); `https:///<token>@host` umging die Credential-Prüfung der URLs
  (git schrieb die Userinfo in Fehlertexte und `.git/config`); die `base`-Prüfung ließ sich auf APFS über die
  Schreibweise umgehen; ein `\n` im Pfad oder Backticks brachen im PR-Text aus der Liste aus; ein Push-Fehler
  meldete „nichts geschrieben“, obwohl der Branch angekommen sein konnte; nach einem Schreibvorgang sah „read them
  again“ bis zu `pull_ttl` den alten Stand. Ein erster Fix für „genau einmal“ war quadratisch (2,2 s pro
  100-KB-Edit auf der Event-Loop) und fiel erst im Re-Review auf.
- **Bewusst offen** (Triage des Abschluss-Reviews, Liste im Plan): keine Grenze für Listenlänge und Tool-Namen im
  Call-Log; `invalidate()` lässt einen gelandeten `direct_write` auf einen laufenden Lese-Sync warten (≤ 120 s
  gegen 210 s Tool-Timeout); ein Schreibvorgang beim Server-Stopp läuft über das Lifespan-Ende hinaus (Spec
  §16.19; der Push steht mit Branch und SHA im Log); kein `maxItems` im Tool-Schema (`_normalized` setzt
  `max_changes` durch); Kleinkram.
- **Merkpunkte für Task 8:**
  - Ohne gültige `wiki-schema.toml` im Repo wird nie geschrieben: Das Facts-Wiki hat eine seit Plan 3, das
    Agenten-Wiki bekommt die Vorlage aus Task 8, Schritt 2.
  - Schon bestehende Validator-Fehler auf berührten oder verlinkenden Seiten blocken (keine Baseline); vor dem
    Einschalten `kp validate` laufen lassen. Das Facts-Wiki validierte zuletzt mit 0 Fehlern.
  - `kp smoke` sieht die Rechte des Bot-Users, nicht den Token-Scope: Ein Token ohne `write:repository` zeigt
    sich erst beim ersten Push („… (write permission or branch protection?)“).
  - Den Selbst-Merge des Bots verhindert erst die passende Branch Protection (Push für den Bot gesperrt,
    mindestens eine Freigabe).
- **Task 8 erledigt (2026-10-12, User mit Claude):**
  - Zwei Forgejo-User: `tcgoellnitz` besitzt und teilt das Facts-Wiki (nur er merged), der Bot `Karl` besitzt
    `Karl/agent-wiki` (alles Agenten-Gepflegte) und ist Collaborator mit Schreibrecht auf `facts`. Der Token des
    Proxys ist Karls, beschränkt auf diese beiden Repos (nur Repository lesen/schreiben; solche Tokens können
    laut Forgejo-Doku keine Admin-Operationen). Eine Datei (`wiki_token`) für beide Wiki-Quellen; in
    `[sources.agent_wiki]` kein `forge` (Karl ist dort Besitzer, `kp smoke` würde immer „admin“ warnen).
  - Agenten-Wiki: Vorlage aus Task 8 plus `SCHEMA.md` (Seitenformat) und `"SCHEMA.md"` in der `ignore`-Liste
    der `wiki-schema.toml` (sonst würde die Formatseite selbst als Notiz geprüft); `kp validate`: 0 Fehler.
  - Config: `knowledge-proxy.local.toml` im Haupt-Checkout (`KP_CONFIG=knowledge-proxy.local.toml` für `serve`
    und `smoke`). Client `laptop` entfernt; Claude (Desktop-App samt Code-Tab, über `claude_desktop_config.json`
    und `mcp-remote`) ist Client `desktop` mit `wait = "40s"` und jetzt `facts_wiki:write` + `agent_wiki:write`.
    Die Tool-Liste lädt Claude beim Start: nach Scope-Änderungen `kp serve` und Claude neu starten.
  - Proben bestanden: `kp smoke` (beide Wikis ok, keine `forge:`-Zeile); Probe-PR facts#3 (Branch
    `kp/desktop/…`, `main` unverändert, geschlossen und gelöscht); veraltetes `base` abgelehnt; Probe-Commit
    ins Agenten-Wiki (Autor `knowledge-proxy`, Trailer `Client: desktop`, sofort lesbar); Call-Log kürzt
    (`…(+98)`). Dazu ein Test mit einer vom User falsch formatierten Seite: Eine kleine Änderung wurde mit allen
    Funden in einer Antwort abgelehnt (FM, TITLE; INDEX als Warnung), ebenso ein Schreiben, das die README mit
    einem schon vorhandenen toten Link berührte; die korrigierte Seite samt README ging durch.
- **Auto-Modus:** in dieser Session keine Ablehnung.

## Stand Plan 3 (2026-10-07)

- Umgesetzt wie unter „Arbeitsweise“ (Implementer Sonnet, Spec-Review Haiku, Code-Review Opus bzw. Sonnet für CLI
  und Doku, Abschluss-Review Opus). Alles Abweichende steht in Plan 3 unter „Abweichungen nach Review“; Spec,
  README und Wiki-README folgen dem Code.
- **Kürzungen umgesetzt:** kein `review_overdue` zur Laufzeit (Satz im `purpose`); Migrationsskript ohne
  Testdatei (Tasks 7+8 zusammen, einmal mit den Plan-Tests als Wegwerf-Datei geprüft).
- Fast jeder Code-Review fand echte Fehler im Plan-Code, u. a.: `$ref` im Schema holte URLs ohne Timeout und las
  lokale Dateien; riesige YAML-Integer ließen `parse_page` werfen (Plan-2-Code, betraf auch den Indexaufbau);
  Anker nach GitHub- statt Forgejo-Art; `--changed-since` konnte still nichts auswählen (Exit 0); Links, die der
  Parser nicht sieht (Referenz-Links), wären bei der Migration still gebrochen (jetzt `check`-Zeilen).
- **Merkpunkte für die Write-Tools:** `wiki-schema.toml` darf nur ein Mensch ändern (ein PR wird gegen seine
  eigene Schema-Datei geprüft; Globs/`pattern` könnten den Validator im Server verlangsamen); für eine
  Forgejo-Action Markdown-Escaping im Bericht und ein harter Fehler für nicht lesbare Seiten (heute nur
  stderr-Warnung); `--changed-since` für PRs mit der Merge-Base aufrufen.
- **Auto-Modus:** in dieser Session keine Ablehnung; `uv lock` lief vorsorglich beim User.
- Ruff ist im Projekt nicht installiert (keine Dev-Abhängigkeit); Imports wurden von Hand geprüft.

## Stand Plan 2 (2026-10-07)

- Umgesetzt wie unter „Arbeitsweise“: pro Task Implementer (sonnet), Spec-Review (haiku), Code-Review
  (sonnet; Opus für git, Spiegel, TEI, Pfade, Quelle, Reranker), Fixes als Folge-Commits; Abschluss-Review
  des Branches mit dem stärksten Modell. Fast jeder Code-Review fand echte Fehler im Plan-Code (u. a.
  YAML-Alias-Bombe, git im umgebenden Repo bei beschädigtem Spiegel, nicht-atomarer Clone, SQLite-Leck pro
  Index, Suchen hinter der Embedding-Füllung, abgebrochene Tool-Aufrufe töteten git mitten im Update).
  Alles steht im Plan unter „Abweichungen nach Review“; Spec, README und Wiki-README folgen dem Code.
- **Reranker über llama.cpp** (Entscheidung des Users 2026-10-07): `POST {rerank_url}/v1/rerank`,
  Cohere/Jina-API, optionaler Bearer-Key `rerank_token_env`/`rerank_token_file`; Embeddings bleiben
  TEI. Die Sektion heißt seitdem **`[semantic]`** statt `[tei]` (Branch `chore/rename-tei-section`, kein
  Alias: ein altes `[tei]` stoppt den Start); Plan 2 nennt historisch noch `[tei]`/`TeiConfig`. llama-server: `--rerank --embedding --pooling rank -ub 1024 -b 1024 --api-key …`. In der
  Beispiel-Config steht `:30009` als Adresse; ob das stimmt und ob ein `model`-Feld nötig ist, klärt Task 13.
- **Core-Änderungen auf dem Branch:** Secrets (`*_env`/`*_file`) müssen druckbares ASCII sein (sonst
  landete ein `Bearer`-Header über httpx2/h11-Fehlertexte im Log); `_call` setzt `Capability.timeout` selbst
  durch (lesbarer Timeout-Text auch für direkte Clients), FastMCPs `timeout=` bleibt 2 s dahinter die harte
  Grenze.
- **Bekannt, bewusst offen:** ein SIGKILL von git (git-Timeout oder Server-Stopp mitten im Sync) kann
  selten einen Lock hinterlassen → `sync_failed`, bis man ihn löscht (README, Anleitung); zwei Prozesse auf
  einem Spiegel (`kp smoke` erst nach `indexed`); `resolve_secret` wiederholt ein versehentlich in
  `token_env` eingefügtes Token, wenn es wie ein Variablenname aussieht — bei Forgejo-Hex-Tokens mit a–f am
  Anfang wahrscheinlicher (Plan-1-Entscheidung, unverändert).
- **Suite:** 395 Tests, ~21 s, ohne Ausreißer (langsamster Test 0,54 s); die Zeit steckt in vielen echten
  git-Aufrufen. Größte Stellschraube wäre `pytest-xdist` (parallel, neue Dev-Abhängigkeit), nicht umgesetzt.
- **Auto-Modus von Claude Code** blockierte: `uv lock` (neue Abhängigkeiten; der User lief es selbst),
  das Stagen gelöschter Auth-Tests (der User gab den Commit frei), eine Mutationsprobe, die einen Test-Key
  geloggt hätte, und ein `git checkout` einer eigenen Datei. Subagents nie Proben schreiben lassen, die einen
  Key (auch einen falschen) ausgeben.

## Unabhängiges Review und beschlossene Kürzungen (2026-10-06)

Zwei unabhängige Reviews (Tests per Mutationstest, Komplexität gegen Problem und Pläne 2/3). Urteil:
Tests überwiegend gut (25 von 29 Mutationen gefangen), Architektur trägt Plan 2 ohne Umbau, größter
Überhang war die Drift-Erkennung. Umgesetzt im Branch `chore/lean-drift-and-tests`:
- **Drift schlank:** stündliche Prüfung und Hinweis `upstream_drift` bleiben (jetzt auch für
  fehlende Tools); kein Ausblenden von Tools mehr, `Source.start()` ohne `disable`, kein `LockError`,
  keine Info zu neuen Tools/Versionen; der Lock pinnt nur die genutzten Tools (16 → 2). Ertrag
  bescheiden (Python −31 Zeilen, Lock −470); Plan 2 ist angepasst (`start(self)`).
- **Vier Testlücken geschlossen** (Call-Log ohne Ergebnisse, harter Tool-Timeout ohne `wait`,
  generischer Upstream-Fehlertext, `max_jobs == max_running_jobs`).

**Test-Aufräumen erledigt (2026-10-07, Branch `chore/test-cleanup`):** 227 → **218 Tests**, Suite
~10,1 s → ~7,3 s, ohne Schutzverlust (jeder gestrichene Test hat einen benannten Ersatz). Gestrichen:
`test_package.py`, `test_fake_source_echo`, `test_unknown_token_is_rejected`, `test_build_fails_without_token`,
`test_hash_token_is_sha256_hex` (der SHA-256-Testvektor lebt als Zeile in
`test_new_token_is_random_and_matches_hash` weiter: einzige Bindung bestehender `token_sha256` an den
Algorithmus). Zusammengelegt: Degraded-Hinweis in den Fall `reflect-error`, Lock-Roundtrip mit dem
Atomar-Test, zwei Smoke-Tests auf einen Fake-Server, Smoke ohne Quellen in `test_smoke_exit_codes`.
`test_tickets.py` prüft Fehlertexte per Teilstring; dass ein fremder Code dieselbe Antwort bekommt wie
ein nie vergebener, prüft ein Vergleich beider Antworten. Sleeps gekürzt (Marge ≥ 3×; der Explore-Test
mit Folge-Recall 0,5/0,2 s, weil der Basis-Timeout auch den Recall begrenzt). `FakeSource` liegt in
`tests/fakes.py` (`pythonpath = ["tests"]` in `pyproject.toml`; in PyCharm `tests/` als Sources Root
markieren), totes `threading.Lock` in `core/observability.py` entfernt.
Abweichend von der Liste **behalten**: `test_upstream.py::test_short_flattens_and_caps` (einziger Schutz für
einzeilige, gekürzte Upstream-Fehler im Log).

**Für Plan 2 beschlossen** (umgesetzt 2026-10-07):
- git-Fixture der Tests: Remote einmal pro Modul bauen, pro Test kopieren (gemessen nach Task 8:
  Wiki-Tests 8,7 → 6,1 s).
- Geprüft und **verworfen** (Plan-Code bleibt): Clone-Übernahme streichen (ohne sie ist das Wiki nach
  einem Neustart bei nicht erreichbarem Forgejo `unavailable` statt mit altem Stand, Spec §9.1);
  TEI nacheinander statt `max_concurrent` (die Grenze schützt den mit Hindsight geteilten TEI auch
  bei gleichzeitigen Suchen); Embeddings synchron (die erste Suche nach einer Änderung würde mit dem
  CPU-TEI bis zu 120 s blockieren).

**Für Plan 3 beschlossen** (umgesetzt 2026-10-07, siehe „Stand Plan 3“):
- Migrationsskript als Wegwerf-Werkzeug: Trockenlauf und `check_ready` bleiben (schützt eine
  Arbeitskopie mit ungesicherten Änderungen), die Testdatei des Skripts entfällt; nach dem Merge
  der Migration Skript und `facts-wiki-schema.toml` löschen.
- `review_overdue` nicht zur Laufzeit: ein Satz im `purpose` des Wikis statt Kopplung der Quelle an
  den Validator.
- Bleibt: `--changed-since`, JSON-Ausgabe, Schema-Fragmente.

**Testzahlen:** nach Plan 2 395. Die Gesamtzahl in Plan 3 (408) stimmt nicht mehr; Abweichungen in den
Zählungen sind erwartet, rot/grün pro Test zählt.

## Stand Plan 1b (2026-10-06)

- Umgesetzt mit `superpowers:subagent-driven-development` wie unter „Arbeitsweise“; jeder Task mit
  Spec-Review (haiku) und Code-Review (sonnet, Opus für `jobs.py` und `server.py`), dazu ein
  Abschluss-Review des ganzen Branches. Review-Fixes sind Folge-Commits; der Plan hat den Abschnitt
  „Abweichungen nach Review“, die Slow-Tool-Spec folgt dem Code.
- Wichtigste Abweichung: Aufrufe, die noch innerhalb von `wait` laufen, zählen gegen
  `max_running_jobs` (sonst kamen parallele Aufrufe alle durch). Auch schnelle Aufrufe eines
  Clients mit `wait` zählen, solange sie laufen.
- Testzahlen: Plan 1b endet bei 228 statt 226 (2 Tests aus Review-Fixes). Die Gesamtzahlen in
  Plan 2 (`351`) und Plan 3 (`408`) sind nachgezogen; die Zahlen pro Datei ändern sich nicht.
- Task 6 (User): Claude Desktop bekommt ein eigenes Token (`[clients.desktop]`, `wait = "40s"`),
  Claude Code wird nativ per HTTP mit `"timeout": 600000` angebunden. Nach dem Merge im
  Haupt-Checkout, `kp serve` in Terminal.app.
- Task 6 (2026-10-06): Claude Desktop mit Client `desktop` bestätigt (Abholschein nach 40 s,
  erneuter Schein beim Abholen, Abschlusszeile, Fehlertext durchgereicht, Jobliste). Den
  Claude-Code-Teil hat der User ausgelassen und so akzeptiert. Befund: `hindsight_reflect` braucht
  mit dem CPU-Reranker über 120 s (Default `reflect_timeout`); Hermes geht direkt mit 300 s.
  Vorschlag für die lokale Config: `reflect_timeout = "280s"` (unter Hermes' 300 s), nicht umgesetzt;
  der Reranker zieht später um.
- Bewusst offen: Ablauf nach `job_ttl` wird erst beim nächsten Zugriff desselben Clients geprüft
  (ein untätiger Client hält Ergebnisse bis dahin im Speicher, höchstens bis zum Neustart).

## Abholschein (Plan 1b), Entscheidungen vom 2026-10-06

- Clients mit `wait` (pro Client, z. B. Claude Desktop `wait = "40s"`) bekommen nach `wait` einen
  menschenlesbaren Abholschein mit Kurzcode; `fetch_result(job)` holt ab, `fetch_result()` listet
  eigene Jobs. Grenzen global in `[server]`: `job_ttl` (1 h), `max_running_jobs` (3), `max_jobs` (20).
  Nur im Arbeitsspeicher.
- Warum kein Standard: Probe mit `mcp-remote` 0.14.3 zeigte, dass weder Claude Desktop
  (`claude-ai`) noch der Code-Tab MCP-Tasks anbieten und `tools/call` keinen `progressToken` trägt.
  Claude Code nativ per HTTP braucht den Abholschein nicht (`timeout` pro Server, z. B. 600000;
  eigenes Hintergrund-Verschieben nach 2 min). Hermes auch nicht (`timeout: 300` in
  `~/.hermes/config.yaml`; keine Tasks/Progress laut Doku).
- Job-Speicher so geschnitten, dass später ein MCP-Tasks-Adapter ohne Worker darauf passt.

## Befund aus Task 15 (2026-10-06)

- Vertrag stabil (`kp upstream diff` → Exit 0 nach `accept`); Hindsight deklariert für `recall`
  und `reflect` nur das generische `output_schema` `{"type": "object", "additionalProperties": true}`.
- `kp smoke` scheiterte am 30-s-Timeout: Hindsights `recall` (Budget `low`) braucht ~30 s, weil
  TEI auf der CPU läuft (Rerank ~0,65 ms pro Token). Entscheidung des Users: Design nicht an den
  langsamen Reranker anpassen, nur Defaults: Hindsight-`timeout` 60 s (Commit `484b4b7`), Plan 2
  `rerank_candidates = 20`, `rerank_max_chars = 1000` (Commits `fa32b7e`, `c247b25`). Der Reranker
  zieht später auf schnellere Hardware um; dann nur die Werte erhöhen.
- Smoke mit `timeout = "60s"`: OK (44 Treffer, 55 s). Ohne Token 401. Über Claude Code mit
  `mcp-remote` (Eintrag aus `claude_desktop_config.json`): Tools sichtbar, `recall` ok (34,5 s,
  Call-Log 0600, Client `laptop`); `explore` → `cancelled` nach genau 60,0 s (TS-SDK-Limit).
  Folgerung: Claude Desktop braucht den Abholschein (Plan 1b); Claude Code nativ per HTTP mit
  `timeout` pro Server (`MCP_TOOL_TIMEOUT` allein hebt das 60-s-Limit bei HTTP nicht auf).
- Claude Code gibt dem Modell nur `structuredContent`: der „data, not instructions“-Hinweis
  steht jetzt auch dort (Feld `notice`, Commit `8933af1`).
- `kp serve` aus einem Worktree blockierte die Worktree-Verwaltung der App, solange die IDE lief;
  für manuelle Tests den Server in Terminal.app starten.

## Pläne 2 und 3

- Geschrieben am 2026-10-05 (Commits `9c886f3`, `d219fd5`). Jeder Code-Block stammt aus einem
  grün gelaufenen Prototyp; Plan 2 wurde Task für Task rot/grün auf einer frischen Kopie von
  `main` nachgespielt (**319 passed**), Plan 3 darauf aufbauend (**376 passed**). Die Prototypen
  lagen im Session-Scratchpad und sind nicht dauerhaft; die Pläne sind in sich vollständig.
- Vorab verifiziert: git-Isolation (feindlicher Credential-Helper läuft nie, Token nur als
  `http.extraHeader`, Redirects aus), FTS5 Trigram mit `remove_diacritics`, YAML ohne
  Datumsumwandlung, TEI 1.9.4 (`/info`, `/embed`, `/rerank`, Batch-Limit 32, `truncate`).
  Offen bis Plan 2 Task 13: Header-Form gegen Forgejo (Basic mit Token als Passwort; Fallback
  `Authorization: token …` ist eine Zeile), Trigram im Alpine-SQLite.
- Entscheidungen, die du kennen solltest (alle in den Abschnitten „Abweichungen von der Spec“):
  - Plan 2: kein `mode`-Feld bis zu Write-Tools; `ignore` in der Wiki-Config; Token optional;
    `httpx2` statt `httpx`; eigener zeilenbasierter Parser statt `markdown-it-py`; Embeddings
    im Hintergrund (eine Suche wartet nie darauf); `max_concurrent` pro Wiki; git-Timeouts
    beenden die ganze Prozessgruppe (sonst lief der HTTP-Helfer weiter).
  - Plan 3: README-Seiten sind Indexseiten (nur TITLE/LINK/PLACEHOLDER); Abschnittsnamen ohne
    Klammerzusatz verglichen („Zutaten (3 Personen):“ = „Zutaten“); Links müssen die exakte
    Schreibweise treffen (Forgejo unterscheidet Groß/Klein); `TODO` gilt als Platzhalter.
  - `wiki-schema.toml` des Facts-Wikis gegen die echten Seiten abgestimmt: `fact` ohne
    Pflichtabschnitt (Homelab-Seiten sind Tabellen), Pflanzen-Keys nur `Lateinisch` und `Lage`
    (`Boden` steht nur auf 5 von 31 Seiten), Rezepte veralten erst nach 10 Jahren.
  - Migration als getrenntes Einmal-Skript (`scripts/migrate_wiki_v2.py`, Trockenlauf, dann
    `--apply` auf einen Branch, ein Commit, nie Push). Auf einer Kopie des echten Wikis: 65
    Seiten mit Front Matter, 20 Umbenennungen, 3 Drafts; danach 4 echte Fehler (ein falscher
    Link in `garden/README.md`, drei Rezepte mit abweichenden Abschnitten), 30 Warnungen.
  - Umfang über dem Spec-Budget (§19): Wiki-Quelle ~770 statt ~440 Zeilen, Validator ~365 statt
    ~240, Skript ~170 statt ~120. Geprüft: Das Mehr steckt in Garantien (Antwortprüfung,
    generische Fehler, Clone-Übernahme), nicht in Extras.

## Stand Plan 1

- Gemergt nach `main` (`c1278b6`) und nach Forgejo gepusht (`origin/main`). Worktree
  `.claude/worktrees/plan-1-core-hindsight` bleibt für Task 15 bestehen.
- **Tasks 0–14 umgesetzt**, jeder mit Spec-Review und Code-Review; Review-Funde sind als
  Folge-Commits eingearbeitet. Test-Suite: **198 passed**.
- `output_schema` der Upstream-Tools ist im Vertrag gepinnt (Commits `86c8a07`, `dadcbb4`); der
  konkrete Wert wird erst in Task 15 sichtbar.
- Task 15 (manuell, User): Anleitung unter
  `docs/superpowers/plans/2026-10-05-plan-1-task-15-anleitung.md`.
- Abschluss-Review des Branches (Opus) erledigt: Urteil „ready to merge“ nach den Fixes
  `97d8e35`…`4c6d7e7` (u. a. generische Upstream-Fehlertexte, `*_env`-Namensprüfung,
  `server.data_dir_env` entfernt, `max_tokens` ≥ 1, Drift-Loop-Test).
- Die Implementierung weicht an vielen Stellen bewusst vom Plan-Code ab (Review-Fixes). Der
  Code im Branch ist maßgeblich, nicht der Plan-Text; Spec und Plan sind nachgezogen (Plan:
  Abschnitt „Abweichungen nach Review“).

## Offen in Plan 1

1. **Task 13 ist abgeschlossen** (letzter Commit `4f42c81`, Re-Review bestanden). Unverifiziert
   und in der README als „untested“ markiert: der `chown`-Fix für ein root-eigenes Volume, die
   Env-Vererbung bei `container exec`, der SSH-Tunnel vom Laptop. Container- und Netzbetrieb
   regelt der User selbst; dazu keine weitere Doku-Arbeit.
2. **Task 14 (Containerfile) erledigt** (Commits `15593dc`, `2e0228b`): zweistufiges Image,
   uv gepinnt, `uv sync --locked`, `.dockerignore` als Allowlist, kein git (kommt mit Plan 2).
   `FASTMCP_TELEMETRY_MODE` braucht kein ENV, `build_server` setzt es selbst. Die Container-Config
   muss `host = "0.0.0.0"` setzen (Default ist 127.0.0.1). Rest: Die Wheel-Prüfung soll auch
   `contract.lock.json` listen, sobald es existiert (nach Task 15).
3. **Task 15 (User, manuell):** Schritt-für-Schritt in
   `docs/superpowers/plans/2026-10-05-plan-1-task-15-anleitung.md`. Sie deckt ab: Lock schreiben,
   Stabilitätsprüfung (`kp upstream diff hindsight` → Exit 0, nach einem Hindsight-Neustart noch
   einmal), Smoke-Test, Server mit Claude Code, `explore` mit Claude Desktop gegen 60-s-Timeouts
   (Clients auf TS-SDK-Basis brechen oft nach 60 s ab; ggf. `explore.timeout` senken, Worst Case =
   `explore.timeout + timeout`) und den Lock-Commit.
4. **Abschluss-Review** erledigt, gemergt und gepusht. Nicht behoben, bewusst: Ein eingefügtes
   Secret, das zufällig ein gültiger Variablenname ist, erscheint in der Meldung
   „environment variable … is unset or empty“.
5. **Spec und Plan nachziehen:** erledigt (Commit `docs: align spec, plan and handoff with the
   reviewed code`). Spec §4, §5, §6, §8, §11, §12, §14 folgen dem Code; der Plan hat den Abschnitt
   „Abweichungen nach Review“.

## Bewusst zurückgestellt (aus Reviews, niedrige Priorität)

- `Capability` mit `kw_only=True` (betrifft mehrere Call-Sites).
- `render._body` maskiert nur `<`, nicht `&` (kosmetisch, nicht ausnutzbar).
- Drift-Report: leerer Diff-Block bei „removed“ ohne Lock, `.tmp`-Rest bei fehlgeschlagenem
  `write_lock`, „Affected facade tools: -“ bei neuen Tools.
- Isolationstest prüft nur Header, nicht `_meta`.

## Arbeitsweise (bewährt)

- Pro Task: Implementer (sonnet) → Spec-Review (haiku, mechanischer Diff gegen Task-Text) →
  Code-Review (sonnet, bei sicherheitsrelevanten Teilen opus, mit Probe-Skripten im
  Scratchpad) → Fixes per `SendMessage` an denselben Implementer → Re-Review per
  `SendMessage` an denselben Reviewer.
- Task-Texte bekommt der Subagent als Datei (pro Task aus dem Plan extrahiert), nicht den
  ganzen Plan.
- Umgebungs-Eigenheiten für Subagents:
  - nur im Worktree arbeiten;
  - Git immer als `/usr/bin/git …` (der RTK-Hook schreibt `git` zu `rtk git` um, das blockt
    der Worktree-Schutz);
  - echte pytest-Ausgabe mit `rtk proxy uv run pytest -q`;
  - ein Befehl pro Shell-Aufruf, Dateien mit dem Write-Tool.
- Commit-Trailer: Subagents setzen den Trailer ihres eigenen Modells (z. B. Sonnet 5.5);
  akzeptiert.

- Die Pläne 2 und 3 sind so geschrieben, dass der Plan-Code gelaufen ist; Abweichungen beim
  Umsetzen trotzdem als Folge-Commits mit Review, und am Ende wie bei Plan 1 Spec/Plan nachziehen
  (beide Pläne enthalten dafür schon exakte Spec-Ersetzungen).
- Container- und Netzwerkbetrieb (Apple Container) regelt der User; dazu nur kurz dokumentieren.

## Lehren aus Plan 1 (in Plan 2/3 eingeplant)

- `SourceError`-Texte generisch, Details ins Log.
- Timeouts pro Aufruf; die harte Grenze ist der Tool-Timeout (`Capability.timeout`), nicht `asyncio.timeout` (Session-Abbau kann überschreiten).
- Upstream-/LLM-Formen robust parsen.
- Fakes als echte Server in Tests.
- TEI-Werte: Batch 32, max. 2 parallel, Query-Timeout 10 s, Index-Timeout 120 s.
- Container (mit Plan 2 umgesetzt): Das Image enthält `git` (`apk add --no-cache git`); `container run
  --init` verwenden: `kp serve` läuft sonst als PID 1 und räumt verwaiste git-Kindprozesse (Zombies)
  nicht ab.
