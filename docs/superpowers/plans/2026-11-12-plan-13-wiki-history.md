# Plan 13: Wiki-Historie — Implementierungsplan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `<wiki>_read(path, at)` liefert eine Seite in einem früheren Stand, das neue Tool `<wiki>_history(path, text, since, until, limit)` liefert die Änderungen einer Seite und findet gelöschten Text.

**Architecture:** Ein neues Modul `sources/wiki/history.py` (`WikiHistory`) kapselt alle git-Abfragen gegen den Lese-Spiegel. Sie laufen auf der ersten Elternlinie und gegen einen festen Commit (`mirror.head`). `capabilities.py` validiert die Eingaben, verdrahtet `at` in `read` und das neue Tool und baut die Items. `repo.py` bekommt nur einen geordneten Parser für Umbenennungen; Sync, Index, Suche, Check und Write-Tools bleiben unverändert.

**Tech Stack:** Python 3.13, asyncio-Subprozess (git über den isolierten `Git`-Runner), FastMCP, pytest mit echten Test-Repos (`file://`).

**Spec:** `docs/superpowers/specs/2026-11-12-wiki-history-design.md` (Zeitachse §3, `_read` §4, `_history` §5, Beschreibungen §6, Entscheidungen §9).

## Global Constraints

- Git in der Shell immer als `/usr/bin/git`; Tests mit `rtk proxy uv run pytest -q`.
- Code, Kommentare, Tool-Texte, Commit-Messages und README auf Englisch; Spec und Plan auf Deutsch.
- Zeitachse: erste Elternlinie (`--first-parent`, Merges per `--diff-merges=first-parent` gegen den ersten Elternteil), Datum = Committer-Datum. Ein Datum `YYYY-MM-DD` meint das Tagesende in der Zeitzone des Prozesses.
- Jede Abfrage läuft gegen den beim Aufruf ausgelieferten Commit (`mirror.head`, einmal gelesen), nie gegen `HEAD`.
- `at`/`until`: Datum `YYYY-MM-DD` oder Commit-ID mit 7–40 Hex-Zeichen (Großbuchstaben werden klein); `since`: nur Datum. `text`: eine Zeile, 3–200 Zeichen, ohne Steuer- und Formatzeichen (`has_hidden_characters`), fester Text, Groß-/Kleinschreibung egal.
- Grenzen: `limit` 1–50 (Default 10); 60 Diff-Zeilen pro Eintrag über alle seine Seiten; 600 Diff-Zeilen pro Antwort; höchstens 20 Seiten pro Eintrag; höchstens 5 gemergte Commits pro Merge; Rumpf der Nachricht höchstens 20 Zeilen.
- Alte Stände: Trust der Quelle (mit Draft-Herabstufung nach damaligem Front Matter), kein `url`, keine `wiki_issues`-Notiz. `_history` trägt ebenfalls keine `wiki_issues`-Notiz.
- Scope beider Tools: `<wiki>:read`. Keine neue Config-Option.
- Jeder `meta`-Wert ist ein String (der Textblock zeigt nur Skalare); Listen werden mit `"; "` verbunden.
- Git-Argumente immer als eigene argv-Elemente, Pfade nach `--`, `text` als `-S<text>` (ein Element); kein `--pickaxe-regex`.
- Basis: 788 Tests grün. Merge und Push nur auf Wort des Users. Nach dem Deploy die Claude-Apps neu starten (Tool-Schemas werden gecacht).

## Review Focus

1. Seitenpfade mit Umlauten (und Leerzeichen) in Historie und alten Ständen: unverändert, nicht git-gequotet (`core.quotePath=false` steht schon in `GIT_BASE_ARGS`, Parser mit `-z`). → Task 3, `test_page_log_keeps_umlaut_paths`.
2. `text`, das wie eine git-Option oder ein Regex aussieht (`--all`, `a.*b`): wird als fester Text gesucht, nie als Option gelesen. → Task 4, `test_text_log_treats_text_literally`.
3. Commit-ID in Großbuchstaben, mit 7 Zeichen, unbekannt oder außerhalb des ausgelieferten Verlaufs: Großbuchstaben gehen, Unbekanntes ergibt „commit not found …“, kein Absturz. → Task 1, `test_resolve_commit_ids`.
4. Ein Commit, der nach dem festen `head` landet (Sync während des Aufrufs), erscheint in keiner Antwort. → Task 3, `test_page_log_stops_at_the_given_head`.
5. Ein Merge, der 25 Seiten auf einmal anlegt (wie `garden-migration`): höchstens 20 Seiten im Eintrag plus „… and 5 more pages“, Diff gekürzt. → Task 4, `test_text_log_caps_pages_and_lines`.

---

### Task 1: Zeitachse und alte Fassungen (`history.py`)

**Files:**
- Create: `src/knowledge_proxy/sources/wiki/history.py`
- Modify: `src/knowledge_proxy/sources/wiki/repo.py` (`rename_steps`; `parse_renames` nutzt es)
- Modify: `tests/sources/wiki/conftest.py` (Datum je Commit, Merge, Historie-Fixture, `utc_tz`)
- Test: Create `tests/sources/wiki/test_history.py`; Modify `tests/sources/wiki/test_repo.py`

