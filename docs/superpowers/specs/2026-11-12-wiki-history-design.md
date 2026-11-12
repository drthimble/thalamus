# Wiki-Historie: Stand zu einem Zeitpunkt und Änderungen — Design

**Datum:** 2026-11-12
**Status:** Im Brainstorming mit dem User abgestimmt und vom User freigegeben (2026-11-12); umgesetzt mit Plan 13
(`docs/superpowers/plans/2026-11-12-plan-13-wiki-history.md`). Ergänzt
`2026-10-05-knowledge-proxy-design.md` §9 (Quelle Wiki).

## 1. Worum es geht

Die knowledge-pipeline des Users soll Wikis künftig automatisch aus Chat-Zusammenfassungen schreiben. Seiten ändern
sich dadurch öfter, und beim Zusammenfassen kann Information wegfallen, ohne dass jemand das entschieden hat. Andere Nutzer
fragen dann: „Da stand doch mal, dass man X so löst. Gilt das nicht mehr?“ Der Assistent soll nachsehen können, ob und
wann sich eine Anleitung geändert hat, was genau wegfiel und wer es änderte.

Heute kennen `<wiki>_search`, `_read` und `_list` nur den aktuellen Stand. Die Historie liegt aber schon da: Jedes Wiki
ist ein voller Clone (§9.1), bisher nur für umbenannte Seiten genutzt (§9.5).

**Woher man erfährt, was sich änderte**, unterschiedlich verlässlich:
1. **Ein Änderungs-Log auf der Seite selbst.** Die Pipeline pflegt es bei ihren Commits; Menschen, die direkt
   committen, oft nicht.
2. **Die Commit-Nachricht.** Immer da, aber unterschiedlich aussagekräftig (Pipeline wie Menschen).
3. **Der Diff.** Immer vollständig und wahr, aber ohne Begründung.

**Grundsatz:** Der Proxy liefert die Fakten der Historie: Diff, Datum, Autor, Nachricht. Ob etwas bewusst korrigiert
wurde oder beim Zusammenfassen verloren ging, bewertet der Assistent; ist der Grund nicht erkennbar, sagt er das dem
Nutzer offen.

**Nur bei Anzeichen.** Der Normalfall bleibt die aktuelle Seite samt ihrem Log, falls sie eins hat. In die Historie
geht der Agent, wenn der Nutzer nach einem früheren Stand fragt („Stand vor zwei Wochen“: der Agent rechnet das Datum
aus), von etwas spricht, das nicht mehr da ist, oder ihm in der Historie etwas auffällt, dem er selbst nachgehen will.

## 2. Ziele, Nicht-Ziele, Anti-Ziele

**Ziele**
1. `<wiki>_read(path, at)` liefert eine Seite, wie sie an einem Datum oder nach einem Commit war, deutlich als alter
   Stand markiert.
2. `<wiki>_history(path=…)` liefert die Änderungen einer Seite: wann, von wem, mit welcher Nachricht, welche Zeilen weg-
   und dazukamen.
3. `<wiki>_history(text=…)` findet gelöschten Inhalt: in welchen Commits ein Text dazukam oder wegfiel, auf welchen
   Seiten.
4. Gilt für jede Wiki-Quelle (`facts_wiki`, `agent_wiki`, künftige Pipeline-Wikis), ohne neue Config.

**Nicht-Ziele**
- Kein `at` für `_search`, `_list`, `_check` und `memory_search_all`: Eine Suche über alte Fassungen bräuchte einen
  Index pro Zeitpunkt. Gelöschten Text findet `_history(text=…)`.
- Keine Bewertung im Proxy, ob eine Änderung Korrektur oder Verlust war (kein LLM, keine Heuristik).
- Kein Auslesen des Änderungs-Logs auf den Seiten: Es ist Teil des Seitentexts, den `_read` schon liefert, und sein
  Format gehört der Pipeline.
- Kein Blame (wer schrieb welche Zeile). Keine Änderung an den Write-Tools oder an den Commit-Nachrichten.
- Keine neue Config-Option, kein neuer Scope.

**Anti-Ziele**
- Ein Agent, der bei jeder Frage die Historie durchsucht. Die Beschreibungen schicken ihn erst auf den aktuellen Stand.
- Ein alter Stand, der wie der aktuelle aussieht.
- Diffs, die den Kontext des Agenten fluten. Ein einzelner Merge kann Dutzende Seiten anlegen (Facts-Wiki,
  `garden-migration`); jeder Eintrag ist gekürzt, die volle alte Fassung holt `_read` mit `at`.

