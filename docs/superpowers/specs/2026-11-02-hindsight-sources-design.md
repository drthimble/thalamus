# Hindsight: volle Metadaten und Herkunft — Design

**Datum:** 2026-11-02
**Status:** Mit dem User abgestimmt und freigegeben (Brainstorming 2026-11-02); umgesetzt mit Plan 12
(`docs/superpowers/plans/2026-11-02-plan-12-hindsight-sources.md`, Live-Probe dort). Ergänzt
`2026-10-05-knowledge-proxy-design.md` (§8 Hindsight) und baut auf Hindsight 1.1.0 auf (Lock seit `09c1f2a`; seit
2026-11-03 Lock 1.2.0, Live-Check von `sources` gegen 1.2.0 ohne Abweichung, Plan-9-Nachtrag vom selben Tag).

## 1. Worum es geht

**Grundsatz des Users:** Die Facade-Tools liefern, was Hindsight über eine Memory sagt, und fügen nur Eigenes hinzu
(Quelle, Trust, Freshness). Der Proxy entscheidet nicht, welche Information über eine Memory ein Agent braucht.

Heute verwirft `memory_item` (`sources/hindsight/capabilities.py`) Felder, die Information über die Memory tragen, und
die Tools zeigen nicht, woher eine Aussage stammt:

- **Observations ohne Herkunft.** Eine Observation (von Hindsight verdichtete Zusammenfassung) hat weder `document`
  noch einen Verweis auf die Fakten, aus denen sie entstand. `hindsight_explore` bevorzugt Observations, also hat der
  größte Teil seiner Memories keine Herkunft.