**Interfaces:**
- Produces (in `knowledge_proxy.sources.wiki.history`):
  - Konstanten `ENTRY_LINES = 60`, `ANSWER_LINES = 600`, `MAX_PAGES = 20`, `MAX_MERGED = 5`, `BODY_LINES = 20`.
  - `parse_when(value: str, name: str, commits: bool = True) -> date | str`. Ein Datum ergibt `date`, eine Commit-ID den kleingeschriebenen Hex-String. Sonst `SourceError(f"{name} must be a date (YYYY-MM-DD) or a commit id (7 to 40 hex characters)")`; mit `commits=False` lautet der Text `f"{name} must be a date (YYYY-MM-DD)"`.
  - `day_start(day: date) -> datetime`, `day_end(day: date) -> datetime`: zeitzonenbewusst in der lokalen Zeitzone des Prozesses (`datetime.combine(...).astimezone()`), `day_end` = 23:59:59.
  - `local_time(when: datetime) -> str`: `"YYYY-MM-DD HH:MM"` in der lokalen Zeitzone.
  - `@dataclass(frozen=True) class Version: commit: str` (volle ID) `; date: datetime` (Committer-Datum).
  - `class WikiHistory(mirror: WikiMirror, ignore: list[str])` mit
    - `async resolve(head: str, when: date | str) -> Version`
    - `async page_at(commit: str, path: str) -> str | None`: Text der Seite, `None` wenn der Pfad dort fehlt oder kein normaler Blob ist (Symlink, Modus `120000`); nicht als UTF-8 lesbar → `SourceError(f"page not readable: {path}")`
    - `async name_at(head: str, commit: str, path: str) -> str | None`: der Name, den die heutige Datei `path` im Stand `commit` trug, oder `None`
    - `async blob_id(commit: str, path: str) -> str | None`
    - `async first_version(head: str, path: str) -> Version | None`: der erste Stand der ersten Elternlinie, in dem `path` (unter diesem Namen) entstand
  - Jeder `GitError` innerhalb von `WikiHistory` wird zu `SourceError("the wiki history is unavailable (git failed); try again")`, außer wo eine Methode ein Ergebnis wie „nicht gefunden“ daraus macht (siehe Steps).
- Produces (in `repo.py`): `rename_steps(raw: bytes) -> list[tuple[str, str]]`: `(alt, neu)` in der Reihenfolge der Ausgabe (neueste zuerst). `parse_renames` wird zu `setdefault` über `rename_steps`, mit unverändertem Verhalten.
- Produces (Tests, `conftest.py`): Fixture `history_remote` → `Remote` mit Attribut `ids: dict[str, str]` (Schlüssel `H1`…`H8`, volle IDs); Fixture `utc_tz` (setzt `TZ=UTC`, `time.tzset()`, stellt danach zurück).

- [ ] **Step 1: Test-Helfer erweitern** (`conftest.py`)

`Remote.git(*args, cwd=None, when: str | None = None)`: Mit `when` setzt der Aufruf `GIT_AUTHOR_DATE` und `GIT_COMMITTER_DATE` auf diesen ISO-Zeitpunkt (zusätzlich zu `self._env`). `Remote.commit(message, files=None, when=None, delete=())`: `delete` entfernt Pfade per `git rm`. `Remote.rename(old, new, when=None, message=None)`. Neu `Remote.merge(branch: str, message: str, when: str) -> str`: `checkout main`, `merge --no-ff <branch> -m <message>`, push, gibt die ID zurück. Bestehende Aufrufe bleiben gültig.

Historie-Template (Modul-Scope wie `_v2_template`), Seiten aus

```python
def guide(line: str, status: str = "stable", extra: str = "") -> str:
    steps = "".join(f"- step {i}: keep the config in git\n" for i in range(1, 11))
    return f"---\ntype: fact\nupdated: 2026-11-01\nstatus: {status}\n---\n# Guide\n\n## Setup\n{line}\n{steps}{extra}"
```

| ID | Zeit (UTC) | Branch | Nachricht | Änderung |
|---|---|---|---|---|
| H1 | 2026-11-01T12:00 | main | `add guide and notes` | `guide.md` = `guide("Use nginx for TLS.", status="draft")`; `notes/x.md` = `"# Notes\n\n## Body\nnginx notes\n"`; `notes/größe.md` = `"# Größe\n\n## Body\nSize matters.\n"`; `_template.md` = `"# T\n\nnginx\n"`; Symlink `link.md` → `notes/x.md` |
| H2 | 2026-11-02T08:00 | main | `tweak guide` | `guide.md` = `guide("Use nginx for TLS termination.")` |
| H3 | 2026-11-02T16:00 | main | `"drop the nginx line\n\nSummarised from chat 42.\n\nClient: pipeline"` | `guide.md` = `guide("Use caddy for TLS.")` |
| H4 | 2026-11-03T12:00 | `pr` (von H3) | `"move guide\n\nClient: desktop"` | `guide.md` → `howto/guide.md` |
| H5 | 2026-11-03T13:00 | `pr` | `edit guide` | `howto/guide.md` = `guide("Use caddy for TLS.", extra="- step 11: reload caddy\n")` |
| H6 | 2026-11-04T12:00 | main | `notes update` | `notes/x.md` = `"# Notes\n\n## Body\nnginx notes, updated\n"`; neu `howto/later.md` = `"# Later\n\n## Body\nAdded later.\n"` |
| H7 | 2026-11-05T12:00 | main | `Merge pull request 'move guide' (#1) from kp/desktop/move-guide into main` | Merge `pr` (`--no-ff`) |
| H8 | 2026-11-06T12:00 | main | `remove notes` | `notes/x.md` gelöscht |

Die IDs schreibt das Template nach `ids.json` in sein Wurzelverzeichnis; `history_remote` kopiert wie `_copy_remote` und lädt sie in `remote.ids`.

- [ ] **Step 2: Failing Tests schreiben** (`test_history.py`, alle mit `utc_tz`; `asyncio_mode = "auto"` erlaubt async Fixtures)

Modul-Helfer `async def fresh_history(remote, tmp_path) -> tuple[WikiHistory, str]`: neuer `WikiMirror` (wie `make_tools` in `test_capabilities.py`), `await mirror.ensure()`, gibt `(WikiHistory(mirror, ["_*.md", "**/_*.md"]), mirror.head)` zurück. Fixtures: `hist` und `head` aus einem gemeinsamen async Fixture über `fresh_history(history_remote, tmp_path)` (`head` = H8), `ids` = `history_remote.ids`.