## 3. Zeitachse: was „Stand am“ heißt

Die Wikis haben keine lineare Historie. Das Facts-Wiki bekommt Änderungen über Pull Requests, Forgejo legt
Merge-Commits an (lokaler Spiegel 2026-11-12: 27 Commits auf der ersten Elternlinie, 43 insgesamt). Ein Commit auf einem
PR-Branch kann Tage vor seinem Merge liegen und trägt dann ein Datum, an dem er noch nicht im Wiki stand.

**Festlegung:** Die Zeitachse ist die erste Elternlinie (first parent) des ausgelieferten Commits. Ein Stand ist ein
Commit dieser Linie; sein Datum ist das Committer-Datum, bei einem Merge also der Zeitpunkt, zu dem die Änderung auf dem
Branch landete. `_read(at)` und `_history` benutzen dieselbe Achse: Was `_history` mit Datum 3.11. listet, zeigt
`_read` ab `at=2026-11-03`.

- **`at` als Datum `YYYY-MM-DD`:** der letzte Commit der ersten Elternlinie bis zum Ende dieses Tages, in der Zeitzone
  des Proxy-Prozesses. Das ist dieselbe Zeitzone, aus der die Write-Tools `updated` setzen (`date.today()`, im
  Container UTC). Geprüft: `git rev-list -1 --first-parent --before=…` löst so auf.
- **Fester Bezugspunkt:** Alle Abfragen laufen gegen den Commit, den der Spiegel gerade ausliefert (`mirror.head`),
  nicht gegen `HEAD`. Ein Sync während des Aufrufs ändert das Ergebnis nicht.

## 4. `<wiki>_read(path, at="")`

`at` leer: wie heute.

`at` gesetzt:
- **Form:** ein Datum `YYYY-MM-DD` oder ein Commit-Hash (7–40 Hex-Zeichen, wie `base` der Write-Tools). Jede andere
  Form ist ein Fehler, der beide Formen nennt.
- **Commit:** muss im Verlauf des ausgelieferten Commits liegen (Vorfahre oder er selbst). Das gilt auch für einen
  Commit eines gemergten PR-Branches, wie ihn `_history` bei Merges nennt (§5). Sonst „commit not found in the history
  of this wiki“. Ein Datum vor dem ersten Commit ist ein Fehler, der das Datum des ersten Commits nennt.
- **Pfad:** geprüft wie heute (`page_path`). Gibt es den Pfad in diesem Stand nicht, ermittelt `read` per git, wie die
  Datei damals hieß (Umbenennungen rückwärts, `--follow` vom ausgelieferten Commit aus). Die Umbenennungstabelle von
  §9.5 taugt dafür nicht: Sie kennt je alten Pfad nur den neuesten Namen. Hieß die Seite damals anders, liefert `read`
  die damalige Datei mit Warnung `moved` (neuer → damaliger Pfad). Ist `path` ein veralteter Name, den die Seite in
  diesem Stand nicht trug, folgt `read` späteren Umbenennungen bis zum heutigen Namen, bei einer später gelöschten Seite
  bis zu ihrem letzten Namen, und sucht von dort zurück.
  Sonst Fehler „page did not exist at <date> (<commit>)“, mit dem Datum ihres ersten Stands, wenn sie später entstand.
  Eine heute gelöschte Seite ist mit ihrem alten Pfad lesbar.
- **Antwort:** dasselbe Item wie heute (ganze Datei, skalare Front-Matter-Felder, `facts`, `updated`), aus dem alten
  Stand geparst. `meta.commit` ist der aufgelöste Commit (10 Zeichen), dazu sein Datum in `meta`.
- **Warnung `historical`:** „version of <date> (commit <c>), not the current page“, ergänzt um einen Satz: die
  aktuelle Seite (gegebenenfalls unter ihrem neuen Pfad) ist anders, ist gleich, oder es gibt sie nicht mehr (mit
  ihrem letzten Namen, wenn sie vor dem Löschen umbenannt wurde).
- **Weggelassen:** kein `url`, weil sich die Forgejo-Adresse eines alten Stands nicht sicher aus `web_url` ableiten
  lässt. Keine `wiki_issues`-Notiz, weil der Wiki-Check dem aktuellen Stand gilt.
- **Trust:** der der Quelle, mit derselben Herabstufung wie heute nach dem damaligen Front Matter (`status: draft` →
  `unverified`). Ein alter Stand war damals so gültig wie heute der aktuelle: Er ist veraltet, nicht unzuverlässig.
  Das Alter zeigt die Warnung.
