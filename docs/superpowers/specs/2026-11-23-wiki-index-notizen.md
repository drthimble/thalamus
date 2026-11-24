# Wiki-Index (README.md + INDEX.md): Notizen, Stand 2026-11-23

INDEX.md als Index ausgeliefert (Plan 14); ein erzeugter INDEX.md bleibt offen.

**Status: Brainstorming, nichts entschieden.** Ausgangspunkt: Spine (knowledge-pipeline v2)
schreibt künftig an der Wurzel jedes Wikis eine kurze `README.md` und eine volle `INDEX.md`; die Facts-Wiki
soll dieselbe Grundstruktur bekommen. Spine v2 ist selbst in Arbeit, Details unten sind Momentaufnahmen.

## Was schon da ist

- **Proxy (Plan 14):** `is_index` gilt für `README.md` und `INDEX.md` (`rules.py`), die
  INDEX-Meldung heißt „not linked from any README.md or INDEX.md“, Spec §10 nachgezogen, Tests grün.
  Spine wartet auf Bescheid, sobald das ausgeliefert ist (dann nimmt Spine `INDEX.md` aus `ignore`).
- **Facts-Wiki:** Branch `index-structure` auf Forgejo (gepusht, PR noch nicht angelegt): kurze README
  (Themen, kein „Recently added“: von Hand gepflegt veraltet es), handgeschriebene INDEX.md als Baum, Ordner-READMEs
  bleiben, SCHEMA.md beschreibt die Struktur, `INDEX.md` vorerst in `ignore` (der laufende Proxy kennt sie
  noch nicht). Gefunden: `kitchen/desserts/oma-geburtstagskuchen.md` hat das H1 „Milcheis“.

## Bisher besprochen

- **INDEX.md soll erzeugt werden, auch vom Proxy** (bewusste Abkehr vom Nicht-Ziel „automatisch generierte
  README-Indizes“ der Spec §2).
  - Beim Schreiben/Vorschlagen eines Agenten erzeugt der Proxy INDEX.md neu, im selben PR; das holt auch
    veraltete Handänderungen nach.
  - Der Kontroll-Lauf (`check.py`, nur main) meldet einen veralteten Index und öffnet dann einen PR, der nur
    INDEX.md erneuert: fester Branch (z. B. `kp/index`), überschrieben; Forgejo verweigert einen zweiten PR
    für denselben Branch (409, beim Bau prüfen). Der Proxy pusht nie auf main (minimale Rechte).
  - Überholter Index-PR (Race mit einem Agenten-PR): der Nutzer löscht ihn; versehentlich gemergt repariert
    ihn der nächste Kontroll-Lauf.
  - Erzeugung pro Wiki einschaltbar, Vorschlag: Schalter in `wiki-schema.toml`.
- **Spine und Proxy dürfen beide INDEX.md schreiben**, wenn sie dasselbe Format nach derselben Regel
  erzeugen. Der Index enthält nur, was im Repo steht.
- **Facts-Wiki als „nur Proxy“ ist denkbar; Spine-Wikis als „nur Spine“ eher nicht:** Agenten sollen dort
  eigene Seiten schreiben und vielleicht Themenseiten korrigieren (temporär, aber Spine nimmt die alte
  Fassung beim Neuaufbau mit in die Betrachtung).

## Befunde aus Spine v2 (Momentaufnahme)

- Layout: `pages/<area>/<topic>[/<sub>].md` (erzeugt, `synthesized: true`), `notes/` (von Hand, nie
  angefasst), `chats/<year>/…`, `_meta/` (topics.toml, mapping.toml, review.md, pages/*.json).
- Spines INDEX.md ist ein **Themen-Index**: nur aufgestiegene Themen; je Zeile Titel, Beschreibung,
  Chat-Zahl, Zeitraum, ruhend; darunter Kandidaten (Themen ohne Seite). `notes/` erscheint nie, eigene
  Seiten unter `pages/` nur, wenn ihr Thema aufgestiegen ist: von Agenten geschriebene Seiten wären
  im Index unsichtbar.
- Das Themenmodell entsteht nur aus Repo-Dateien (Chat-Köpfe, topics.toml, mapping.toml); nicht im Repo:
  die Schwellwerte (spine.toml), das heutige Datum (ruhend) und die Sprache (nur `[[sink]] language`).
- INDEX.md steht in Spines `_GENERATED`: bei Merge-Konflikt nimmt Spine seine Seite, jeder Lauf schreibt
  neu. Verschiedene Formate führen also nur zu Hin-und-her, nicht zu Schaden.
- Seitenköpfe tragen schon `title`, `description`, `area`, `parent`, `status`, `sources` (Chat-Zahl).

## Ideen (offen)

- **A. INDEX.md = reiner Seitenbaum nach gemeinsamer Regel** (Titel + Beschreibung aus dem Kopf). Spines
  Themensicht (Zahlen, Zeitraum, Kandidaten) zieht in README oder `_meta/`. Schließt die Lücke für
  `notes/` und eigene Seiten. Gleicher Testfall (Beispiel-Wiki → erwartete INDEX.md) in beiden Repos.
- **B. Getrennter Besitz:** Spine besitzt INDEX.md und `pages/`; Agenten/Proxy besitzen `notes/` samt
  `notes/README.md`, Spines INDEX verlinkt sie nur. Kein gemeinsames Format nötig. Passt nicht ganz,
  wenn Agenten auch Themenseiten korrigieren sollen.
- **C. Kopffelder als allgemeine Indexzeile:** `wiki-schema.toml` nennt die Felder (z. B. `description`,
  `sources`), der Proxy rendert sie ohne Spines Logik. Hilft nicht für Kandidaten.
- **Unabhängig:** Spine schreibt die Sprache des Wikis in `wiki-schema.toml`, damit der Proxy weiß, in
  welcher Sprache er Überschriften schreibt.

## Nächste offene Frage

Agenten schreiben in Spine-Wikis eigene Seiten (und korrigieren evtl. Themenseiten): Wo liegen die eigenen
Seiten (`notes/`, `pages/` ohne `synthesized`), und wie kommen sie in den Index — über A, B oder etwas
Drittes?