```python
def test_parse_when():
    assert parse_when("2026-11-02", "at") == date(2026, 11, 2)
    assert parse_when("ABCDEF1", "at") == "abcdef1"
    for bad in ["2026-13-01", "howto", "abc", "2026-11-2", "g" * 7]:
        with pytest.raises(SourceError, match=r"^at must be a date \(YYYY-MM-DD\) or a commit id"):
            parse_when(bad, "at")
    with pytest.raises(SourceError, match=r"^since must be a date \(YYYY-MM-DD\)$"):
        parse_when("abcdef1", "since", commits=False)

async def test_resolve_dates(hist, head, ids):
    assert (await hist.resolve(head, date(2026, 11, 2))).commit == ids["H3"]      # two commits that day: the later
    assert (await hist.resolve(head, date(2026, 11, 3))).commit == ids["H3"]      # H4/H5 are not on the first-parent line
    assert (await hist.resolve(head, date(2026, 11, 5))).commit == ids["H7"]
    v = await hist.resolve(head, date(2030, 1, 1))
    assert v.commit == head and local_time(v.date) == "2026-11-06 12:00"
    with pytest.raises(SourceError, match=r"^no version on or before 2026-10-31: the wiki's first commit is of 2026-11-01$"):
        await hist.resolve(head, date(2026, 10, 31))

async def test_resolve_commit_ids(hist, head, ids):
    short = parse_when(ids["H5"][:7].upper(), "at")                      # upper case is fine
    assert (await hist.resolve(head, short)).commit == ids["H5"]           # a merged PR commit counts
    assert (await hist.resolve(head, ids["H3"])).commit == ids["H3"]
    with pytest.raises(SourceError, match="^commit not found in the history of this wiki: deadbeef$"):
        await hist.resolve(head, "deadbeef")
    with pytest.raises(SourceError, match="^commit not found in the history of this wiki: "):
        await hist.resolve(ids["H3"], ids["H8"])                          # not in the history of the given head

async def test_page_at_and_names(hist, head, ids):
    assert "Use caddy for TLS." in await hist.page_at(ids["H3"], "guide.md")
    assert await hist.page_at(ids["H3"], "howto/guide.md") is None
    assert await hist.page_at(ids["H1"], "link.md") is None             # a symlink is no page
    assert await hist.name_at(head, ids["H3"], "howto/guide.md") == "guide.md"
    assert await hist.name_at(head, ids["H1"], "howto/guide.md") == "guide.md"
    assert await hist.name_at(head, ids["H1"], "howto/never.md") is None
    assert await hist.blob_id(ids["H3"], "guide.md") != await hist.blob_id(head, "howto/guide.md")
    assert local_time((await hist.first_version(head, "howto/later.md")).date) == "2026-11-04 12:00"

def test_rename_steps_keep_the_order():
    raw = b"R100\0b.md\0c.md\0R090\0a.md\0b.md\0"
    assert rename_steps(raw) == [("b.md", "c.md"), ("a.md", "b.md")]
```

(Die bestehenden Tests `test_parse_renames_newest_wins` und `test_follow_rename_needs_an_existing_target` bleiben unverändert grün; `test_rename_steps_keep_the_order` kommt nach `test_repo.py`.)

- [ ] **Step 3: Run**

Run: `rtk proxy uv run pytest -q tests/sources/wiki/test_history.py tests/sources/wiki/test_repo.py`
Expected: FAIL (ImportError `history`, `rename_steps`).

- [ ] **Step 4: Implementieren**

Ansätze, wo Signatur und Test eine Wahl lassen:
- `resolve` mit Datum: `rev-list -1 --first-parent --before=<day_end ISO> <head>`; ist das Ergebnis leer, kommt das Datum des ersten Commits der ersten Elternlinie in die Fehlermeldung (Format `YYYY-MM-DD`).
- `resolve` mit ID: `rev-parse --verify --quiet --end-of-options <id>^{commit}`, dann `merge-base --is-ancestor <commit> <head>`. Scheitert eins davon, kommt `f"commit not found in the history of this wiki: {id}"`. Das Datum liefert `show -s --format=%cI`.
- `page_at`/`blob_id`: `ls-tree -z <commit> -- <path>` (Modus und Blob in einem Aufruf), dann `cat-file blob <sha>`.
- `name_at`: Liefert `page_at(commit, path)` einen Text, ist es `path`. Sonst `rename_steps` der Ausgabe von `log --first-parent --diff-merges=first-parent --follow -M --diff-filter=R --name-status -z --format= <commit>..<head> -- <path>`. Für jede Umbenennung, neueste zuerst: Ist `neu` der aktuelle Name, wird `alt` der aktuelle Name. Das Ergebnis zählt nur, wenn es im Stand `commit` eine Seite ist.
- `first_version`: `log --first-parent --diff-merges=first-parent --diff-filter=A --format=%H%x1f%cI -- <path>`, letzte Zeile.

- [ ] **Step 5: Run**

