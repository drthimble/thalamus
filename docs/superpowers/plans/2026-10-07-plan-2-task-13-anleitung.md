# Plan 2, Task 13: Wiki-Quelle gegen Forgejo, TEI und den llama.cpp-Reranker (manuell)

Braucht das echte Wiki, Forgejo, TEI, den llama-server und deine Tokens, läuft also bei dir. Dauer:
etwa 30 Minuten (der erste Lauf bettet alle Abschnitte ein). Gib keine Tokens in einen Chat ein; die
Befehle unten lesen sie verdeckt ein und schreiben sie in keine History.

**Wann:** nach dem Merge von `feat/plan-2-wiki-source` nach `main`, im Haupt-Checkout. Dort liegen
schon `knowledge-proxy.local.toml` und `data/`. `kp serve` in **Terminal.app** starten, nicht aus
einem Worktree in der IDE.

## 1. Forgejo-Token (read-only)

In Forgejo unter Einstellungen → Anwendungen einen Token anlegen, Name z. B.
`knowledge-proxy-facts`, Berechtigung nur `repository: read`. Er wird einmal angezeigt.

## 2. llama-server als Reranker

Der Reranker läuft jetzt über llama-server (Cohere/Jina-API), die Embeddings bleiben bei TEI. Wie du
ihn startest, regelst du selbst; wichtig für den Proxy sind nur diese Flags:

- `--rerank --embedding --pooling rank` (Endpunkt `POST /v1/rerank`);
- `-ub 1024 -b 1024`: ein Paar aus Frage und Text (beide auf 1000 Zeichen gekürzt, ~600–700 Tokens)
  muss in einen Batch passen; llama.cpp kürzt nicht selbst, der Default `-ub 512` ist zu knapp;
- `--api-key` (oder `--api-key-file`).

Kurzer Test von hier aus (Adresse anpassen; der Key wird verdeckt gelesen):

```bash
read -rs "KP_RERANK_TOKEN?Reranker-API-Key: "
```

```bash
curl -s http://192.0.2.10:30009/v1/rerank -H @<(printf 'Authorization: Bearer %s' "$KP_RERANK_TOKEN") -H "Content-Type: application/json" -d '{"query": "Apfelbaum schneiden", "documents": ["apple tree pruning in late winter", "nginx reverse proxy"]}'
```

(`-H @<(…)` liest den Header aus einer Pipe; so steht der Key auch nicht in der Prozessliste.)

Erwartet: JSON mit `"results"` und je `"index"` und `"relevance_score"`, Index 0 vorne. Falls eine
Fehlermeldung ein fehlendes `model` bemängelt: sag es mir (eine Zeile im Client).

## 3. Lokale Config erweitern

In `knowledge-proxy.local.toml` `[semantic]` und `[sources.facts_wiki]` aus `config.example.toml`
übernehmen und anpassen:

- in `[semantic]`: `rerank_url` auf deinen llama-server, statt `rerank_token_file`:
  ```toml
  rerank_token_env = "KP_RERANK_TOKEN"
  ```
- in `[sources.facts_wiki]` statt `token_file`:
  ```toml
  token_env = "KP_FACTS_WIKI_TOKEN"
  ```
- beim Client `laptop` den Scope `"facts_wiki:read"` ergänzen (bei `desktop` nach Wunsch auch).

Tokens müssen druckbares ASCII sein; ein BOM oder Zeilenumbruch darin stoppt den Start mit
„… must be printable ASCII“.

## 4. Smoke-Test (bestätigt die Header-Form gegen Forgejo)

```bash
read -rs "KP_FACTS_WIKI_TOKEN?Forgejo-Token: "
```

```bash
read -rs "KP_HINDSIGHT_TOKEN?Hindsight-Token: "
```

(Falls deine lokale Config den Hindsight-Token anders bezieht, mach es wie gewohnt.)

```bash
export KP_FACTS_WIKI_TOKEN KP_RERANK_TOKEN KP_HINDSIGHT_TOKEN KP_CONFIG=knowledge-proxy.local.toml
```

```bash
uv run kp smoke
```

Erwartet: `OK   facts_wiki … search ok (N hits) at <commit>` ohne Warnung, die Hindsight-Zeile wie
bisher. Der erste Lauf klont nach `data/wikis/facts_wiki`. `kp smoke` nicht laufen lassen, während
ein `kp serve` auf demselben `data/` noch zum ersten Mal klont (zwei Prozesse auf einem Spiegel
stören sich); hier läuft der Server noch nicht.

- **Warnung `semantic_unavailable`:** TEI oder der Reranker ist nicht erreichbar oder lehnt ab
  (z. B. falscher Key → 401). Details stehen im Log, nicht in der Smoke-Zeile.
