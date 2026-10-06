# Task 15: Verifikation gegen das echte Hindsight (manuell)

Dieser Schritt braucht den echten Hindsight-Token und läuft deshalb bei dir, nicht bei einem Agenten.
Er erzeugt den ersten Contract-Lock. Dauer: etwa 20 Minuten.

Alle Befehle laufen im Worktree:

```bash
cd /Users/me/PycharmProjects/knowledge-proxy/.claude/worktrees/plan-1-core-hindsight
uv sync
```

## 1. Lokale Config anlegen

```bash
cp config.example.toml knowledge-proxy.local.toml
uv run kp token new laptop
```

`kp token new` zeigt den Laptop-Token einmalig an (notieren, du brauchst ihn in Schritt 7 und 8)
und einen `token_sha256`-Hash. In `knowledge-proxy.local.toml` (git-ignoriert) ändern:

- `[server]`: `host = "127.0.0.1"`.
- `[clients.hermes]` ganz löschen (der Platzhalter-Hash würde den Start verhindern).
- `[clients.laptop]`: den gedruckten Hash eintragen, `scopes = ["hindsight:read"]`
  (`kp token new` druckt `scopes = []`).
- `[sources.hindsight]`:
  - `url` je nach Härtungsstand:
    - vor der Härtung, vom Laptop: `http://192.0.2.10:30007/mcp/knowledge/`
    - nach der Härtung, auf dem Mini: `http://127.0.0.1:30007/mcp/knowledge/` (vom Laptop
      ggf. per SSH-Tunnel `ssh -L 30007:127.0.0.1:30007 <mini>`, ungetestet)
  - `token_file = …` ersetzen durch `token_env = "KP_HINDSIGHT_TOKEN"`.

## 2. Umgebung setzen (Token nicht in die Shell-History)

```bash
read -rs "KP_HINDSIGHT_TOKEN?Hindsight-Token: "
```

```bash
export KP_HINDSIGHT_TOKEN KP_CONFIG=knowledge-proxy.local.toml
```

## 3. Drift-Report ansehen

```bash
uv run kp upstream diff hindsight; echo "exit $?"
```

Erwartet:
- `No lock file yet …`, `exit 2`.
- `missing (facade tools disabled): -`, also `recall` und `reflect` sind vorhanden.
- Abschnitte `## recall` und `## reflect` mit der vollen Tool-Definition.

Bitte notieren: was bei `"output_schema"` steht (`null` oder ein Schema). Der Vertrag pinnt das
Feld jetzt mit; bei `null` deklariert Hindsight keins, bei einem Schema ist es ein zusätzlicher
Stolperdraht für Änderungen am Ergebnisformat.

## 4. Lock schreiben

```bash
uv run kp upstream accept hindsight
```

Erwartet: `wrote …/src/knowledge_proxy/sources/hindsight/contract.lock.json`

## 5. Stabilität des Vertrags prüfen

```bash
uv run kp upstream diff hindsight; echo "exit $?"
```

Erwartet: `No facade update needed …`, `exit 0`.

Beim nächsten ohnehin fälligen Hindsight-Neustart denselben Befehl noch einmal: wieder `exit 0`.
Steht dort `exit 2` mit `changed`, obwohl Hindsight nicht aktualisiert wurde, enthält der Vertrag
ein flüchtiges Feld. Dann nicht erneut `accept` ausführen, sondern mir den Report geben.

## 6. Smoke-Test

```bash
uv run kp smoke; echo "exit $?"
```

Erwartet: `OK   hindsight …  recall ok (N results)` und `exit 0`.

## 7. Server mit Claude Code ausprobieren

Terminal 1 muss die Shell aus Schritt 2 sein (nur sie hat `KP_CONFIG` und den Token; ein frisches
Terminal scheitert mit „config file not found“):

```bash
uv run kp serve
```

Terminal 2 (braucht keine Umgebung; ohne Token muss der Server ablehnen):

```bash
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8000/mcp
```

Erwartet: `401`.

```bash
claude mcp add --transport http knowledge-proxy http://127.0.0.1:8000/mcp --header "Authorization: Bearer <laptop-token>"
```

Erwartet in Claude Code:
- genau die Tools `hindsight_explore`, `hindsight_recall`, `hindsight_reflect`;
- ein `hindsight_recall` liefert Treffer in `<source name="hindsight" trust="conversational" …>`;
- `data/logs/calls.jsonl` enthält den Aufruf (Rechte `-rw-------`):

```bash
ls -l data/logs/calls.jsonl
```

## 8. `hindsight_explore` mit Claude Desktop gegen 60-s-Timeouts

Clients auf Basis des TypeScript-SDK (z. B. eine Bridge per `npx`) brechen Anfragen oft nach 60 s
ab. Der schlimmste Fall von `hindsight_explore` ist `explore.timeout + timeout`, mit den
Defaults 90 s + 60 s = 150 s (`recall` allein braucht mit dem heutigen CPU-Reranker ~30 s).

1. In `claude_desktop_config.json` neben dem bisherigen Hindsight-Eintrag einen Eintrag für
   den Proxy anlegen: gleiche Art der Anbindung, URL `http://127.0.0.1:8000/mcp`, Header
   `Authorization: Bearer <laptop-token>`. Claude Desktop neu starten.
2. Eine breite Frage stellen, die `hindsight_explore` auslöst, z. B. „Woran habe ich in den
   letzten Wochen gearbeitet? Nutze hindsight_explore.“
3. Die letzten Log-Zeilen ansehen:

```bash
tail -n 3 data/logs/calls.jsonl
```

Auswertung der `hindsight_explore`-Zeile:
- `"outcome": "ok"`, `ms` deutlich unter 60000, Claude Desktop zeigt das Ergebnis: passt.
- Claude Desktop meldet einen Timeout, oder im Log stehen `"outcome": "cancelled"` bzw. `ms`
  über 60000: in der lokalen Config `explore.timeout = "20s"` und `timeout = "35s"` setzen (55 s),
  `kp serve` neu starten und erneut testen. Den Befund brauche ich, um den Default in
  `config.example.toml` festzulegen.

## 9. Lock committen

Entweder selbst:

```bash
git add src/knowledge_proxy/sources/hindsight/contract.lock.json
```

```bash
git commit -m "chore(hindsight): initial upstream contract lock (Hindsight 0.10.x)"
```

oder mir Bescheid geben, dann committe ich ihn.

## Was ich von dir zurück brauche

- Exit-Codes aus Schritt 3, 5 und 6 (und ggf. nach dem Hindsight-Neustart).
- Den Wert von `output_schema` für `recall` und `reflect`.
- Die `hindsight_explore`-Zeile aus `calls.jsonl` (`ms`, `outcome`) und ob Claude Desktop das
  Ergebnis angezeigt hat.
- Alles, was anders aussah als hier erwartet.

Danach: Abschluss-Review des Branches, Merge oder PR.