- **`reflect` ohne Belege.** `hindsight_reflect` liefert nur den Antworttext. Seit Hindsight 1.1.0 (PR #5677) nennt
  `based_on` die Memories, die die Antwort tatsächlich benutzt hat (vorher fiel es auf alle abgerufenen zurück).
- **Verworfene Felder:** `context`, das Ende eines Zeitraums und, wo `date` das Ereignisdatum zeigt, wann es gesagt
  wurde (§3).

Anlass war zudem ein Fall veralteter Fakten (ein LiteLLM-Test, den Hindsight als laufende Nutzung meldet). Den löst
dieses Design nicht (Ursache sind fehlende Daten, kein Abfrageproblem), aber `until` zeigt künftig, wenn Hindsight
ein Ende kennt.

## 2. Ziele, Nicht-Ziele, Anti-Ziele

**Ziele**
1. Jedes Memory-Item (`hindsight_recall`, `hindsight_explore`, `memory_search_all`, Smoke) trägt zusätzlich
   `context`, `until` und `mentioned`, sobald Hindsight einen Wert hat.
2. `hindsight_recall(…, sources=true)` liefert zu jeder Observation die Fakten, aus denen sie entstand, mit Datum,
   Kanal (`document`) und `context`.
3. `hindsight_reflect(…, sources=true)` liefert nach der Antwort die Memories, auf denen sie beruht.

Ein Agent kann damit eine Aussage belegen: was gesagt wurde, wann und in welchem Gespräch (`document`).

**Nicht-Ziele**
- Keine Scores von Hindsight, nirgends: Sie bewerten nur die eine Anfrage, die Reihenfolge zeigt den Rang schon, und
  `memory_search_all` hat einen eigenen Score auf anderer Skala (der User hat Scores in `explore` am 2026-10-15
  wieder entfernt).
- Kein Rohtext aus Hindsight (`include_chunks`): Hindsight ist keine Dokumentdatenbank. Die Chunks sind Ausschnitte
  von etwa 3000 Zeichen aus dem Gesprächstext der Pipeline, mitten im Satz geschnitten, mit System-Reminders,
  Tool-Ausgaben und allem, was je in einen Chat kopiert wurde. Das vollständige Gespräch liegt im Spine der
  knowledge-pipeline (§6); ein Tool, das Gespräche liest, gehört dorthin, nicht in dieses Design.
- Kein `chunk_id` (verweist auf Text, den kein Tool holen kann), keine Entities (in der Bank leer), keine
  Diagnosefelder (`trace`, `usage`), keine leeren Felder. Sie kommen hinzu, wenn sie Information tragen.
- `explore` ändert seinen Ablauf nicht und bekommt kein `sources`. Die Messung, dass seine Memories überwiegend nicht
  die Belege seiner Orientierung sind (§3), bleibt eine Notiz für später.
- Kein neues Facade-Tool, kein `get_memory`/`get_document`, keine Änderung an der Allowlist der Mini-Instanz.

**Anti-Ziele**
- Ergebnisse, die ohne Opt-in größer werden als nötig: `sources` ist aus, bis ein Agent es einschaltet.
- Ein zweiter Score in `memory_search_all`.

## 3. Upstream (Hindsight 1.1.0, geprüft 2026-11-02)

Live-Probe gegen die Mini-Instanz (direkt mit `knowledge-proxy.local.toml`) und Quellcode `v1.1.0`
(`hindsight-api-slim/hindsight_api/mcp_tools.py`). Alle benutzten Parameter stehen schon im Lock.

**`recall`-Ergebnis:** `results` plus immer die Schlüssel `chunks`, `entities`, `source_facts`,
`source_facts_truncated`, `trace` (`null`, solange nicht angefordert). Felder eines Ergebnisses über 100 Memories
aus drei Anfragen: `id`, `text`, `fact_type`, `occurred_start`, `mentioned_at`, `tags`, `document_id` (heute benutzt);
`scores` 100-mal gefüllt, `chunk_id` 60, `context` 22, `occurred_end` 21; `entities`, `metadata`, `source_fact_ids`
nie (ohne `include_source_facts`).

`context` ist ein kurzer Anlass (z. B. „Crowdsec-Implementierung überprüfen“), nie im `text` enthalten; über vier
Anfragen 57-mal gefüllt, höchstens 460 Zeichen.

**Mit `include_source_facts=true`** (`max_source_facts_tokens`, Upstream-Default 4096): Jede Observation trägt
`source_fact_ids` (Liste von Fakt-IDs), `source_facts` ist ein Dict ID → Fakt. Ein Fakt hat dieselben Felder wie ein
Ergebnis (`id`, `text`, `fact_type` = `world`/`experience`, `context`, `occurred_start`, `occurred_end`,
`mentioned_at`, `document_id`, `tags`, `metadata`, `chunk_id`; `entities`, `source_fact_ids`, `scores` `null`).
`source_facts_truncated` ist `true`, wenn das Token-Limit Fakten abgeschnitten hat. Probe mit
`prefer_observations=false` wie in `hindsight_recall` (Frage zu LiteLLM, Budget `mid`, beide Limits 4096): 29
Ergebnisse, davon 21 Observations, alle mit Quellen; 96 verschiedene Quell-IDs, 44 Fakten geliefert (abgeschnitten),
2 davon auch Ergebnisse; Roh-JSON 83k Zeichen. Mit kleineren Limits (1500) wuchs ein Recall von 17k auf 25k Zeichen.

**`reflect` mit `include_based_on=true`:** `based_on` ist ein Dict nach Typ: `world`, `experience`, `opinion`,
`observation`, `mental-models` (Listen faktförmiger Einträge wie oben) und `directives` (Einträge `id`, `name`,
`content`, z. B. „Currency over staleness“). Fakten tragen `fact_type`, `mentioned_at`, `document_id`;
Observations kein `document_id` (wie im Recall) und keine `source_fact_ids`. Ein Mental-Model-Eintrag hat
`fact_type` `mental-models`, `id` wie `homelab-arch`, `text` = „Name: Inhalt“ (Markdown), `context`, sonst nichts
(kein Datum, kein `document_id`). Mental Models sind Hindsights synthetisierte Übersichten; eine Knowledge Page
hängt an einem, aber nicht jedes ist eine Page (seit 1.1.0 getrennt, PR #5759). Am 2026-11-02 war der Seitenbaum
leer, `homelab-arch` also ein eigenständiges Mental Model; seine ID ist keine `page_id` (`kp-…`).
Probe mit Budget `low`, drei Fragen: 29–32 Memories (davon 1–2 Mental Models) und 5 Directives; als Items heutigen
Formats 20–30k Zeichen; die Antwort dauerte 22–24 s wie ohne `based_on`. Zum Vergleich: `explore` lieferte zu
denselben Fragen 59–68 Memories (62–74k Zeichen), davon nur 5–8 aus `based_on` seiner Orientierung.

## 4. Die Felder

`memory_item` bekommt drei optionale `meta`-Felder (Strings, damit sie im Textblock erscheinen):

| Feld | Aus | Wann |
|---|---|---|
| `until` | `occurred_end`, erste 10 Zeichen | wenn gesetzt |
| `mentioned` | `mentioned_at`, erste 10 Zeichen | wenn `date` aus `occurred_start` stammt und der Typ keine Observation ist (bei Observations steht `mentioned_at` schon als `updated`); entfällt, wenn gleich `date` |
| `context` | `context`, getrimmt, ohne Längenlimit (gemessen höchstens 460 Zeichen) | wenn nicht leer |

`date` und `updated` bleiben, wie sie sind (`date` = `occurred_start`, sonst `mentioned_at`). Platzhalterdaten
(Jahr 1/9999) räumt Hindsight seit 1.1.0 selbst ab (PR #5828); der Proxy behandelt sie nicht.

## 5. Die Tools

**`hindsight_recall(query, budget="mid", max_tokens=None, sources=False)`**
- `sources=false`: Aufruf wie heute; es geht kein `include_*`-Argument mit (Upstream-Default `false`, nicht per Bank
  konfigurierbar).
- `sources=true`: zusätzlich `include_source_facts=true` und `max_source_facts_tokens` aus der Config
  (`sources_max_tokens`, Default 4096 wie Hindsight). `max_tokens` begrenzt weiter nur die Ergebnisse.
  `prefer_observations` bleibt `false`: `sources` ändert nicht, welche Ergebnisse kommen, nur was sie mitbringen
  (die Probe in §3 lief so und lieferte 21 Observations mit Quellen).
- Für eine Observation aus `explore` ist der Weg zur Herkunft ein `hindsight_recall` mit `sources=true` zur selben
  Frage; er liefert dieselbe Observation wahrscheinlich, aber nicht sicher (andere Auswahl, `prefer_observations`).
- Jede Observation mit Quellen trägt `meta.sources`: die Fakt-IDs aus `source_fact_ids`, kommagetrennt, in
  Hindsights Reihenfolge, alle (auch abgeschnittene; die ID ist Information).
- Nach den Ergebnissen folgen die gelieferten Quellfakten als eigene Items (`memory_item`), in der Reihenfolge ihrer
  ersten Nennung. Jedes trägt `meta.source_of`: die Refs der Observations, die es nennen, kommagetrennt. Ein Fakt, der
  schon Ergebnis ist, erscheint nur einmal, als Ergebnis, und bekommt dort `source_of`. IDs ohne gelieferten Fakt
  bekommen kein Item.
- `source_facts_truncated` → Warnung `truncated`: nicht alle in `sources` genannten Fakten sind dabei, mit dem
  Limit (`sources_max_tokens=N`).

**`hindsight_reflect(question, budget="low", sources=False)`**
- `sources=true`: zusätzlich `include_based_on=true`. Nach dem Antwort-Item folgen die Belege als Items
  (`memory_item`), in Hindsights Reihenfolge (nach Typ gruppiert, wie geliefert), ohne Doppelte.
- Mental Models werden Items mit `synthesized=true`, `ref` = Hindsights Mental-Model-ID, `meta.type` wie geliefert
  (`mental-models`). Die Beschreibung sagt, dass diese Refs keine `page_id` für `hindsight_pages_read` sind; eine
  Zuordnung zur Page (über den Seitenbaum) gibt es nicht, sie kostete einen zweiten Upstream-Aufruf je Reflect.
- Observations unter den Belegen haben wie im Recall kein `document`; ihre Quellen liefert `hindsight_recall` mit
  `sources=true`.
- `directives` entfallen: Es sind Anweisungen der Bank an Hindsights LLM, keine Quelle von Inhalt; als Items sähen
  sie wie Anweisungen an den Agenten aus.
- Kein Limit für die Zahl der Belege (gemessen 20–30k Zeichen bei `low`, weniger als `explore` ohne Opt-in).

**Beschreibungen** (in `capabilities.py`): `hindsight_recall` nennt `sources` (Quellfakten der Observations, mit
Datum und Gespräch, vergrößert das Ergebnis) und die Felder `until`, `mentioned`, `context`; `hindsight_reflect`
nennt `sources` (die Memories, auf denen die Antwort beruht). `memory_search_all` und `explore` bekommen die Felder
ohne Textänderung, außer der Builder findet dort eine Datumsbeschreibung, die sonst falsch würde.

## 6. Belegen statt Rohtext

Hindsights `document_id` ist dieselbe ID, unter der die knowledge-pipeline das ganze Gespräch in ihrem Spine
(SQLite-Ereignislog, `spine/log.py`) hält: `<quelle>:<sha256(anker)[:32]>`, Anker = UUID des Gesprächs bzw. der
Session (`spine/schema.py`, `compute_document_id`); die Ereignisse tragen u. a. `conversation_uuid` und bei
Claude-Chats den Titel. Ein Agent belegt also mit Kanal, Datum und `document`; wer das Gespräch selbst lesen will,
bekommt es künftig über den Spine (Titel, Nachrichten, bei Claude-Chats ein Link). Das ist ein späterer Schritt auf der
Pipeline-Seite, nicht Teil dieses Designs.

## 7. Drift, Lock, Clients

- Lock und `USED_BY` bleiben: `include_source_facts`, `max_source_facts_tokens` und `include_based_on` sind
  Parameter der gepinnten Tools.
- Die Facade-Schemas von `hindsight_recall` und `hindsight_reflect` bekommen einen Parameter. Claude-Clients cachen
  Tool-Schemas (Erfahrung 2026-10-15): nach dem Deploy die Apps neu starten.

## 8. Dem Builder überlassen

- Name und Platz der Config-Option (`sources_max_tokens` im `[sources.<name>]`-Abschnitt ist der Vorschlag) und der
  genaue Warnungstext.
- Reihenfolge der `meta`-Schlüssel.
- Fakes: der Fake-Server bekommt `include_source_facts`/`max_source_facts_tokens` an `recall` und
  `include_based_on` an `reflect` mit den Formen aus §3 (die Feldlisten dort stammen aus der Live-Probe; ein
  eigener Probe-Schritt vor dem Bau ist nicht nötig). Tests nur gegen Fakes.
- Abschluss vor dem Merge: Live-Probe von `sources` an Recall und Reflect gegen die Mini-Instanz, direkt vom Laptop
  mit `/Users/me/PycharmProjects/knowledge-proxy/knowledge-proxy.local.toml` (gitignored, im Haupt-Checkout;
  Hindsight ist für den Laptop freigegeben, der User hat diesen Weg am 2026-10-28 und 2026-11-02 gewählt), danach
  Größen und Laufzeit kurz notieren. Merge und Push nur auf Wort des Users.

## 8a. Vom Autor entschieden (Builder-Check 2026-11-02)

Ein frischer Reviewer las das Dokument als Builder; seine Fragen beantwortete eine zweite Live-Probe (§3). Diese
Punkte hat der Autor entschieden, nicht der User:
- `ref` der Mental-Model-Belege ist ihre eigene ID, ohne Zuordnung zur Page (§5).
- `sources` lässt `prefer_observations` auf `false` (§5).
- `context` ohne Längenlimit (§4).
- `mentioned` entfällt, wenn es gleich `date` ist (§4).
- `meta.sources` nennt alle Quell-IDs, auch abgeschnittene; Items nur für gelieferte Fakten (§5).
- Kein Limit für die Zahl der Reflect-Belege; `sources_max_tokens` übernimmt Hindsights Default 4096 (§5).
- `directives` entfallen (§5).

## 9. Doku

- `sources/hindsight/README.md`: Tabelle (Felder, `sources`).
- `2026-10-05-knowledge-proxy-design.md` §8: Hindsight-Tabelle und Item-Abbildung.
- Dieses Dokument: Status nach Freigabe und Umsetzung.
