# Plan 1b, Task 6: Abholschein mit Claude Desktop, langer Timeout mit Claude Code (manuell)

Braucht die echten Clients, Hindsight und deine Tokens, läuft also bei dir. Dauer: etwa 15 Minuten.
Gib keine Tokens in einen Chat ein; die Befehle unten lesen sie verdeckt ein.

**Wann:** nach dem Merge von `feat/plan-1b-slow-tool-tickets` nach `main`, im Haupt-Checkout. Dort
liegen schon `knowledge-proxy.local.toml` und `data/`. Den Server in **Terminal.app** starten,
nicht aus einem Worktree in der IDE (das blockierte die Worktree-Verwaltung der App).

## 1. Client für Claude Desktop anlegen

```bash
cd /Users/me/PycharmProjects/knowledge-proxy
```

```bash
uv sync
```

```bash
uv run kp token new desktop
```

Das Token einmal notieren (Schritt 3). In `knowledge-proxy.local.toml` den ausgegebenen
Abschnitt eintragen und ergänzen:

```toml
[clients.desktop]
token_sha256 = "<gedruckter Hash>"
scopes = ["hindsight:read"]
wait = "40s"
```

`[clients.laptop]` (Claude Code) bleibt ohne `wait`.

## 2. Server starten (Terminal.app)

Wie bei Task 15. Falls deine lokale Config den Hindsight-Token anders bezieht, mach es wie gewohnt.

```bash
read -rs "KP_HINDSIGHT_TOKEN?Hindsight-Token: "
```

```bash
export KP_HINDSIGHT_TOKEN KP_CONFIG=knowledge-proxy.local.toml
```

```bash
uv run kp serve
```

## 3. Claude Desktop: Abholschein

1. In `claude_desktop_config.json` im bestehenden `mcp-remote`-Eintrag für den Proxy das bisherige
   Token durch das neue `desktop`-Token ersetzen. Danach Claude Desktop neu starten.
2. Stell eine Frage, die länger als 40 s braucht, z. B. „Was habe ich zum Thema X entschieden und
   warum? Nutze hindsight_reflect.“ (`explore` geht auch).
3. Erwartet:
   - Nach etwa 40 s kommt der Abholschein statt `cancelled`:
     `Job …: hindsight_reflect is still running (40 s so far) …`.
   - Das Modell ruft `fetch_result(job="…")`, oder du schreibst „result …“. Das Ergebnis sieht aus
     wie bei einem direkten Aufruf (`<source name="hindsight" …>`).
   - `fetch_result()` ohne Code listet den Job als `done`.

Im zweiten Terminal (im Haupt-Checkout):

```bash
tail -n 5 data/logs/calls.jsonl
```

Erwartet:
- eine Zeile mit `"client": "desktop"`, `"outcome": "pending"` und `"job"`;
- eine Abschlusszeile mit demselben `"job"`, `"outcome": "ok"` und `"ms"` (keine `args`);
- die `fetch_result`-Zeilen.

## 4. Claude Code: nativ per HTTP mit 10 Minuten Timeout

Den bisherigen Eintrag ersetzen. `claude mcp get knowledge-proxy` zeigt, in welchem Scope er liegt
(`local`, `project` oder `user`); `<scope>` unten durch diesen Wert ersetzen.

```bash
claude mcp remove --scope <scope> knowledge-proxy
```

```bash
read -rs "KP_LAPTOP_TOKEN?Laptop-Token: "
```

```bash
claude mcp add-json --scope <scope> knowledge-proxy "{\"type\": \"http\", \"url\": \"http://127.0.0.1:8000/mcp\", \"headers\": {\"Authorization\": \"Bearer $KP_LAPTOP_TOKEN\"}, \"timeout\": 600000}"
```

```bash
unset KP_LAPTOP_TOKEN
```

Hast du das Laptop-Token nicht mehr: `uv run kp token new laptop`, den neuen Hash in
`[clients.laptop]` eintragen und `kp serve` neu starten.

In einer neuen Claude-Code-Session `hindsight_explore` aufrufen lassen, z. B. „Woran habe ich in den
letzten Wochen gearbeitet? Nutze hindsight_explore.“

Erwartet:
- Das Ergebnis kommt ohne Abholschein und ohne Abbruch bei 60 s. Dauert der Aufruf über 2 min,
  legt Claude Code ihn selbst in den Hintergrund und liefert das Ergebnis als Task-Benachrichtigung
  (kein Abholschein des Proxys).
- `fetch_result` ist sichtbar, wird aber nicht gebraucht.
- Im Call-Log steht `"client": "laptop"`, `"outcome": "ok"`, ohne `"job"`.

## Was ich von dir brauche

- Ob Claude Desktop den Abholschein bekam und das Modell selbst `fetch_result` aufrief (oder erst
  auf „result …“ hin).
- Die drei Log-Zeilen aus Schritt 3 (`outcome`, `ms`, `job`; die `args` brauche ich nicht).
- Ob Claude Code `explore` über 60 s hinaus abwartete (`ms` aus dem Log).
- Alles, was anders aussah als hier beschrieben.
