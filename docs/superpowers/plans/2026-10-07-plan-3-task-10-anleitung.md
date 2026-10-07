# Plan 3, Task 10: Facts-Wiki auf Format v2 migrieren (manuell)

> **Erledigt 2026-10-07** (Facts-PR #2, Merge-Commit `f016da4`). Das Skript ist seitdem gelöscht; die Befehle
> unten laufen nur noch mit einem Checkout von `8ca236f`.

Braucht deinen Schreibzugang zum Facts-Repo in Forgejo und dein Urteil im Review, läuft also bei dir.
Dauer: etwa 30–45 Minuten, das meiste ist Diff lesen. Das Skript ändert nur den frischen Klon und pusht
nie; Push, PR und Merge machst du. Es braucht keinen Proxy-Token: der Klon läuft über deinen normalen
git-Zugang, der Commit mit deiner git-Identität (und ggf. Signatur).

**Wann:** nach dem Merge von `feat/plan-3-wiki-format-v2` nach `main`, im Haupt-Checkout (dort liegt
`scripts/migrate_wiki_v2.py`). Alle `uv run`-Befehle dort ausführen:

```bash
cd /Users/me/PycharmProjects/knowledge-proxy
```

## 1. Frischer Klon

```bash
git clone https://git.example.com/tcgoellnitz/facts.git /tmp/facts-v2
```

```bash
git -C /tmp/facts-v2 status
```

Erwartet: Branch `main`, nichts zu committen. Den Klon nicht im Finder öffnen: eine `.DS_Store` ist eine
unversionierte Datei, und `--apply` bricht dann mit „working tree is not clean“ ab.

## 2. Vorabprüfung: `Last updated` nur oben auf der Seite

Das Skript nimmt pro Seite die **erste** Zeile `> Last updated: …`, auch wenn sie in einem Codeblock
steht, entfernt sie und nimmt ihr Datum. Prüfen, dass es keine solche Zeile weiter unten gibt:

```bash
git -C /tmp/facts-v2 -c core.quotePath=false grep -n -i 'Last updated:' -- ':!skill' ':!SCHEMA.md' ':!*README.md' | awk -F: '$2 > 4'
```

Erwartet: keine Ausgabe. Für jede ausgegebene Seite nach Schritt 4: Hat sie weiter oben eine eigene
`Last updated`-Zeile, hat das Skript jene genommen, und die ausgegebene steht noch da (im Codeblock
richtig, sonst löschen). Hat sie oben keine, hat das Skript die ausgegebene Zeile entfernt und ihr Datum
als `updated` genommen: im Codeblock die Zeile wiederherstellen
(`git -C /tmp/facts-v2 show main:<alter-pfad>`) und `updated` korrigieren.

## 3. Trockenlauf

```bash
uv run python scripts/migrate_wiki_v2.py /tmp/facts-v2
```

Zählen nach Art der Zeile:

```bash
uv run python scripts/migrate_wiki_v2.py /tmp/facts-v2 | cut -c1-14 | sort | uniq -c
```

Erwartet (Stand des Wikis 2026-10-05): 65× `front matter`, 20× `rename`, 6× `links`, 1× `add`
(`wiki-schema.toml`), dazu je eine Zeile für die Leerzeile und `dry run: nothi`. `check`-Zeilen kannte
der Prototyp noch nicht, ihre Zahl ist offen: jede lesen. `draft` nur bei `homelab/host.md`,
`homelab/network.md` und `homelab/services.md`; am Ende `dry run: nothing changed`. Weicht etwas ab oder
hat sich das Wiki seitdem geändert, die Liste lesen:

- **jede `rename`-Zeile:** Umlaute werden zu ae/oe/ue/ss, andere Sonderzeichen (auch `é`) zu `-`;
- **`check … still names …`:** die Datei nennt nach dem Umbenennen noch einen alten Dateinamen, den das
  Skript nicht umschreiben kann (Referenz-Link `[x]: alt_name.md`, HTML-Link, Fließtext). Nach Schritt 4
  von Hand anpassen; Fließtext und Code darfst du stehen lassen;
- **weitere `draft`-Seiten:** dort fehlt die Zeile `> Last updated: JJJJ-MM-TT`, oder ihr Datum ist
  keins (`26.06.2026`, `YYYY-MM-DD`). Sie bekommen das letzte Commit-Datum und `status: draft`. Eine nicht
  erkannte Zeile wie `> **Last updated:** …` bleibt stehen: nach Schritt 4 löschen und ihr Datum als
  `updated` eintragen. Ein entferntes unbrauchbares Datum zeigt `git -C /tmp/facts-v2 show main:<alter-pfad>`.

Bricht schon der Trockenlauf mit `migrate: renaming would overwrite [...]` ab, bekämen zwei Dateien
denselben Namen. Eine davon in `main` von Hand umbenennen (Links mit), committen, pushen, dann bei
Schritt 1 neu anfangen.

## 4. Migration anwenden

```bash
uv run python scripts/migrate_wiki_v2.py /tmp/facts-v2 --apply
```

Erwartet: `committed on branch migrate-wiki-v2 (not pushed)`, danach der Validator-Bericht. Der Plan
erwartete `4 errors, 30 warnings, 0 infos` (Liste unten). Anker prüft der Validator inzwischen so, wie
Forgejo sie bildet (`## Wiki — Schema` → `#wiki-schema`); zusätzliche `LINK`-Fehler zu Ankern sind
möglich und echt (Forgejo findet sie auch nicht).

Bricht `--apply` mit einem Fehler ab (z. B. Commit-Hook oder Signatur): gepusht wurde nichts.

```bash
rm -rf /tmp/facts-v2
```

Dann bei Schritt 1 neu anfangen.

## 5. Diff prüfen

```bash
git -C /tmp/facts-v2 show --stat -M HEAD
```

```bash
git -C /tmp/facts-v2 show -M HEAD -- homelab garden/README.md
```

```bash
git -C /tmp/facts-v2 show -M --name-status --format= HEAD | cut -c1 | sort | uniq -c
```

Erwartet: 20× `R`, 1× `A` (`wiki-schema.toml`), sonst nur `M`, kein `D`. Nur echte Umbenennungen (`R`)
lassen `facts_wiki_read` und die `LINK`-Hinweise alte Pfade finden.

```bash
git -C /tmp/facts-v2 -c core.quotePath=false show -M --format= HEAD | grep '^-' | grep -v '^--- ' | grep -viE '^-> *last updated:|^-$'
```

Erwartet: nur alte Linkzeilen mit dem alten Dateinamen (im Diff steht daneben die `+`-Zeile mit dem
neuen). Jede andere Zeile hat das Skript ungeplant entfernt.

Prüfen:
- die drei Homelab-Drafts stimmen (`status: draft` bleibt, bis die Seiten fertig sind);
- die Zählung oben stimmt;
- die Dateien aus `check`-Zeilen und Schritt 2;
- weitere unfertige Seiten bei Bedarf selbst auf `status: draft` setzen.

## 6. Befunde beheben und `SCHEMA.md` anpassen

Erwartete Befunde (Stand 2026-10-05):

| Seite | Code | Befund | Vorschlag |
|---|---|---|---|
| `garden/README.md` | `LINK` | `[…](SCHEMA.md)` zeigt auf `garden/SCHEMA.md` | `../SCHEMA.md` |
| `kitchen/desserts/veganer-kuchen.md` | `SECTION` | `## Zubereitung` fehlt | Zubereitung ergänzen |
| `kitchen/mains/eierpfannkuchen.md` | `SECTION` | `## Zutaten` fehlt (`## Zutaten für 2 Personen:`) | `## Zutaten (2 Personen):` |
| `kitchen/weizensauerteig.md` | `SECTION` | `## Zubereitung` fehlt | `## Auffrischung:` → `## Zubereitung:`, oder als Faktenseite: Pfad in `[types.fact].paths` der `wiki-schema.toml` und `type: fact` |

Warnungen (müssen nicht weg): 16× `KEYS` (Pflanzen ohne `Lateinisch` bzw. `Lage`), 3× `INDEX` (die drei
Homelab-Drafts), 10× `PLACEHOLDER` `TODO` (dieselben Drafts), 1× `PLACEHOLDER` `<query>` in
`homelab/ports.md` (in Backticks gesetzt verschwindet sie).

In `SCHEMA.md` die Abschnitte `## Conventions` (Punkte *Filenames* und *Last updated*), `## Page schema`
und `## Contribution rule` durch diesen Vorschlag ersetzen, den Rest unverändert lassen:

```markdown
## Conventions
- **Filenames:** kebab-case ASCII (`ports.md`, `apfelbaum-goldparmaene.md`): lowercase a–z, digits
  and `-`; umlauts transliterated (ä → ae, ö → oe, ü → ue, ß → ss).
- **Front matter:** every page except the READMEs starts with a YAML block:
  `type` (fact | recipe | plant, must match the folder, see `wiki-schema.toml`), `updated` (date of
  the last real review, `YYYY-MM-DD`), optional `status: draft` for unfinished pages and `tags`.

## Page schema
- `wiki-schema.toml` is the machine-readable schema: page types per folder, required sections and
  fact keys, front matter rules, review age. `kp validate <clone>` (knowledge-proxy) checks the wiki
  against it; exit 1 means errors.
- `_template.md` and `kitchen/_recipe_template.md` are the canonical page shapes: copy one to start
  a new page, then set `updated`.

## Contribution rule
- **Human:** commits directly to `main`.
- **Agents:** no push to `main`, only propose via Forgejo PR → human merges.
```

Dann committen und prüfen:

```bash
git -C /tmp/facts-v2 commit -am "Fix validator findings, document format v2"
```

```bash
uv run kp validate /tmp/facts-v2
```

Erwartet: `0 errors, … warnings`, Exit 0.

## 7. Push, PR, Merge

```bash
git -C /tmp/facts-v2 push -u origin migrate-wiki-v2
```

In Forgejo den PR `migrate-wiki-v2` → `main` öffnen, den Diff dort noch einmal ansehen (Umbenennungen,
Drafts) und **per Merge-Commit** mergen (nicht Squash/Rebase): Dann steht der Migrations-Commit mit
seinen erkannten Umbenennungen unverändert in der Historie, und `facts_wiki_read` folgt alten Pfaden.

## 8. `purpose` in deiner Config

Der Proxy berechnet kein `review_overdue` (Kürzung aus dem Review). In deiner lokalen bzw. deployten
Config im `purpose` von `[sources.facts_wiki]` den letzten Satz ersetzen, wie in `config.example.toml`:

```toml
Hindsight the wiki wins for current facts. Pages marked draft are incomplete: say so and never fill \
gaps by inventing. `updated` is the date of a page's last review: facts older than a year (plants: \
two years; recipes do not age) may be outdated, say so."""
```

Danach `kp serve` neu starten (in Terminal.app).

## 9. Nachkontrolle

```bash
git -C /tmp/facts-v2 switch main
```

```bash
git -C /tmp/facts-v2 pull
```

```bash
uv run kp validate /tmp/facts-v2
```

Erwartet: Exit 0. Nach dem nächsten Pull des Proxys (spätestens nach `pull_ttl`), z. B. in Claude Code:

- `facts_wiki_search` mit „ports“ liefert Items mit `meta.type` (`fact`) und `meta.updated`;
- eine Suche, die eine der drei Homelab-Seiten trifft (z. B. „CrowdSec“), liefert sie mit `trust`
  `unverified` und `trust_reason` `draft`;
- `facts_wiki_read("kitchen/bread/franzoesisches_baguette.md")` liefert die neue Seite mit der Warnung
  `moved` (`… → kitchen/bread/franzoesisches-baguette.md`).

Sag mir in der nächsten Session Bescheid: Dann fliegen `scripts/migrate_wiki_v2.py`,
`scripts/facts-wiki-schema.toml` und der Migrationsabsatz in der README raus.