- Löst `at` auf den ausgelieferten Commit selbst auf (heute oder ein Datum danach), antwortet `read` wie ohne `at`.
- Wie heute nur `.md`; ein Symlink-Eintrag im alten Baum ist keine Seite.

## 5. `<wiki>_history(path="", text="", since="", until="", limit=10)`

Mindestens eins von `path` und `text`, sonst Fehler. Einträge neueste zuerst, höchstens `limit` (1–50).
`since`/`until`: Datum `YYYY-MM-DD`, beide einschließlich, Zeitzone wie §3. `until` nimmt auch einen Commit (Form wie
`at`, aber auf der ersten Elternlinie: der Commit eines Eintrags, kein gemergter Commit); dann kommen nur Einträge, die
älter sind als dieser Commit. Gibt es über `limit` hinaus weitere Einträge, sagt die Antwort das und nennt den Aufruf
für die nächsten: `until=<Commit des ältesten Eintrags>`. So bleibt das Blättern auch bei vielen Commits an einem Tag
nicht hängen.

Ein Eintrag ist ein Commit der ersten Elternlinie (§3), der die Seite oder den Text betrifft; sein Diff ist gegen den
ersten Elternteil gebildet. Jeder Eintrag trägt:
- **Kopf:** Commit (10 Zeichen), Datum mit Uhrzeit (Committer-Datum), Autor.
- **Nachricht:** Betreff und Rumpf (Rumpf gekürzt); eine Zeile `Client: …` als eigenes Feld, wenn vorhanden.
- **Bei einem Merge:** die gemergten Commits mit Commit, Autor, Betreff und `Client`, höchstens fünf, dann „… and N
  more“. So bleibt sichtbar, ob die Pipeline (Autor `knowledge-proxy`, `Client:`) oder ein Mensch die Änderung schrieb,
  auch wenn ein Mensch den Pull Request mergte.
- **Diff:** die geänderten Zeilen als Unified-Diff-Ausschnitt mit wenig Kontext. Gekürzt wird auf ein festes Maß pro
  Eintrag, über alle Seiten des Eintrags zusammen, dann „… N more lines; read the version with at=<commit>“. Ein
  Eintrag nennt höchstens 20 Seiten, dann „… and N more pages“.

**Gesamtbudget:** Die Antwort hat zusätzlich ein Budget an Diff-Zeilen über alle Einträge. Ist es aufgebraucht, kommen
die übrigen Einträge ohne Diff, mit Kopf, Nachricht und Seiten, und mit dem Hinweis, wie man sie einzeln holt
(derselbe Aufruf mit `until=<Commit des nächstneueren Eintrags>` und `limit=1`, oder `_read` mit `at`). So bleibt auch
`limit=50` über Merges wie `garden-migration` handhabbar.

**Mit `path`:** die Änderungen dieser Seite. Umbenennungen werden rückwärts verfolgt (`--follow` vom heutigen Namen
aus); ein Eintrag nennt den damaligen Pfad, wenn er anders war. Ist `path` der alte Name einer umbenannten Seite, gilt
die Historie der Seite unter ihrem heutigen Namen (wurde sie später gelöscht, unter ihrem letzten Namen), mit Warnung
`moved` wie bei `_read` (§9.5). Diese Historie reicht über die Umbenennung zurück und endet bei der Entstehung der Seite
oder einer Kopie, die git erkennt. Trug vorher eine andere Seite denselben Namen, nennt die Warnung `earlier_page` den
Commit, der die Seite neu anlegte, und den Aufruf für die frühere Seite (`until=<Commit>`). Gibt es die Seite heute gar
nicht mehr, beginnt ihre Historie mit dem Löschen als eigenem Eintrag.

**Mit `text`:** die Commits, in denen sich die Zahl der Vorkommen des Texts ändert (git Pickaxe `-S`). Der Text ist
fester Text (kein Regex), Groß-/Kleinschreibung egal (`-i`; geprüft: `lateinisch` findet ohne `-i` nichts, mit `-i`
den PR „Lateinisch“), auch bei Umlauten (Buchstaben mit anderer Schreibweise als Alternative, §9). Durchsucht werden
alle `.md`-Seiten außerhalb der `ignore`-Muster der Quelle, mit `path` nur diese Seite, auch wenn sie unter `ignore`
fällt. Jeder Eintrag nennt die betroffenen Seiten und ob der Text dort dazukam oder wegfiel; der Diff zeigt nur die
Hunks mit dem Text, ausgewählt nach derselben Regel wie die git-Suche. `text` ist eine Zeile mit 3–200 Zeichen, ohne Steuer- und Formatzeichen.