Run: `rtk proxy uv run pytest -q tests/sources/wiki`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
/usr/bin/git add src/knowledge_proxy/sources/wiki/history.py src/knowledge_proxy/sources/wiki/repo.py tests/sources/wiki/conftest.py tests/sources/wiki/test_history.py tests/sources/wiki/test_repo.py
/usr/bin/git commit -m "feat(wiki): history basics: resolve a date or commit on the first-parent line, pages at a commit"
```

---

### Task 2: `<wiki>_read(path, at="")`

**Files:**
- Modify: `src/knowledge_proxy/sources/wiki/capabilities.py` (`WikiTools.__init__`, `_item`, `read`, Capability `read`)
- Test: `tests/sources/wiki/test_capabilities.py`
- Docs: `src/knowledge_proxy/sources/wiki/README.md` (Tabellenzeile `<name>_read`), `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md` §9.4 (Tabellenzeile `<wiki>_read`)

**Interfaces:**
- Consumes: `WikiHistory`, `parse_when`, `local_time`, `Version` (Task 1).
- Produces: `WikiTools.history_reader: WikiHistory` (in `__init__` gebaut: `WikiHistory(mirror, config.ignore)`); `WikiTools.read(path: str, at: str = "") -> Envelope`; `_item(page, content, meta, head=None, url=True)`, wobei `url=False` das Item ohne URL baut.

- [ ] **Step 1: Failing Tests schreiben** (`test_capabilities.py`; Fixture `htools(history_remote, tmp_path)` = `make_tools(history_remote, tmp_path)`, alle mit `utc_tz`)

```python
async def test_read_at_a_date_follows_the_old_name(htools, history_remote):
    ids = history_remote.ids
    env = await htools.read("howto/guide.md", at="2026-11-02")
    item = env.items[0]
    assert item.ref == "guide.md" and "Use caddy for TLS." in item.content and item.url is None
    assert (item.meta["commit"], item.meta["version_date"]) == (ids["H3"][:10], "2026-11-02 16:00")
    assert [(w.code, w.message) for w in env.warnings] == [
        ("moved", f"howto/guide.md → guide.md (at {ids['H3'][:10]})"),
        ("historical", f"version of 2026-11-02 16:00 (commit {ids['H3'][:10]}), not the current page; "
                       "the current page differs"),
    ]

async def test_read_at_a_commit_and_a_deleted_page(htools, history_remote):
    ids = history_remote.ids
    env = await htools.read("notes/x.md", at=ids["H1"][:10])
    assert env.items[0].content.endswith("nginx notes\n")
    assert env.warnings[-1].message.endswith("the page no longer exists at this path")
    same = await htools.read("notes/größe.md", at="2026-11-01")
    assert same.warnings[-1].message.endswith("the current page is the same")

async def test_read_at_keeps_the_old_draft_status(htools):
    item = (await htools.read("guide.md", at="2026-11-01")).items[0]
    assert (item.trust, item.trust_reason) == (Trust.UNVERIFIED, "draft")

async def test_read_at_today_is_a_normal_read(htools):
    env = await htools.read("howto/guide.md", at="2030-01-01")
    assert env.items[0].url is not None and all(w.code != "historical" for w in env.warnings)

@pytest.mark.parametrize(("path", "at", "message"), [
    ("howto/guide.md", "2026-10-31", "no version on or before 2026-10-31: the wiki's first commit is of 2026-11-01"),
    ("howto/guide.md", "yesterday", "at must be a date (YYYY-MM-DD) or a commit id (7 to 40 hex characters)"),
    ("howto/never.md", "2026-11-01", "page did not exist at 2026-11-01 12:00 ({H1}): howto/never.md"),
    ("howto/later.md", "2026-11-01", "page did not exist at 2026-11-01 12:00 ({H1}): howto/later.md; "
                                     "its first version is of 2026-11-04 12:00"),
    ("link.md", "2026-11-01", "page did not exist at 2026-11-01 12:00 ({H1}): link.md"),
])
async def test_read_at_errors(htools, history_remote, path, at, message):
    with pytest.raises(SourceError) as exc:
        await htools.read(path, at=at)
    assert str(exc.value) == message.format(H1=history_remote.ids["H1"][:10])