- **`FAIL … git clone failed (exit 128)`** und im Log `could not read Username … terminal prompts
  disabled`: Forgejo nimmt die Header-Form nicht an, oder der Token fehlt bzw. ist falsch. Erst den
  Token prüfen. Ist er richtig, auf die Fallback-Form umstellen: in
  `src/knowledge_proxy/sources/wiki/repo.py` die Rückgabe von `auth_header` durch
  `return f"Authorization: token {token}"` ersetzen (Docstring anpassen), in
  `tests/sources/wiki/test_repo.py` `BASIC = f"token {TOKEN}"` setzen, dann
  `uv run pytest tests/sources/wiki -q` (grün) und `kp smoke` wiederholen. Oder sag mir Bescheid,
  dann mache ich das.

## 5. Suche, Rename und Embeddings

Ein altes Pfadpaar aus der Rename-Historie suchen:

```bash
git -C data/wikis/facts_wiki log -M --diff-filter=R --name-status --format= HEAD
```

Einen alten Pfad wählen, dessen Ziel noch existiert (z. B. ein altes Rezept direkt unter `kitchen/`,
heute unter `kitchen/mains/`). Dann dieses Prüfskript als `/tmp/wiki_check.py` speichern (nicht
committen):

```python
"""Manual check of the wiki source against the real Forgejo, TEI and reranker (not committed)."""

import asyncio
import sys

from knowledge_proxy.core.config import load_config
from knowledge_proxy.core.registry import build_sources


async def main(old_path: str) -> None:
    source = next(s for s in build_sources(load_config()) if s.name == "facts_wiki")
    await source.start()
    await source._task  # warm-up: fetch or clone, index, start the embedding fill
    if source.semantic is not None and source.semantic._task is not None:
        await source.semantic._task  # the first fill embeds every section once; later runs use the cache
    tools = {c.name: c.handler for c in source.capabilities()}
    for query in ("apple tree pruning", "reverse proxy", "teig", "Wie schneide ich den Apfelbaum?"):
        env = await tools["facts_wiki_search"](query=query, limit=5)
        print(f"{query!r}: {[i.ref for i in env.items]} warnings={[w.code for w in env.warnings]}")
    env = await tools["facts_wiki_read"](path=old_path)
    print(f"read {old_path!r}: {env.items[0].ref} warnings={[(w.code, w.message) for w in env.warnings]}")
    await source.stop()


asyncio.run(main(sys.argv[1]))
```

```bash
uv run python /tmp/wiki_check.py "<alter Pfad>"
```

Erwartet (ohne `semantic_unavailable`):
- `'apple tree pruning'` und `'Wie schneide ich den Apfelbaum?'` → Apfelbaum-Seiten unter `garden/`
  vorne (sprachübergreifend bzw. trotz Fragezeichen);
- `'reverse proxy'` → die Netzwerk-/nginx-Seite unter `homelab/`;
- `'teig'` → die Sauerteig-Seiten unter `kitchen/`;
- `read` → die neue Seite und die Warnung `('moved', '<alt> → <neu>')`.

Danach existiert `data/wikis/facts_wiki.embeddings.sqlite`; ein zweiter Lauf ist deutlich schneller
(Vektoren aus dem Cache). Wie lange eine Suche mit Rerank braucht, siehst du am Unterschied zu einem
Lauf ohne `[semantic]` — grob genügt.

## 6. Server mit Claude Code

```bash
uv run kp serve
```

Im Log auf `facts_wiki: indexed N pages (M sections) at <commit>` warten. Dann in Claude Code (Token
`laptop`): `facts_wiki_search`, `facts_wiki_read` und `facts_wiki_list` sind sichtbar; eine Suche
liefert `<source name="facts_wiki" trust="curated" …>`; `tail -n 3 data/logs/calls.jsonl` zeigt den
Aufruf.

## 7. Container

Image neu bauen (enthält jetzt `git`) und wie in der README starten, jetzt mit `--init` und den
Secrets `facts_wiki_token` und `reranker_token` (lesbar für uid 10001, ohne BOM/Zeilenumbruch im
Inhalt). Nach dem Start im Log auf `facts_wiki: indexed …` warten, dann:

```bash
container exec knowledge-proxy kp smoke
```

```bash
container exec knowledge-proxy python -c "import sqlite3; print(sqlite3.sqlite_version)"
```

Erwartet: `OK   facts_wiki …` (beweist git und FTS5-Trigram im Alpine-Image); die SQLite-Version
notieren. Steht dort `FAIL` mit „no such module“ oder „no such tokenizer“, fehlt FTS5-Trigram im
Image: sag es mir.

## Falls `sync_failed` bleibt

Wird der Server mitten in einem Sync gestoppt oder läuft ein git-Timeout genau im falschen Moment
ab, kann selten ein Lock liegen bleiben. Dann meldet jede Suche `sync_failed`, und im Log steht
`cannot lock ref` oder `index.lock`. Server stoppen, die Datei löschen (z. B.
`data/wikis/facts_wiki/.git/index.lock` bzw. die genannte `*.lock`), Server starten.

## Was ich von dir brauche

- Die Smoke-Zeile von `facts_wiki` (lokal und im Container) und ob die Header-Form gleich passte.
- Die vier Suchzeilen und die `read`-Zeile aus Schritt 5.
- Ob der llama-server ohne `model`-Feld antwortete.
- Die SQLite-Version im Image.
- Alles, was anders aussah als hier beschrieben.
