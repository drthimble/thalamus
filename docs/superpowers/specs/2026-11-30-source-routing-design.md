# Quellen-Reihenfolge und Wiki-Index: Design (kurz), Stand 2026-11-30

## Anlass und Ziel

Eine Testrunde (Hermes, fünf Fragen über facts_wiki, spine_wiki_full, spine_summary, spine_full, knowledge_v1)
hat gezeigt: Agenten steigen in Hindsight ein (recall/reflect), obwohl eine Wiki-Seite die bessere Antwort pro Token
wäre, und erkennen veraltete Themenseiten nicht. Ursache in Thalamus: Jeder `purpose` beschreibt nur seine eigene
Quelle („check here first“, „start with explore“), eine Reihenfolge *zwischen* Quellen steht nirgends; und
`<wiki>_list` liefert nur Pfad, Titel, Typ, also kein Datum, an dem ein Agent eine veraltete Seite erkennen könnte.

Ziel: bessere Standards für alle Installationen, nicht für eine Konfiguration, einen Datensatz oder einen Agenten.
Die Testrunde ist ein Messpunkt.

## Ziele, Nicht-Ziele

- Ziel: Jeder Client bekommt in den Instructions eine erzeugte Standard-Reihenfolge über die Quellen, die er lesen
  darf, mit deren echten Namen. Sie gilt, wenn der Nutzer keine Quelle nennt; nennt er eine, gilt die.
- Ziel: `<wiki>_list` zeigt, was ein Agent zum Auswählen und Einschätzen einer Seite braucht.
- Nicht-Ziel: Zwang. Die Reihenfolge ist ein begründeter Rat.
- Nicht-Ziel: LLM-erzeugte Zusammenfassung der Purposes (nicht deterministisch, nicht testbar; verworfen).
- Nicht-Ziel: Duplikate in Hindsight-Treffern zusammenfassen (Hindsight hat dafür eine eigene Funktion; später).
- Nicht-Ziel: Spine-Themenmodell (doppelte Themen, fehlende Seiten): eigenes Thema in Spine.
- Anti-Ziel: Purposes, die Nutzer überschreiben, dürfen die Reihenfolge nicht versehentlich entfernen.

## Ansätze

1. **Erzeugte Reihenfolge in den Instructions (gewählt).** `build_instructions` hängt an die Quellenliste einen
   Abschnitt an, gebaut aus Art und Trust der lesbaren Quellen. Pro Client automatisch richtig, keine neue Abfrage.
   Wirkt nur bei Clients, die die MCP-Instructions ans Modell geben.
2. Neues Tool `memory_index` als Einstieg, auf das alle Tool-Texte verweisen. Wirkt auch ohne Instructions, kostet
   aber einen Aufruf mehr und mehr Bau. Zurückgestellt, bis es viele Quellen gibt oder Messungen zeigen, dass
   Clients die Instructions verlieren.
3. Reihenfolge in die Standard-Purposes schreiben. Verworfen: jeder Purpose spricht nur für sich, und ein eigener
   Purpose eines Nutzers würde die Regel löschen.

## Design

### Instructions (`interfaces/mcp/server.py`, `build_instructions`)

Nach der Quellenliste ein Abschnitt, nur mit Zeilen für vorhandene Quellen, Namen echt eingesetzt:

```
How to choose (unless the user names a source):
1. Pick the sources whose purpose fits the question (list above).
   None clearly fits: memory_search_all, then follow up in the sources it hits.
2. Among fitting sources, go from most to least trustworthy, overview before detail:
   - <wiki> (<trust>): <wiki>_list or <wiki>_search, then <wiki>_read; mind `updated`.
   - <lightrag> (<trust>): <lightrag>_search; <lightrag>_ask for a synthesized answer.
   - <bank> (<trust>): <bank>_explore for an overview, <bank>_recall for specifics, <bank>_reflect for analysis.
3. Sources disagree: say so; for current facts the more trustworthy source wins.
```

- Sortierung: Trust-Rang aufsteigend, bei gleichem Rang Art (wiki vor lightrag vor hindsight: Überblick vor
  Erinnerung), dann Quellreihenfolge. Quellen gleicher Art und gleichen Trusts dürfen in einer Zeile stehen.
- Die Zeile zu memory_search_all nur, wenn der Client das Tool hat.
- Die Werkzeugnamen je Art kommen aus einer Tabelle neben den Capabilities, damit Umbenennungen nicht auseinanderlaufen.
- `Stand.purposes` liefert dafür zusätzlich die Art der Quelle.

### Wiki-Liste (`sources/wiki/capabilities.py`, `list_pages`)

- Pro Seite in `meta` zusätzlich, wenn vorhanden: `description`, `updated` (Page.updated), `status`, `sources`.
  Felder aus dem Seitenkopf, keine Sonderlogik je Wiki.
- Neuer optionaler Parameter `type` (z. B. `topic`), filtert nach dem Typ im Seitenkopf.
- Tool-Text: nennt die neuen Felder und dass `updated` beim Einschätzen der Aktualität hilft.

## Dem Bauenden überlassen

Genaue Formulierung der Texte, Kürzung langer `description`, Testaufteilung. Doku (`docs/tools.md`,
`docs/architecture.md`) nachziehen.

## Messen

Ein kleines Skript stellt dieselben Fragen direkt an Thalamus und zählt Bytes pro Aufruf und ob die passende
Themenseite gefunden wurde; vorher/nachher vergleichbar, unabhängig vom Agenten.