```

- [ ] **Step 2: Run**

Run: `rtk proxy uv run pytest -q tests/sources/wiki/test_capabilities.py -k read_at`
Expected: FAIL (`read()` kennt `at` nicht).

- [ ] **Step 3: Implementieren** `WikiTools.read(path, at="")`

Ablauf mit `at`:
1. `page_path`, dann `refresh()`, dann `head = self.mirror.head`.
2. `resolve`. Ist der Commit `head`, gilt dasselbe wie ohne `at`.
3. Den Namen über `page_at`/`name_at` bestimmen (Warnung `moved` nur bei abweichendem Namen) und die Seite mit `parse_page` lesen.
4. `meta` wie heute plus `version_date` (`local_time`); `commit` ist die aufgelöste ID; `url=False`.
5. Für die Warnung `historical` die `blob_id` von `rel` bei `head` mit der des alten Stands vergleichen. Daraus folgt einer der drei Sätze: „differs“, „is the same“ oder „no longer exists at this path“.

Gibt es keinen Namen, kommt `f"page did not exist at {local_time} ({commit[:10]}): {rel}"`. Liegt `first_version(head, rel)` nach dem aufgelösten Stand, wird `f"; its first version is of {local_time}"` angehängt; ein früherer erster Stand bleibt ungenannt (Symlink `link.md`).

Keine `check.notices` für einen alten Stand. Capability `read(path: str, at: str = "")`. Beschreibung ergänzen um: `` `at` (a date YYYY-MM-DD or a commit id) returns the page as it was then, marked with the warning 'historical'; use it only when the user asks about an earlier state or when {n}_history shows a commit whose whole version you need. `` Das Tool-Timeout bleibt 35.

- [ ] **Step 4: Run**

Run: `rtk proxy uv run pytest -q tests/sources/wiki`
Expected: PASS (die bestehenden `read`-Tests unverändert).

- [ ] **Step 5: Docs.** Wiki-README: In der Tabellenzeile `<name>_read(path, at="")` den Satz zu `at` ergänzen. Design §9.4: dieselbe Zeile.

- [ ] **Step 6: Commit**

```bash
/usr/bin/git add src/knowledge_proxy/sources/wiki/capabilities.py tests/sources/wiki/test_capabilities.py src/knowledge_proxy/sources/wiki/README.md docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md
/usr/bin/git commit -m "feat(wiki): read a page as it was at a date or commit"
```

---

### Task 3: Änderungen einer Seite (`page_log`)

**Files:**
- Modify: `src/knowledge_proxy/sources/wiki/history.py`
- Test: `tests/sources/wiki/test_history.py`

**Interfaces:**
- Consumes: Task 1.
- Produces:
  - `@dataclass(frozen=True) class Entry:` mit den Feldern `commit: str` (voll), `date: datetime`, `author: str`, `subject: str`, `body: str` (ohne `Client:`-Zeilen, höchstens `BODY_LINES` Zeilen, getrimmt), `client: str` (`""` ohne Trailer), `merged: list[str]`, `pages: list[str]`, `diff: list[str]` und `omitted: bool = False`.
  - `merged`: je gemergtem Commit `"<id[:10]> <author>: <subject>"`, mit `" (Client: x)"` angehängt, wenn ein Trailer da ist. Neueste zuerst, höchstens `MAX_MERGED`, dann `"… and N more"`.
  - `pages`: Labels `"<path> (created|modified|deleted)"` oder `"<new> (renamed from <old>)"`.
  - `diff`: je Seite eine Zeile `"=== <label>"` und danach ihre Hunk-Zeilen (`@@`, `+`, `-`, ` `, ohne die Kopfzeilen `diff --git`, `index`, `---` und `+++` und ohne `\ No newline…`), mit `-U1` gegen den ersten Elternteil (leerer Baum beim ersten Commit), über `cut` gekürzt.
  - `cut(lines: list[str], limit: int, commit: str) -> list[str]`: Bei mehr als `limit` Zeilen bleiben die ersten `limit` und dazu `f"… {rest} more lines; read the version with at={commit[:10]}"`.
  - `async WikiHistory.page_log(head: str, path: str, since: date | None, until: date | str | None, limit: int) -> tuple[list[Entry], bool]`. `path` ist der Name bei `head` oder, für eine gelöschte Seite, ihr letzter Name. `until` als `str` ist eine volle, schon aufgelöste Commit-ID: Dann kommen nur Einträge, die älter sind als dieser Commit. Der `bool` sagt, ob es über `limit` hinaus weitere Einträge gibt.

- [ ] **Step 1: Failing Tests schreiben**

```python
async def test_page_log_lists_landed_changes_with_merged_commits(hist, head, ids):
    entries, more = await hist.page_log(head, "howto/guide.md", None, None, 10)
    assert [e.commit for e in entries] == [ids["H7"], ids["H3"], ids["H2"], ids["H1"]] and not more
    merge, drop, _, first = entries
    assert merge.subject == "Merge pull request 'move guide' (#1) from kp/desktop/move-guide into main"
    assert merge.pages == ["howto/guide.md (renamed from guide.md)"]
    assert merge.merged == [f"{ids['H5'][:10]} Test: edit guide", f"{ids['H4'][:10]} Test: move guide (Client: desktop)"]
    assert "+- step 11: reload caddy" in merge.diff
    assert (drop.client, drop.body, drop.author) == ("pipeline", "Summarised from chat 42.", "Test")
    assert {"-Use nginx for TLS termination.", "+Use caddy for TLS."} <= set(drop.diff)
    assert drop.diff[0] == "=== guide.md (modified)" and first.pages == ["guide.md (created)"]
    assert local_time(drop.date) == "2026-11-02 16:00"

async def test_page_log_of_a_deleted_page(hist, head, ids):
    entries, _ = await hist.page_log(head, "notes/x.md", None, None, 10)
    assert [(e.commit, e.pages) for e in entries] == [
        (ids["H8"], ["notes/x.md (deleted)"]), (ids["H6"], ["notes/x.md (modified)"]), (ids["H1"], ["notes/x.md (created)"])]

async def test_page_log_filters_and_pages(hist, head, ids):
    since, _ = await hist.page_log(head, "howto/guide.md", date(2026, 11, 2), None, 10)
    assert [e.commit for e in since] == [ids["H7"], ids["H3"], ids["H2"]]
    until, _ = await hist.page_log(head, "howto/guide.md", None, date(2026, 11, 2), 10)
    assert [e.commit for e in until] == [ids["H3"], ids["H2"], ids["H1"]]
    first, more = await hist.page_log(head, "howto/guide.md", None, None, 1)
    assert [e.commit for e in first] == [ids["H7"]] and more
    nxt, _ = await hist.page_log(head, "howto/guide.md", None, ids["H3"], 1)   # same-day neighbour of H3
    assert [e.commit for e in nxt] == [ids["H2"]]
    root, more = await hist.page_log(head, "howto/guide.md", None, ids["H1"], 10)
    assert root == [] and not more

async def test_page_log_keeps_umlaut_paths(hist, head, ids):
    entries, _ = await hist.page_log(head, "notes/größe.md", None, None, 10)
    assert entries[0].pages == ["notes/größe.md (created)"] and entries[0].diff[0] == "=== notes/größe.md (created)"

async def test_page_log_stops_at_the_given_head(hist, ids):
    entries, _ = await hist.page_log(ids["H3"], "guide.md", None, None, 10)
    assert [e.commit for e in entries] == [ids["H3"], ids["H2"], ids["H1"]]

def test_cut():
    assert cut(["a", "b"], 2, "0123456789abc") == ["a", "b"]
    assert cut(["a", "b", "c"], 2, "0123456789abc") == ["a", "b", "… 1 more lines; read the version with at=0123456789"]