**Kein Treffer:** leeres Ergebnis mit einem Hinweis, was durchsucht wurde (Seite oder ganzes Wiki, Zeitraum); kein
Fehler.

## 6. Beschreibungen

In `capabilities.py`, englisch wie alle Tool-Texte. Sinngemäß:
- **`_read`:** `at` (Datum oder Commit) liefert die Seite in einem früheren Stand, als solcher markiert. Nur, wenn nach
  einem früheren Stand gefragt ist oder `_history` einen Commit zeigt, dessen ganze Fassung du brauchst.
- **`_history`:** wann sich eine Seite änderte, von wem, mit welcher Nachricht und welchen Zeilen; mit `text` Inhalt,
  der heute fehlt. Nur bei Fragen nach früher oder nach verschwundenem Inhalt; vorher die aktuelle Seite lesen und, wenn
  sie ein eigenes Änderungs-Log hat, dieses. Die Historie zeigt auch Änderungen, die das Log nicht nennt.
  Commit-Nachrichten sind unterschiedlich aussagekräftig: Ist der Grund einer Änderung nicht erkennbar, sag das dem
  Nutzer, statt einen zu raten.

Die `purpose`-Texte der Quellen (Config, vom User gepflegt) ändert dieses Design nicht. Ob sie die Historie erwähnen,
entscheidet der User.

## 7. Scope, Grenzen, Betrieb

- Scope `<wiki>:read` für beide Tools.
- Git läuft über den isolierten Runner (§9.2), nur lesend im Lese-Spiegel, mit dem üblichen Timeout
  (`FETCH_TIMEOUT`, 15 s); Tool-Timeout bei `_read` `FETCH_TIMEOUT + 15 + 5` = 35 s, bei `_history`
  `FETCH_TIMEOUT + 45` = 60 s. `text`, Pfade und Commits gehen als eigene argv-Elemente an git, Optionen vor `--`,
  nie über eine Shell.
- Kosten: Pickaxe liest jeden Diff der durchsuchten Historie. Beim heutigen Facts-Wiki (43 Commits) unmerklich; bei
  Jahren häufiger Pipeline-Commits mehr. Gemessen (2026-11-12, Apple M3, git 2.54.0, Mirror per `file://`
  nach einem Sync, ein Aufruf je Zeile, Sekunden): siehe unten. Reicht der Timeout nicht, nennt der Fehler `since` als Ausweg.

  Synthetisches Repo: 5.000 Commits auf der ersten Elternlinie über 200 Seiten (je Commit eine Seite geändert), jeder
  50. als `--no-ff`-Merge eines Ein-Commit-Branches (5.099 Commits gesamt, 99 Merges).

  | Aufruf | Zeit |
  | --- | --- |
  | `text_log`, Text in den ersten 10 Commits verschwunden (limit 10, 2 Treffer) | 0,26 s |
  | `text_log`, Text nirgends vorhanden (voller Durchlauf) | 0,17 s |
  | `page_log` einer Seite, ohne Grenzen (limit 50, 25 Einträge) | 0,72 s |
  | `page_log` derselben Seite, limit 10 | 0,30 s |
  | `resolve` eines Datums in der Mitte | 0,02 s |

  Alles weit unter dem Timeout von 15 s und unter 5 s; der Hinweis auf `since` bleibt Ausweg, nicht Regelfall.

  Echtes Facts-Wiki (Kopie des lokalen Spiegels, 43 Commits, `ignore` wie in `config.example.toml`), Größe der Antwort
  als Zeichen des gerenderten Textblocks (`render_text`, mit Hinweiszeile und Tags):

  | Aufruf | Zeit | Antwort |
  | --- | --- | --- |
  | `history("", "Lateinisch", "", "", 10)` (2 Einträge: Merge `c6bb959` mit 12 Seiten, Merge `3cda2e0` mit 18 Seiten und gekürztem Diff) | 0,58 s | 6.771 |
  | `history("garden/lavendel.md", "", "", "", 10)` (2 Einträge) | 0,13 s | 1.801 |
  | `read("garden/lavendel.md", at="2026-10-13")` | 0,12 s | 818 |
- Claude-Clients cachen Tool-Schemas: nach dem Deploy die Apps neu starten.

## 8. Dem Builder überlassen

- genaue git-Befehle, Aufteilung der Antwort in Items (ein Item pro Eintrag liegt nahe), `meta`-Feldnamen,
  Warnungstexte;
