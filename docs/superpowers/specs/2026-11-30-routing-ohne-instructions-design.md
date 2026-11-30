# Reihenfolge auch ohne Instructions: Design (kurz), Stand 2026-11-30

## Anlass

Die zweite Hermes-Runde (2026-11-30, nach Plan 23 und 24) hat gezeigt: Hermes reicht die MCP-Server-Instructions
nicht an das Modell weiter. Auf die Bitte, „How to choose“ zu zitieren, antwortet es, es sehe nur die
Tool-Beschreibungen; `list_resources` sei leer. Die erzeugte Reihenfolge und der Einstieg über INDEX.md erreichen
solche Clients also nicht. Das Design von Plan 23 hatte genau diese Messung als Auslöser für ein eigenes Tool genannt.

Zweiter Fund: Bei Q2 (aktuelle LLM-Empfehlung) war der oberste Wiki-Treffer eine Chat-Seite vom April, die neuere
Entscheidung vom November stand nur in Hindsight. Beide Quellen haben denselben Trust; die Konfliktregel („the more
trustworthy source wins“) entscheidet das nicht.

Ziel wie bisher: bessere Standards für alle Installationen, nicht für Hermes oder diese Konfiguration.

## Ansatz: vier Wege, ein Text

Jeder Weg erreicht andere Clients; sie schließen sich nicht aus.

| Weg | erreicht | Inhalt |
|---|---|---|
| Instructions (vorhanden) | Clients, die sie ans Modell geben | erzeugter Text je Client |
| Resource `thalamus://guide` (neu, C) | Clients, die Resources lesen | derselbe Text |
| Tool `memory_guide` (neu, B) | jeden Client, der Tools sieht | derselbe Text |
| Hinweise in Wiki-Tool-Texten und Standard-Purposes (A) | Agenten, die nichts gezielt abrufen | Einstieg über INDEX.md/README.md, Zeitregel |

B und C liefern genau den Text der Instructions, erzeugt beim Abruf für den anfragenden Client (nur seine lesbaren
Quellen). Eine Quelle der Wahrheit: `build_instructions`.

## Design

### Zeitregel (Schritt 3 und Standard-Purposes)

- Schritt 3 der Reihenfolge wird: „3. Sources disagree: say so; for current facts the more trustworthy source wins;
  at the same trust, for decisions and preferences the newer one wins (compare dates).“
- Die Standard-Purposes der Gesprächsquellen bekommen denselben Gedanken als angehängten Satz, eine Konstante für
  alle, damit er auch Clients erreicht, die nur Tool-Beschreibungen sehen: Hindsight (`DEFAULT_PURPOSE`),
  Spine-Hindsight (`HINDSIGHT_PURPOSE`), Spine-Wiki (`WIKI_PURPOSE`). Sonst bleiben die Texte, wie sie sind; keine
  Ausnahme für eine Art (Hindsight behält „for past context and decisions this memory wins“).
- Eigene Purposes eines Nutzers bleiben unberührt; die Regel erreicht ihn über Schritt 3 (Instructions, B, C).

### Einstieg in Wiki-Tool-Texten (A)

`<wiki>_search` und `<wiki>_list` nennen allgemein: „For an overview read the wiki's INDEX.md or README.md with
<wiki>_read, if it has one.“ Statisch, ohne Kenntnis der Seiten; der genaue Einstieg je Wiki steht weiter in der
erzeugten Reihenfolge.

### Tool `memory_guide` (B)

- Ohne Argumente; Antwort: der Text von `build_instructions` für den Aufrufer, als Text.
- Angeboten jedem Token mit mindestens einem Leserecht, unabhängig davon, ob `memory_search_all` konfiguriert ist.
- Läuft sofort, auch bei einem Token mit `wait` (kein Ticket).
- Beschreibung: „Which of your memory sources fits a question and in which order to use them: every source you may
  read with its trust and purpose, and the suggested order. Call it first when unsure where to look.“

### Resource `thalamus://guide` (C)

- Name `guide`, Typ `text/plain`, Beschreibung wie das Tool, Inhalt derselbe Text.
- Gelistet und lesbar nur mit mindestens einem Leserecht; sonst nicht vorhanden.
- FastMCP 4 erlaubt Resources im selben `Provider` wie die Tools (`_list_resources`, `_get_resource`); der Aufrufer
  kommt wie bei den Tools aus dem Token. Geprüft: `_principal()` hängt nur am Access-Token der Anfrage.

## Nicht-Ziele

- Themen-Zersplitterung in Spine (mehrere kleine Themen zu einer Frage, z. B. `ai/llm`, `ai/model-selection`,
  `ai/qwen-models`): eigenes Spine-Thema.
- MCP-Prompts als fünfter Weg: erst, wenn ein Client sie nachweislich nutzt.
- Den Text in jede Tool-Beschreibung kopieren: zu groß, und die Beschreibungen hängen nicht am Client.

## Messen

Neue Hermes-Runde mit denselben fünf Fragen: ruft Hermes `memory_guide` oder liest es `thalamus://guide`, und steigt
es dann über INDEX.md ein? Q2 zeigt, ob die Zeitregel greift.