```

- [ ] **Step 2: Run**

Run: `rtk proxy uv run pytest -q tests/sources/wiki/test_history.py`
Expected: FAIL (`Entry`, `page_log`, `cut` fehlen).

- [ ] **Step 3: Implementieren**

1. Einträge auflisten: `log --first-parent --diff-merges=first-parent --follow -M -s --format=%H` mit `-n limit+1` über `<start> -- <name>`. Ohne `until`-Commit ist `start` gleich `head` und `name` gleich `path`. Mit `since`/`until` als Datum kommen `--since=<day_start>` und `--until=<day_end>` dazu (ISO mit Offset). Mit `until` als Commit ist `start` gleich `<until>^1`, und `name` kommt aus `name_at(head, start, path)`, denn die Seite kann dort noch anders heißen. Ohne Elternteil oder ohne Namen ist das Ergebnis leer.
2. Je Eintrag die Metadaten holen: `show -s --format=%H%x1f%cI%x1f%an%x1f%P%x1f%s%x1f%(trailers:key=Client,valueonly,separator=%x2C)%x1f%b`, aufgeteilt mit `maxsplit=6`.
3. Die Namen dieses Eintrags: `diff -M --name-status -z <erster Elternteil> <commit>` **ohne** Pfadeinschränkung, denn mit nur einem Pfad erkennt git keine Umbenennung. In Python den Eintrag wählen, dessen neuer Pfad (bei `D` der alte) der laufende Name ist. Bei `R` wird der alte Pfad zum laufenden Namen für die älteren Einträge.
4. Der Diff: `diff -M -U1 <erster Elternteil> <commit> -- <alt> <neu>` (bei einer Umbenennung beide Namen).
5. Gemergte Commits nur bei mehr als einem Elternteil: `log --no-merges --format=%H%x1f%an%x1f%s%x1f%(trailers:key=Client,valueonly,separator=%x2C) <commit>^1..<commit>`.

Hinweis aus der Probe vom 2026-11-12: `--diff-merges=first-parent` gibt ohne `-s` den ganzen Patch aus. Eine Umbenennung mit starker Änderung im selben PR (Ähnlichkeit unter 50 %) erscheint als Neuanlegen; das ist bekannt und wird nicht behandelt.

- [ ] **Step 4: Run**

Run: `rtk proxy uv run pytest -q tests/sources/wiki`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
/usr/bin/git add src/knowledge_proxy/sources/wiki/history.py tests/sources/wiki/test_history.py
/usr/bin/git commit -m "feat(wiki): page history on the first-parent line with diffs and merged commits"
```

---

### Task 4: Gelöschten Text finden (`text_log`)

**Files:**
- Modify: `src/knowledge_proxy/sources/wiki/history.py`
- Test: `tests/sources/wiki/test_history.py`

**Interfaces:**
- Consumes: `Entry`, `cut`, Metadaten und Merged-Commits aus Task 3 (dieselben Hilfsfunktionen, keine Kopie).
- Produces:
  - `async WikiHistory.text_log(head: str, text: str, path: str | None, since: date | None, until: date | str | None, limit: int) -> tuple[list[Entry], bool]`. `pages`-Labels lauten `"<path> (text added|text removed|text changed)"`, sortiert nach Pfad, gekappt mit `cap_pages`. `diff` enthält je Seite `"=== <label>"` und nur die Hunks, deren `+`/`-`-Zeilen den Text enthalten (ohne Rücksicht auf Groß-/Kleinschreibung), gekürzt mit `cut`.
  - `cap_pages(labels: list[str]) -> list[str]`: Bei mehr als `MAX_PAGES` bleiben die ersten 20 und dazu `f"… and {n - 20} more pages"`.
  - Ein `GitError` mit „timed out“ im Text wird zu `SourceError("the history search took too long; narrow it with since")`.

- [ ] **Step 1: Failing Tests schreiben**

```python
async def test_text_log_finds_added_and_removed_text(hist, head, ids):
    entries, more = await hist.text_log(head, "NGINX", None, None, None, 10)
    assert [(e.commit, e.pages) for e in entries] == [
        (ids["H8"], ["notes/x.md (text removed)"]),
        (ids["H3"], ["guide.md (text removed)"]),
        (ids["H1"], ["guide.md (text added)", "notes/x.md (text added)"]),   # _template.md is ignored
    ] and not more
    assert "-Use nginx for TLS termination." in entries[1].diff
    assert all("step 5" not in line for line in entries[1].diff)            # only hunks with the text

async def test_text_log_on_one_page_follows_its_old_name(hist, head, ids):
    entries, _ = await hist.text_log(head, "nginx", "howto/guide.md", None, None, 10)
    assert [e.commit for e in entries] == [ids["H3"], ids["H1"]]

async def test_text_log_treats_text_literally(hist, head):
    for text in ["--all", "ngi.x", "n*x"]:
        assert await hist.text_log(head, text, None, None, None, 10) == ([], False)

async def test_text_log_caps_pages_and_lines(history_remote, tmp_path):
    files = {f"bulk/p{i:02}.md": f"# P{i}\n\n## Body\n" + "kiwi line\n" * 5 for i in range(25)}
    history_remote.commit("bulk import", files, when="2026-11-07T12:00:00+00:00")
    hist, head = await fresh_history(history_remote, tmp_path)   # helper: new mirror, synced, WikiHistory over it
    (entry,), _ = await hist.text_log(head, "kiwi", None, None, None, 10)
    assert len(entry.pages) == 21 and entry.pages[-1] == "… and 5 more pages"
    assert len(entry.diff) == 61 and entry.diff[-1].startswith("… ") and "read the version with at=" in entry.diff[-1]
```

- [ ] **Step 2: Run**

Run: `rtk proxy uv run pytest -q tests/sources/wiki/test_history.py -k text_log`
Expected: FAIL.

- [ ] **Step 3: Implementieren**

1. Kandidaten finden: `log --first-parent --diff-merges=first-parent -s -i -S<text> --format=%H <range> -- <pathspec>` ohne `-n`. Der Pfadausdruck ist `*.md`, mit `path` stattdessen `--follow` und dieser Pfad.
2. Die Kandidaten der Reihe nach verarbeiten, bis `limit` Einträge da sind. `more` heißt: Es sind unverarbeitete Kandidaten übrig. Sie können sich bei der Verarbeitung noch als leer erweisen, der nächste Aufruf liefert dann eben nichts.
3. Je Kandidat die Seiten finden: `diff -M -U1 -i -S<text> --name-status -z <erster Elternteil> <commit> -- <pathspec>`. Danach die `.md`-Seiten außerhalb `ignore` behalten (`is_ignored`). Bleibt keine übrig, entfällt der Eintrag.
4. „added“/„removed“/„changed“ folgt aus dem Vergleich: Wie viele `+`-Zeilen enthalten den Text (ohne Groß-/Kleinschreibung), wie viele `-`-Zeilen?