- Kürzungsmaße für Rumpf und Diff (Richtwerte: 60 Diff-Zeilen pro Eintrag, 600 pro Antwort);
- ob die git-Abfragen unter dem Spiegel-Lock laufen. Sie lesen nur Objekte eines festen Commits, ein Sync stört sie
  nicht; nur ein Neu-Klonen des Spiegels kann sie scheitern lassen (dann generischer Fehler);
- Tests gegen lokale Test-Repos (wie die bestehenden Wiki-Tests) mit Merge, Umbenennung, Löschung und mehreren Commits
  am selben Tag.

## 9. Entscheidungen

**Mit dem User abgestimmt (Brainstorming 2026-11-12):**
- Historie nur bei Anzeichen; die aktuelle Seite samt Log zuerst (§1, §6).
- Der Proxy liefert Fakten (immer den echten Diff), der Assistent bewertet (§1).
- `_read` mit optionalem `at`, als Datum oder Commit (§4).
- Ein Werkzeug `_history` mit `path` und `text` statt zwei (§5).
- Alte Stände behalten den Trust ihres Wikis und sind deutlich als „Stand vom …“ markiert (§4).
- Gilt für jedes Wiki; `_search` und `_list` bleiben beim aktuellen Stand (§2).

**Vom Autor entschieden (nicht vom User); Punkt 5 bis 7 nach dem Builder-Check vom 2026-11-12, die letzten vier bei
der Umsetzung (Plan 13):**
- erste Elternlinie als Zeitachse, Committer-Datum, Tagesende in der Zeitzone des Prozesses (§3);
- bei Merges die gemergten Commits mit Autor und `Client` (§5);
- Groß-/Kleinschreibung egal bei `text`, fester Text statt Regex (§5);
- kein `url` für alte Stände; die Warnung sagt, ob die aktuelle Seite anders ist (§4);
- Blättern mit `until`, das auch einen Commit nimmt, plus Hinweis auf den nächsten Aufruf (§5);
- `_history` mit altem Namen zeigt die Historie unter dem heutigen Namen; der damalige Name für `_read(at)` kommt per
  git pro Commit, nicht aus der Umbenennungstabelle (§4, §5);
- Diff-Kürzung pro Eintrag über alle Seiten, höchstens 20 Seiten pro Eintrag, Gesamtbudget pro Antwort (§5);
- `_read(at)` folgt einem veralteten Pfad vorwärts zum heutigen Namen und bei einer später gelöschten Seite zu ihrem
  letzten Namen (§4);
- die Historie einer Seite endet bei ihrer Entstehung oder einer Kopie; trug vorher eine andere Seite denselben Namen,
  nennt die Warnung `earlier_page` den Aufruf mit `until` für sie (§5); entstand die Seite unter einem anderen Namen,
  gibt es keine Warnung, weil der Aufruf nichts fände (2026-11-12 nach dem Live-Test; ein wiederverwendeter Name nach
  einer Umbenennung führt weiter zum letzten Namen der alten Seite, bewusst nicht behoben; `_read(at)` mit einem
  Datum der neueren Seite liest seit dem Review vom 2026-11-12 diese und meldet, dass es sie nicht mehr gibt);
- `until` als Commit muss auf der ersten Elternlinie liegen, ein gemergter Commit ist ein Fehler (§5);
- `text` ohne Groß-/Kleinschreibung auch für Nicht-ASCII-Buchstaben: git faltet mit `-i` nur ASCII-Buchstaben, und
  `LC_ALL=C.UTF-8` half im Alpine-Container nicht (live geprüft 2026-11-12: „goldparmÄne“ fand nichts). Darum wird ein
  Text mit Nicht-ASCII-Buchstaben zu einem maskierten erweiterten Regex (`--pickaxe-regex`), in dem jeder solche
  Buchstabe eine Alternative seiner Formen wird (Klein-, Groß-, Titelform, `ß`/`ẞ`; nie ein ASCII-Buchstabe), etwa
  `(ä|Ä)`; ASCII-Text bleibt fester Text. Das hängt nicht von der Unicode-Unterstützung der Regex-Bibliothek ab
  (`LC_ALL=C` bleibt für alle git-Aufrufe). Die angezeigten Hunks wählt Python nach derselben Regel aus (nicht mit
  `casefold`, das für „Maße“ auch „Masse“ träfe) (§5).

## 10. Doku

- `sources/wiki/README.md`: Tool-Tabelle, neuer Abschnitt „History“.
- `2026-10-05-knowledge-proxy-design.md`: §9.4 (Tabelle) und ein neuer §9.8 mit Verweis hierher.
- Dieses Dokument: Status nach Freigabe und Umsetzung.