- [ ] **Step 4: Run**

Run: `rtk proxy uv run pytest -q tests/sources/wiki`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
/usr/bin/git add src/knowledge_proxy/sources/wiki/history.py tests/sources/wiki/test_history.py
/usr/bin/git commit -m "feat(wiki): find commits that added or removed a text"
```

---

### Task 5: Tool `<wiki>_history`

**Files:**
- Modify: `src/knowledge_proxy/sources/wiki/capabilities.py`, `src/knowledge_proxy/sources/wiki/history.py` (`spend`)
- Test: `tests/sources/wiki/test_capabilities.py`, `tests/sources/wiki/test_history.py`, `tests/sources/wiki/test_source.py:295`
- Docs: Wiki-README (Tabelle plus neuer Abschnitt „## History“ nach „## Search“), `README.md` Zeile 7 (Tool-Liste der Wikis), Design §9.4 (Tabelle) und neuer §9.8 „Historie (Plan 13)“ mit Verweis auf die Spec

**Interfaces:**
- Consumes: `page_log`, `text_log`, `parse_when`, `resolve`, `local_time`, `Entry` (Tasks 1, 3, 4).
- Produces:
  - `spend(entries: list[Entry], budget: int | None = None) -> list[Entry]`. Ohne Argument gilt `ANSWER_LINES`, zur Aufrufzeit gelesen, damit Tests es per `monkeypatch` senken können. Ist das Budget aufgebraucht, kommen die übrigen Einträge mit `diff=[]` und `omitted=True`. Ein Eintrag, der das Budget überschreitet, wird noch ganz geliefert.
  - `WikiTools.history(path: str, text: str, since: str, until: str, limit: int) -> Envelope`. Die Capability heißt `f"{n}_history"`, Scope `f"{n}:read"`, `timeout=FETCH_TIMEOUT + 45`. Sie steht in der Liste nach `_check` (also vor den Write-Tools).
  - Item je Eintrag:
    - `ref` = `commit[:10]`, `title` = `subject`.
    - `content` = Rumpf, dann `"merged:\n" + "\n".join("- " + m ...)`, dann der Diff (`"\n".join`). Die Teile sind mit `"\n\n"` verbunden, leere Teile entfallen. Bei `omitted` steht statt des Diffs `f"(diff left out: the answer is full; call {n}_history with path=… or {n}_read with at={commit[:10]})"`.
    - `meta` = `{"date": local_time, "author", "client", "pages": "; ".join(pages)}`, leere Werte entfallen.
    - Kein `url`, Trust der Quelle.
  - Warnungen:
    - `moved` (alter Pfad) mit `f"{old} → {new}"`.
    - `more` mit `f"more entries: call again with until={oldest[:10]}"`.
    - `nothing_found` bei leerem Ergebnis, mit `f"no change of {path}"` bzw. `f"no commit added or removed '{text}'"` + `f" in {path}"`. Dazu kommen gegebenenfalls `f" since {since}"` und `f" until {until}"`.

- [ ] **Step 1: Failing Tests schreiben**

```python
async def test_history_tool_items(htools, history_remote):
    ids = history_remote.ids
    env = await htools.history("howto/guide.md", "", "", "", 2)
    assert [i.ref for i in env.items] == [ids["H7"][:10], ids["H3"][:10]]
    drop = env.items[1]
    assert drop.title == "drop the nginx line" and drop.url is None
    assert drop.meta == {"date": "2026-11-02 16:00", "author": "Test", "client": "pipeline", "pages": "guide.md (modified)"}
    assert drop.content.startswith("Summarised from chat 42.\n\n=== guide.md (modified)")
    assert "merged:\n- " in env.items[0].content
    assert [(w.code, w.message) for w in env.warnings] == [("more", f"more entries: call again with until={ids['H3'][:10]}")]

async def test_history_tool_old_name_and_text(htools, history_remote):
    env = await htools.history("guide.md", "", "", "", 10)
    assert env.warnings[0].message == "guide.md → howto/guide.md" and len(env.items) == 4
    env = await htools.history("", "caddy", "2026-11-06", "", 10)
    assert env.items == [] and env.warnings[-1].message == "no commit added or removed 'caddy' since 2026-11-06"

@pytest.mark.parametrize(("args", "message"), [
    (("", "", "", "", 10), "give path, text or both"),
    (("", "ng", "", "", 10), "text must be one line of 3 to 200 characters"),
    (("", "a\nb", "", "", 10), "text must be one line of 3 to 200 characters"),
    (("", "x" * 201, "", "", 10), "text must be one line of 3 to 200 characters"),
    (("howto/guide.md", "", "abcdef1", "", 10), "since must be a date (YYYY-MM-DD)"),
    (("howto/guide.md", "", "", "soon", 10), "until must be a date (YYYY-MM-DD) or a commit id (7 to 40 hex characters)"),
    (("../x.md", "", "", "", 10), None),   # page_path error as in read
])
async def test_history_tool_rejects_bad_input(htools, args, message):
    with pytest.raises(SourceError) as exc:
        await htools.history(*args)
    if message:
        assert str(exc.value) == message

def test_spend_leaves_out_diffs_after_the_budget():
    now = datetime(2026, 11, 12, tzinfo=timezone.utc)
    entries = [Entry("c" * 40, now, "a", "s", "", "", [], [], ["x"] * 4) for _ in range(3)]
    spent = spend(entries, 6)
    assert [len(e.diff) for e in spent] == [4, 4, 0] and [e.omitted for e in spent] == [False, False, True]
```

In `test_capabilities` wird die Liste zu `[..., "facts_wiki_check", "facts_wiki_history"]` und die Timeouts zu `[20, 35, 20, 45, 60]`. In `test_source.py:295` kommt `"facts_wiki_history"` in die sortierte Liste.

- [ ] **Step 2: Run**

Run: `rtk proxy uv run pytest -q tests/sources/wiki/test_capabilities.py tests/sources/wiki/test_history.py tests/sources/wiki/test_source.py`
Expected: FAIL.

- [ ] **Step 3: Implementieren** `WikiTools.history` und die Capability

Reihenfolge:
1. Eingaben prüfen: `path` mit `page_path`, `text` (`.strip()`, Länge, eine Zeile, `has_hidden_characters`), `since` mit `parse_when(..., commits=False)`, `until` mit `parse_when`. Für Länge, Zeilenumbruch und versteckte Zeichen gibt es eine einzige Meldung: `"text must be one line of 3 to 200 characters"`. Fehlen beide Angaben, kommt `"give path, text or both"`.
2. `refresh()`, dann `head` einmal lesen.
3. Ein Commit als `until` wird mit `resolve` geprüft.
4. Ein `path`, den es bei `head` nicht gibt, folgt `follow_rename(rel, await self.mirror.renames(), …)` wie in `read`, mit Warnung `moved`. Gibt es kein Ziel, bleibt der Pfad (gelöschte Seite).
5. Je nach Eingabe `page_log` oder `text_log` aufrufen, dann `spend`, dann die Items bauen.

Capability `history(path: str = "", text: str = "", since: str = "", until: str = "", limit: Annotated[int, Field(ge=1, le=50)] = 10)`. Beschreibung (Spec §6):

> Changes of the wiki over time, newest first, on the branch as changes landed (a merged pull request counts at its merge). With `path`: the changes of that page (date, author, commit message, `Client` of agent writes, merged commits, the changed lines). With `text`: the commits that added or removed this text (case-insensitive, fixed text), on all pages or only on `path`. `since`/`until` are dates (YYYY-MM-DD); `until` also takes a commit to page on (see the warning 'more'). Use this only when the user asks about an earlier state or about something no longer in the wiki: read the current page first and, if it keeps its own change log, that log; the history also shows changes the log does not mention. Commit messages vary in quality: if the reason for a change is not clear from them, tell the user so instead of guessing. The whole version at a commit: {n}_read with `at`.

- [ ] **Step 4: Run**

Run: `rtk proxy uv run pytest -q`
Expected: PASS (788 + neue Tests).

- [ ] **Step 5: Docs.**
  - Wiki-README: Tabellenzeile `<name>_history(path="", text="", since="", until="", limit=10)`. Abschnitt „## History“ mit Zeitachse (erste Elternlinie, Committer-Datum, Tagesende in Prozess-Zeitzone), festem `head`, den Grenzen aus den Global Constraints, `moved`/`more`/`nothing_found`/`historical` und der bekannten Grenze (Umbenennung unter 50 % Ähnlichkeit).
  - `README.md` Zeile 7: `history` in der Tool-Liste.
  - Design §9.4: Zeile `<wiki>_history`. §9.8: zwei Sätze und Verweis auf die Spec.

- [ ] **Step 6: Commit**

```bash
/usr/bin/git add src/knowledge_proxy/sources/wiki/ tests/sources/wiki/ README.md docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md
/usr/bin/git commit -m "feat(wiki): <wiki>_history tool with paging, answer budget and notices"
```

---

### Task 6: Messung und Abschluss

**Files:**
- Modify: `docs/superpowers/specs/2026-11-12-wiki-history-design.md` (§7 Messwerte, Status)
- Wegwerf-Skript im Scratchpad der Session (nicht committen)

- [ ] **Step 1: Synthetisches Repo messen.** Ein Skript im Scratchpad baut ein Repo mit 5.000 Commits auf der ersten Elternlinie über 200 Seiten (je Commit eine Seite geändert, jede 50. Änderung als `--no-ff`-Merge eines Ein-Commit-Branches). Gemessen wird mit `WikiHistory` direkt (`asyncio.run`):
  - `text_log` mit einem Text, der in den ersten 10 Commits verschwand;
  - `page_log` einer Seite ohne Grenzen;
  - `resolve` eines Datums in der Mitte.

  Expected: jeder Aufruf unter dem git-Timeout (15 s). Die Werte (Laufzeit, Rechner) kommen nach §7 der Spec. Überschreitet `text_log` 5 s, notiert §7 die Empfehlung `since` mit dem Messwert; am Code ändert sich nichts.

- [ ] **Step 2: Gegen eine Kopie des echten Facts-Wikis.** `WikiTools` über `repo_url = file:///Users/me/PycharmProjects/knowledge-proxy/data/wikis/facts_wiki` (lokaler Spiegel im Haupt-Checkout, nur lesend geklont) mit `ignore` aus `config.example.toml`. Aufrufe:
  - `history("", "Lateinisch", "", "", 10)`
  - `history("garden/lavendel.md", "", "", "", 10)`
  - `read("garden/lavendel.md", at="2026-10-13")`

  Expected: Der Merge `c6bb959` erscheint mit 11 Seiten und gekürztem Diff. Die Antwortgrößen (Zeichen des Textblocks) kommen nach §7.

- [ ] **Step 3: Gesamtlauf.**

Run: `rtk proxy uv run pytest -q`
Expected: alle grün.

- [ ] **Step 4: Spec-Status** auf „umgesetzt mit Plan 13“ setzen, Messwerte in §7.

- [ ] **Step 5: Commit**

```bash
/usr/bin/git add docs/superpowers/specs/2026-11-12-wiki-history-design.md
/usr/bin/git commit -m "docs(spec): wiki history measured and implemented"
```

Merge, Push und Deploy nur auf Wort des Users.
