# knowledge-proxy Plan 7: Härtung nach dem Projekt-Review

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> **Umgesetzt 2026-10-13:** Was der Code anders macht als der Plan-Text, steht am Ende unter „Abweichungen nach Review“.

**Goal:** Die Funde des Projekt-Reviews vom 2026-10-13 schließen, die der User beauftragt hat: Paket 1 (Wiki-Suche gegen überlange Wörter, Hindsight-Client ohne Proxy-Einstellungen aus der Umgebung, Tests „Token nie im Log“, echte Drift-Schleife, Lock-Wächter, Beispiel-Config und README) und Paket 3 (gemeinsame kleine Helfer im Core statt doppelter Zeilen in den Quellen).

**Architecture:** Kleine, lokale Änderungen ohne neues Modul. `query_words` kürzt jedes Wort auf 64 Zeichen. Der Hindsight-Transport bekommt eine eigene `httpx_client_factory` mit `trust_env=False`. `core/source.py` erhält `elapsed_ms`, `describe` und `one_line`, `core/config.py` macht `_model` als `parse_section` öffentlich und ergänzt `section_secret`; die drei Quellen, die CLI und der Server nutzen sie. Alles andere sind Tests und Doku.

**Tech Stack:** Python 3.13, uv, FastMCP 4.0.11, `httpx2` 2.13, pytest (asyncio auto, `--import-mode=importlib`). Keine neue Abhängigkeit, kein `uv lock`.

**Spec:** `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md` §4 (Struktur, Regel „Quellen importieren einander nicht“), §8 (Hindsight-Upstream), §9.3 (Wiki-Suche), §17 (Tests). Herkunft der Funde: das Projekt-Review vom 2026-10-13 (drei Reviewer: Komplexität, Bugs/Sicherheit, Tests/Doku); die IDs (I-1, M-2, T1 …) stammen aus deren Berichten.

**Voraussetzung:** `main` = `origin/main` = `c6edd61`, 628 passed (~40–43 s).

**Umgebung (für jeden Task):** nur im Worktree arbeiten; git immer als `/usr/bin/git …` (der RTK-Hook schreibt `git` zu `rtk git` um, das blockt der Worktree-Schutz); echte pytest-Ausgabe mit `rtk proxy uv run pytest -q …`; ein Befehl pro Shell-Aufruf; Dateien mit dem Write- oder Edit-Tool. Commit-Trailer: der des eigenen Modells. Keine Proben, die einen Key oder Token ausgeben; Tests nur gegen Fakes, nie gegen echte Dienste.

**Verifizierte Fakten (Prototyp auf einer Kopie von `c6edd61`, Task für Task rot/grün; das Ergebnis ist Datei für Datei der Code dieses Plans):**
- Zählung: Task 1 → 630, Task 2 → 632, Task 3 → 633, Task 4 → 633, Task 5 → 637 passed (voller Lauf 39,8 s).
- Rot: Task 1 zwei Fehlschläge (`test_fts_query_cuts_long_words`, `test_a_word_longer_than_the_cut_still_finds_its_page`); Task 2 und Task 5 der Importfehler beim Sammeln; Task 4 ein Fehlschlag (kein Client mit `stories:read`). Task 3 sind Wächtertests, sofort grün; Mutationsprobe: `DriftWatch.start()` ohne Schleife (`asyncio.create_task(asyncio.sleep(3600))`) lässt beide neuen Drift-Tests fallen. Task 2, Mutationsprobe: ohne `httpx_client_factory` fällt `test_proxy_settings_from_the_environment_are_ignored` (der Aufruf geht an den Schein-Proxy).
- Wiki-Suche, gemessen auf einem dichten Index (100 Seiten × 8 Abschnitte × 40 Zeilen mit „Server“): 32 verschiedene Wörter mit 33–64 Zeichen, deren Trigramme alle vorkommen (der schlimmste Fall nach der Kürzung), 0,46 s und +74 MB; ein Wort mit 10.000 Zeichen nach der Kürzung 0,017 s. Das Review maß ungekürzt: 30.000 Zeichen 3,3 s und +331 MB; 32 × 30.000 Zeichen über 8 GB (Abbruch). Die Abfrage läuft synchron auf der Event-Loop, blockiert also alle Clients.
- FastMCP 4.0.11, `StreamableHttpTransport.connect_session`: Eine `httpx_client_factory` wird mit `headers`, `auth`, `follow_redirects=True` und (nur wenn gesetzt) `timeout` aufgerufen; ohne Factory baut `mcp.shared._httpx_utils.create_mcp_http_client` den Client mit `Timeout(30, read=300)` und ohne Redirect-Folgen (der Transport folgt Redirects innerhalb des Origins selbst). Deshalb nimmt `_http_client` `follow_redirects` an und verwirft es: Der Vorschlag aus dem Review (`lambda **kw: httpx2.AsyncClient(trust_env=False, **kw)`) hätte Redirects auf HTTP-Ebene eingeschaltet.
- Task 5 ändert keinen sichtbaren Text: Smoke-Details, `ConfigError`-Texte („source 'x': …“, „[semantic]: …“) und Log-Zeilen bleiben gleich, die bestehenden Tests darauf laufen unverändert.

**Bewusst nicht im Plan** (vom User nicht beauftragt oder ohne Auslöser; IDs aus den Review-Berichten): M-1 Zugangsdaten in Hindsight-, LightRAG- und TEI-URLs ablehnen (wie bei den Wiki-URLs, ~10 Zeilen); M-3 Warnzeilen im Textblock als eigenes Element rendern; der Guard gegen doppeltes `DriftWatch.start()` und ein Docstring für `check()`; die Doku-Diät (Pläne archivieren, Übergabe kürzen, Spec entschlacken; Entscheidung des Users offen); `pytest-xdist` (Entscheidung des Users: nein); `hindsight_explore` und `<lightrag>_ask` erst nach Messung im Call-Log streichen; gebundene Methoden als Handler; das doppelte `_envelope()`; Testlücken T4–T8 und schwache Tests W1, W3–W6; Doku-Funde D3–D10; die übrigen offenen Minor-Funde aus Plan 6 (Übergabe, „Stand Plan 6“).

**Arbeitsweise:** wählt der User (Vorschlag wie Plan 6: pro Task Implementer Sonnet → Spec-Review Sonnet und Code-Review parallel, Opus für Task 1, 2 und 5, Sonnet für Task 3, 4 und 6 → Fixes per `SendMessage` an denselben Implementer → Re-Review nur der Fixes; Review-Funde als Folge-Commits, Abweichungen vom Plan-Text in „Abweichungen nach Review“ (Task 6)).

## Global Constraints

- Python 3.13, keine neue Abhängigkeit (auch kein `pytest-xdist`, Entscheidung des Users 2026-10-13), kein `uv lock`.
- Quellen importieren keine anderen Quellen und kein FastMCP-Server-API; gemeinsame Helfer liegen im Core (`core/source.py`, `core/config.py`) und kennen keine konkrete Quelle (§4).
- Sichtbares Verhalten ändert sich nur, wo ein Task es sagt: Suchwörter höchstens 64 Zeichen (Task 1), Hindsight-HTTP-Client ohne Proxy-Umgebung und ohne Redirects (Task 2), Beispiel-Config und README (Task 4). Fehlertexte, Smoke-Ausgaben und Log-Zeilen bleiben zeichengleich.
- `SourceError`-Texte bleiben generisch; Upstream-Text nur einzeilig gekürzt ins Log, nie ein Secret.
- Testinhalte sind erfunden; Tests nur gegen Fakes.

## Review Focus

1. **Ein Agent schickt `<wiki>_search` eine riesige Query** (32 Wörter à 30.000 Zeichen): Die Antwort kommt in Sekundenbruchteilen statt nach Minuten, und ein langes Wort findet seine Seite weiter über seine ersten 64 Zeichen (`test_fts_query_cuts_long_words`, `test_a_word_longer_than_the_cut_still_finds_its_page`, Task 1).
2. **`kp serve` läuft mit `HTTPS_PROXY` in der Umgebung** (etwa auf dem Laptop): Der Hindsight-Token geht nie an den Proxy, und der HTTP-Client folgt keinen Redirects (`test_proxy_settings_from_the_environment_are_ignored`, `test_http_client_follows_no_redirects_and_ignores_the_environment`, Task 2).
3. **Hindsight oder Forgejo antworten mit einem Fehler:** Der Fehlertext steht im Log, der Token nie, auch nicht als Basic-Header (Task 2 und Task 3).
4. **Wer die Beispiel-Config übernimmt und kein LightRAG betreibt,** löscht die Sektion samt `stories:read`; ein vergessener Scope stoppt den Server mit einer klaren Meldung (README, Task 4).
5. **Nach dem Umbau in Task 5** sehen `kp smoke`, Config-Fehler und Logs aus wie vorher (die bestehenden Tests auf diese Texte, Task 5).

---

## Dateistruktur nach Plan 7

```
src/knowledge_proxy/
  core/source.py                  + elapsed_ms, describe, one_line
  core/config.py                  _model → parse_section (öffentlich), + section_secret
  cli.py                          describe
  interfaces/mcp/server.py        elapsed_ms statt _ms
  sources/wiki/index.py           query_words kürzt Wörter auf 64 Zeichen
  sources/wiki/__init__.py        parse_section, section_secret, describe, elapsed_ms
  sources/hindsight/upstream.py   _http_client (trust_env=False, keine Redirects), one_line statt _short
  sources/hindsight/__init__.py   parse_section, section_secret, describe, elapsed_ms
  sources/lightrag/upstream.py    one_line statt _short
  sources/lightrag/capabilities.py  one_line aus dem Core (kein privater Import mehr)
  sources/lightrag/__init__.py    parse_section, section_secret, describe, elapsed_ms
config.example.toml               stories:read für laptop und desktop
README.md                         `check` in der Tool-Liste, Hinweis zu stories:read
docs/extending.md                 die Core-Helfer
tests/
  core/test_source.py             neu (3)
  core/test_config.py             + 2
  core/test_drift.py              Start/Stop-Test → zwei Tests mit echtem Schleifendurchlauf
  sources/wiki/test_index.py      + 2
  sources/wiki/test_repo.py       Token und Basic-Header nicht im Log
  sources/hindsight/test_upstream.py  + 2, Token nicht im Log; _short-Test wandert in den Core
  sources/hindsight/test_source.py    − Duplikat, + Lock-Wächter
  sources/lightrag/test_source.py     Lock-Test ohne Versions-Pin
  test_example_config.py          jede Quelle hat einen Leser
```

---

### Task 1: Wiki-Suche kürzt überlange Wörter (I-1)

**Files:**
- Modify: `src/knowledge_proxy/sources/wiki/index.py`, `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md` (§9.3)
- Test: `tests/sources/wiki/test_index.py`

**Interfaces:**
- Consumes: `query_words(text) -> list[str]`, `fts_query(text) -> str`, `SectionIndex.search(query, limit)` (unverändert in der Signatur).
- Produces: `query_words` liefert höchstens 32 verschiedene Wörter, jedes höchstens 64 Zeichen lang (Konstante `_MAX_WORD = 64`). `search.py` (`snippet`) nutzt dieselbe Liste und braucht keine Änderung.

- [ ] **Step 1: Die fehlschlagenden Tests schreiben**

In `tests/sources/wiki/test_index.py`:

Alt:
```python
def test_fts_query_caps_and_dedupes_words():
    words = [f"word{i:02d}" for i in range(40)]
    assert fts_query(" ".join(words)).split(" OR ") == [f'"{w}"' for w in words[:32]]
    assert fts_query("ports ports teig ports") == '"ports" OR "teig"'
```
Neu:
```python
def test_fts_query_caps_and_dedupes_words():
    words = [f"word{i:02d}" for i in range(40)]
    assert fts_query(" ".join(words)).split(" OR ") == [f'"{w}"' for w in words[:32]]
    assert fts_query("ports ports teig ports") == '"ports" OR "teig"'


def test_fts_query_cuts_long_words():
    long = "erv" * 10_000  # every trigram of it occurs in "server": uncut, one such word took seconds and 300 MB
    assert fts_query(long) == f'"{long[:64]}"'
    assert fts_query(f"{long}a {long}b") == f'"{long[:64]}"'  # the same after cutting: one term


def test_a_word_longer_than_the_cut_still_finds_its_page():
    token = "".join(f"n{i:02d}" for i in range(30))  # one word of 90 characters
    index = build({**PAGES, "homelab/token.md": f"# Token\n\n## Value\n{token}\n"})
    assert paths(index, index.search(f"{token}-tail", 10)) == ["homelab/token.md"]  # found by its first 64
```

- [ ] **Step 2: Rot prüfen**

Run: `rtk proxy uv run pytest -q tests/sources/wiki/test_index.py`
Expected: FAIL, `2 failed, 20 passed` (`test_fts_query_cuts_long_words`, `test_a_word_longer_than_the_cut_still_finds_its_page`: ungekürzt enthält die Phrase die Trigramme von „-tail“, die Seite hat sie nicht).

- [ ] **Step 3: Wörter kürzen**

In `src/knowledge_proxy/sources/wiki/index.py`:

Alt:
```python
_MAX_WORDS = 32  # every word is an OR term; thousands of them would block the event loop for seconds


def query_words(text: str) -> list[str]:
    """The first 32 distinct words of user text (>= 3 chars, the trigram minimum), edge punctuation stripped.

    One list for the FTS query and the snippet, so both look at the same words.
    """
    text = text.replace("\x00", " ").encode("utf-8", "ignore").decode()  # NUL and lone surrogates break SQLite
    words = (w.strip(_EDGE_PUNCTUATION) for w in text.split())
    return list(dict.fromkeys(w for w in words if len(w) >= 3))[:_MAX_WORDS]
```
Neu:
```python
_MAX_WORDS = 32  # every word is an OR term; thousands of them would block the event loop for seconds
_MAX_WORD = 64  # a word is a phrase of all its trigrams: a 30,000-character word took seconds and 300 MB


def query_words(text: str) -> list[str]:
    """The first 32 distinct words of user text (>= 3 chars, the trigram minimum), edge punctuation stripped,
    each cut to 64 characters (its first 64 still find it).

    One list for the FTS query and the snippet, so both look at the same words.
    """
    text = text.replace("\x00", " ").encode("utf-8", "ignore").decode()  # NUL and lone surrogates break SQLite
    words = (w.strip(_EDGE_PUNCTUATION)[:_MAX_WORD] for w in text.split())
    return list(dict.fromkeys(w for w in words if len(w) >= 3))[:_MAX_WORDS]
```

- [ ] **Step 4: Grün prüfen**

Run: `rtk proxy uv run pytest -q tests/sources/wiki`
Expected: PASS, `330 passed`.

Run: `rtk proxy uv run pytest -q`
Expected: PASS, `630 passed`.

- [ ] **Step 5: Spec §9.3 nachziehen**

In `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md`:

Alt:
```markdown
Query wird bereinigt (Wörter ab 3 Zeichen, Satzzeichen am Rand entfernt, höchstens 32 verschiedene,
gequotet, mit OR verknüpft), damit FTS-Syntax weder Fehler noch Injection erzeugt. Bei einem neuen
```
Neu:
```markdown
Query wird bereinigt (Wörter ab 3 Zeichen, Satzzeichen am Rand entfernt, jedes auf 64 Zeichen gekürzt,
höchstens 32 verschiedene, gequotet, mit OR verknüpft), damit FTS-Syntax weder Fehler noch Injection erzeugt.
Ein Wort ist eine Phrase aus all seinen Trigrammen, und die Abfrage läuft auf der Event-Loop: Ungekürzt kostete
ein Wort mit 30.000 Zeichen 3 s und 300 MB, 32 solche Wörter mehrere GB (Projekt-Review 2026-10-13); gekürzt
bleibt der schlimmste Fall unter einer halben Sekunde, und ein langes Wort findet seine Seite über die ersten 64
Zeichen. Bei einem neuen
```

- [ ] **Step 6: Commit**

```bash
/usr/bin/git add src/knowledge_proxy/sources/wiki/index.py tests/sources/wiki/test_index.py docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md
/usr/bin/git commit -m "fix(wiki): search cuts every query word to 64 characters (an overlong word blocked the event loop)"
```

---

### Task 2: Hindsight-Client ohne Proxy-Einstellungen aus der Umgebung (M-2, T1 Hindsight)

**Files:**
- Modify: `src/knowledge_proxy/sources/hindsight/upstream.py`, `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md` (§8)
- Test: `tests/sources/hindsight/test_upstream.py`

**Interfaces:**
- Consumes: `StreamableHttpTransport(url, auth=…, httpx_client_factory=…)` (FastMCP 4.0.11), Fixture `hindsight_server` (`tests/sources/hindsight/conftest.py`, liefert `(url, state)`; `state["headers"]` sind die empfangenen Header).
- Produces: `sources.hindsight.upstream._http_client(headers=None, timeout=None, auth=None, **_) -> httpx2.AsyncClient` mit `trust_env=False` und ohne Redirect-Folgen. `_short` und `MAX_ERROR` bleiben in diesem Task (Task 5 ersetzt sie).

- [ ] **Step 1: Die fehlschlagenden Tests schreiben**

In `tests/sources/hindsight/test_upstream.py`:

Alt:
```python
from knowledge_proxy.sources.hindsight.upstream import MAX_ERROR, HindsightUpstream, _payload, _short
```
Neu:
```python
from knowledge_proxy.sources.hindsight.upstream import MAX_ERROR, HindsightUpstream, _http_client, _payload, _short
```

Alt:
```python
@pytest.mark.parametrize(
    "options,detail",
    [({"fail_recall": True}, "recall exploded"), ({"raise_recall": True}, "postgres://")],
    ids=["error-field", "is-error"],
)
async def test_upstream_errors_become_generic_source_errors(hindsight_server, options, detail):
    url, _ = await hindsight_server(**options)
    with pytest.raises(SourceError) as exc:
        await HindsightUpstream(url, "t", 5.0).call("recall", {"query": "q"})
    assert str(exc.value) == "hindsight recall failed (upstream error)"
    assert detail not in str(exc.value)


async def test_unreachable_upstream_raises_source_error():
    with pytest.raises(SourceError) as exc:
        await HindsightUpstream("http://127.0.0.1:9/mcp", "t", 2.0).call("recall", {"query": "q"})
    assert str(exc.value) == "hindsight recall call failed (RuntimeError)"  # the exception type, not its text
```
Neu:
```python
async def test_proxy_settings_from_the_environment_are_ignored(hindsight_server, monkeypatch):
    url, state = await hindsight_server()
    for var in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.setenv(var, "http://127.0.0.1:9")  # nothing listens there: a call through it would fail
    for var in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(var, raising=False)
    data = await HindsightUpstream(url, "UPSTREAM-SECRET", 5.0).call("recall", {"query": "q"})
    assert data["results"][0]["id"] == "m-q"
    assert state["headers"][-1]["authorization"] == "Bearer UPSTREAM-SECRET"


def test_http_client_follows_no_redirects_and_ignores_the_environment():
    client = _http_client(headers={}, auth=None, follow_redirects=True)  # FastMCP asks every factory for redirects
    assert client.follow_redirects is False
    assert client.trust_env is False


@pytest.mark.parametrize(
    "options,detail",
    [({"fail_recall": True}, "recall exploded"), ({"raise_recall": True}, "postgres://")],
    ids=["error-field", "is-error"],
)
async def test_upstream_errors_become_generic_source_errors(hindsight_server, caplog, options, detail):
    url, _ = await hindsight_server(**options)
    with pytest.raises(SourceError) as exc:
        await HindsightUpstream(url, "UPSTREAM-SECRET", 5.0).call("recall", {"query": "q"})
    assert str(exc.value) == "hindsight recall failed (upstream error)"
    assert detail not in str(exc.value)
    assert detail in caplog.text  # the upstream text goes to the log ...
    assert "UPSTREAM-SECRET" not in caplog.text  # ... the token never


async def test_unreachable_upstream_raises_source_error(caplog):
    with pytest.raises(SourceError) as exc:
        await HindsightUpstream("http://127.0.0.1:9/mcp", "UPSTREAM-SECRET", 2.0).call("recall", {"query": "q"})
    assert str(exc.value) == "hindsight recall call failed (RuntimeError)"  # the exception type, not its text
    assert "recall call failed" in caplog.text
    assert "UPSTREAM-SECRET" not in caplog.text
```

- [ ] **Step 2: Rot prüfen**

Run: `rtk proxy uv run pytest -q tests/sources/hindsight/test_upstream.py`
Expected: FAIL, `1 error` beim Sammeln: `ImportError: cannot import name '_http_client' from 'knowledge_proxy.sources.hindsight.upstream'`.

- [ ] **Step 3: Den HTTP-Client des Transports selbst bauen**

In `src/knowledge_proxy/sources/hindsight/upstream.py`:

Alt:
```python
"""MCP client to Hindsight.

A plain `fastmcp.Client` (not `ProxyClient`): FastMCP proxies forward inbound request headers
upstream by default; a plain client sends only its own token. Hindsight reports errors as a normal
result with an `error` field, which is turned into SourceError here.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
```
Neu:
```python
"""MCP client to Hindsight.

A plain `fastmcp.Client` (not `ProxyClient`): FastMCP proxies forward inbound request headers
upstream by default; a plain client sends only its own token. Its HTTP client takes no proxy settings
from the environment. Hindsight reports errors as a normal result with an `error` field, which is turned
into SourceError here.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import httpx2
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
```

Alt:
```python
class HindsightUpstream:
    def __init__(self, url: str, token: str, timeout: float):
        self._url = url
        self._token = token
        self._timeout = timeout

    def _client(self, timeout: float) -> Client:
        # mode="legacy": Hindsight runs FastMCP 3 (classic initialize handshake); saves a round trip.
        return Client(StreamableHttpTransport(self._url, auth=self._token), timeout=timeout, mode="legacy")
```
Neu:
```python
def _http_client(
    headers: dict[str, str] | None = None,
    timeout: httpx2.Timeout | None = None,
    auth: httpx2.Auth | None = None,
    **_: Any,
) -> httpx2.AsyncClient:
    """The MCP SDK's default client (same timeouts), but without proxy settings from the environment: an
    HTTPS_PROXY there would get the token. FastMCP passes `follow_redirects=True` to every factory; it is
    dropped, the transport follows redirects within the origin itself."""
    return httpx2.AsyncClient(
        headers=headers, timeout=timeout or httpx2.Timeout(30.0, read=300.0), auth=auth, trust_env=False
    )


class HindsightUpstream:
    def __init__(self, url: str, token: str, timeout: float):
        self._url = url
        self._token = token
        self._timeout = timeout

    def _client(self, timeout: float) -> Client:
        # mode="legacy": Hindsight runs FastMCP 3 (classic initialize handshake); saves a round trip.
        transport = StreamableHttpTransport(self._url, auth=self._token, httpx_client_factory=_http_client)
        return Client(transport, timeout=timeout, mode="legacy")
```

- [ ] **Step 4: Grün prüfen und die Mutation probieren**

Run: `rtk proxy uv run pytest -q tests/sources/hindsight`
Expected: PASS, `64 passed`.

Mutationsprobe (nicht committen): in `_client` `, httpx_client_factory=_http_client` entfernen, dann
`rtk proxy uv run pytest -q tests/sources/hindsight/test_upstream.py -k proxy_settings` → `1 failed` (der Aufruf geht an den Schein-Proxy); die Änderung zurücknehmen (mit dem Edit-Tool, nicht mit `git checkout`) und den Lauf grün wiederholen.

Run: `rtk proxy uv run pytest -q`
Expected: PASS, `632 passed`.

- [ ] **Step 5: Spec §8 nachziehen**

In `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md`:

Alt:
```markdown
**Upstream-Zugriff:** schlichter `fastmcp.Client` mit `StreamableHttpTransport(url,
auth=<token>)`, kein `ProxyClient`, damit kein eingehender Header weitergereicht wird. Eine neue
```
Neu:
```markdown
**Upstream-Zugriff:** schlichter `fastmcp.Client` mit `StreamableHttpTransport(url,
auth=<token>)`, kein `ProxyClient`, damit kein eingehender Header weitergereicht wird. Sein HTTP-Client
(`upstream.py` `_http_client`) übernimmt keine Proxy-Einstellungen aus der Umgebung (`trust_env=False`, ein
`HTTPS_PROXY` bekäme sonst den Token) und folgt selbst keinen Redirects (der Transport folgt ihnen nur innerhalb
des Origins). Eine neue
```

- [ ] **Step 6: Commit**

```bash
/usr/bin/git add src/knowledge_proxy/sources/hindsight/upstream.py tests/sources/hindsight/test_upstream.py docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md
/usr/bin/git commit -m "fix(hindsight): the upstream HTTP client ignores proxy settings from the environment; token never in the log"
```

---

### Task 3: Drift-Schleife wirklich durchlaufen, Lock-Wächter, git-Header nicht im Log (T1 git, T2, T3, W2)

**Files:**
- Test: `tests/core/test_drift.py`, `tests/sources/hindsight/test_source.py`, `tests/sources/lightrag/test_source.py`, `tests/sources/wiki/test_repo.py`

**Interfaces:**
- Consumes: `DriftWatch.start()`, `.stop()`, `.running`, `.report` (`core/drift.py`, unverändert); `LOCK_PATH` und `USED_BY` von Hindsight (`sources/hindsight/__init__.py`, `sources/hindsight/capabilities.py`) und LightRAG; `load_lock`; die Fixture `http_401` und die Konstanten `TOKEN`, `BASIC` in `test_repo.py`.
- Produces: nur Tests. Kein Produktionscode ändert sich.

Wächtertests: Sie sind sofort grün. Den Beleg liefert Step 2 als Mutationsprobe.

- [ ] **Step 1: Die Tests schreiben**

In `tests/core/test_drift.py` (der bisherige Start/Stop-Test lässt den Schleifenkörper nie laufen: `stop()` bricht die Task vor ihrem ersten Schritt ab):

Alt:
```python
async def test_watch_start_and_stop_do_not_hang(tmp_path):
    watch = DriftWatch(Contracted(tmp_path, contract=RuntimeError("down")), interval=3600.0)
    watch.start()
    assert watch.running
    await watch.stop()
    assert not watch.running
```
Neu:
```python
async def test_watch_checks_at_start_and_stops(tmp_path):
    watch = DriftWatch(Contracted(tmp_path), interval=3600.0)
    watch.start()
    await asyncio.sleep(0)  # the loop's first step: the check at start
    assert watch.report.no_lock
    assert watch.running
    await watch.stop()
    assert not watch.running


async def test_watch_keeps_running_without_an_upstream_and_stops(tmp_path, caplog):
    watch = DriftWatch(Contracted(tmp_path, contract=RuntimeError("down")), interval=3600.0)
    watch.start()
    await asyncio.sleep(0)
    assert "up: drift check failed" in caplog.text
    assert watch.running  # waits for the next try
    await watch.stop()
    assert not watch.running
```

In `tests/sources/hindsight/test_source.py` den Import ergänzen, das Duplikat streichen (`DriftWatch` ohne Lock prüft `tests/core/test_drift.py::test_watch_without_lock_has_no_notice`, den Weg über Hindsight `test_smoke_warns_without_lock_and_is_clean_with_one`) und den Lock-Wächter anhängen:

Alt:
```python
from knowledge_proxy.core.drift import HasContract, write_lock
from knowledge_proxy.core.observability import CallLog
from knowledge_proxy.core.registry import build_sources
from knowledge_proxy.core.source import Source
from knowledge_proxy.interfaces.mcp.server import build_server
from knowledge_proxy.sources.hindsight import HindsightSource, build
from knowledge_proxy.sources.hindsight.config import HindsightConfig
```
Neu:
```python
from knowledge_proxy.core.drift import HasContract, load_lock, write_lock
from knowledge_proxy.core.observability import CallLog
from knowledge_proxy.core.registry import build_sources
from knowledge_proxy.core.source import Source
from knowledge_proxy.interfaces.mcp.server import build_server
from knowledge_proxy.sources.hindsight import LOCK_PATH, HindsightSource, build
from knowledge_proxy.sources.hindsight.capabilities import USED_BY
from knowledge_proxy.sources.hindsight.config import HindsightConfig
```

Alt (wird ersatzlos gestrichen, samt der zwei Leerzeilen danach):
```python
async def test_drift_without_lock_adds_no_warning(hindsight_server, tmp_path):
    url, _ = await hindsight_server()
    source = make_source(url, tmp_path)
    report = await source.drift.check()
    assert report.no_lock
    assert source.drift.notices() == []


```

Ans Ende der Datei anhängen (zwei Leerzeilen davor):
```python
def test_the_shipped_lock_pins_the_used_tools():
    lock = load_lock(LOCK_PATH)
    assert lock is not None
    assert sorted(lock["tools"]) == sorted(USED_BY)
    assert isinstance(lock["server_version"], str) and lock["server_version"]  # any version: accept may change it
```

In `tests/sources/lightrag/test_source.py` (der Versions-Pin machte ein berechtigtes `kp upstream accept` nach einem Upgrade rot):

Alt:
```python
from knowledge_proxy.sources.lightrag import LOCK_PATH, LightRagSource, build
from knowledge_proxy.sources.lightrag.config import LightRagConfig
```
Neu:
```python
from knowledge_proxy.sources.lightrag import LOCK_PATH, LightRagSource, build
from knowledge_proxy.sources.lightrag.capabilities import USED_BY
from knowledge_proxy.sources.lightrag.config import LightRagConfig
```

Alt:
```python
def test_the_shipped_lock_pins_the_three_operations():
    lock = load_lock(LOCK_PATH)
    assert lock is not None
    assert sorted(lock["tools"]) == ["POST /documents/paginated", "POST /query", "POST /query/data"]
    assert lock["server_version"] == "0344"
```
Neu:
```python
def test_the_shipped_lock_pins_the_three_operations():
    lock = load_lock(LOCK_PATH)
    assert lock is not None
    assert sorted(lock["tools"]) == sorted(USED_BY) == ["POST /documents/paginated", "POST /query", "POST /query/data"]
    assert isinstance(lock["server_version"], str) and lock["server_version"]  # any version: accept may change it
```

In `tests/sources/wiki/test_repo.py` (git loggt bis zu 300 Zeichen stderr; der Test prüfte nur den `GitError`-Text):

Alt:
```python
async def test_token_arrives_as_basic_header_and_no_credential_helper_runs(http_401, tmp_path):
    url, seen = http_401
```
Neu:
```python
async def test_token_arrives_as_basic_header_and_no_credential_helper_runs(http_401, tmp_path, caplog):
    url, seen = http_401
```

Alt:
```python
    assert str(exc.value) == "git ls-remote failed (exit 128)"
    assert seen[0] == ("/tc/facts.git/info/refs?service=git-upload-pack", BASIC)
    assert not marker.exists()
```
Neu:
```python
    assert str(exc.value) == "git ls-remote failed (exit 128)"
    assert seen[0] == ("/tc/facts.git/info/refs?service=git-upload-pack", BASIC)
    assert not marker.exists()
    assert "ls-remote failed" in caplog.text  # git's stderr is logged ...
    assert TOKEN not in caplog.text and BASIC.split()[1] not in caplog.text  # ... never the token or the header
```

- [ ] **Step 2: Grün prüfen und die Mutation probieren**

Run: `rtk proxy uv run pytest -q tests/core/test_drift.py tests/sources/hindsight/test_source.py tests/sources/lightrag/test_source.py tests/sources/wiki/test_repo.py`
Expected: PASS, `81 passed`.

Mutationsprobe (nicht committen): in `src/knowledge_proxy/core/drift.py`, `DriftWatch.start`, `asyncio.create_task(self._loop())` durch `asyncio.create_task(asyncio.sleep(3600))` ersetzen, dann
`rtk proxy uv run pytest -q tests/core/test_drift.py` → `2 failed` (`test_watch_checks_at_start_and_stops`, `test_watch_keeps_running_without_an_upstream_and_stops`); die Änderung mit dem Edit-Tool zurücknehmen und den Lauf grün wiederholen (`30 passed`).

Run: `rtk proxy uv run pytest -q`
Expected: PASS, `633 passed`.

- [ ] **Step 3: Commit**

```bash
/usr/bin/git add tests/core/test_drift.py tests/sources/hindsight/test_source.py tests/sources/lightrag/test_source.py tests/sources/wiki/test_repo.py
/usr/bin/git commit -m "test: drift loop runs at start, shipped locks guarded without a version pin, git header never in the log"
```

---

### Task 4: Beispiel-Config gibt jeder Quelle einen Leser; README (T5, D1, D2)

**Files:**
- Modify: `config.example.toml`, `README.md`
- Test: `tests/test_example_config.py`

**Interfaces:**
- Consumes: `config.example.toml` (Clients `hermes`, `laptop`, `desktop`; Quellen `hindsight`, `facts_wiki`, `stories`).
- Produces: `laptop` und `desktop` tragen `stories:read`; der Test prüft, dass jede Quelle der Beispiel-Config einen Client mit `<name>:read` hat.

- [ ] **Step 1: Den fehlschlagenden Test schreiben**

In `tests/test_example_config.py`:

Alt:
```python
    assert all(c["scopes"] for c in raw["clients"].values())
```
Neu:
```python
    assert all(c["scopes"] for c in raw["clients"].values())
    readers = {scope for c in raw["clients"].values() for scope in c["scopes"]}
    assert {f"{name}:read" for name in raw["sources"]} <= readers  # no example source without a client
```

- [ ] **Step 2: Rot prüfen**

Run: `rtk proxy uv run pytest -q tests/test_example_config.py`
Expected: FAIL, `1 failed` (`stories:read` hat kein Client).

- [ ] **Step 3: Config und README**

In `config.example.toml`:

Alt:
```toml
[clients.laptop]
token_sha256 = "replace-with-the-hash-from-kp-token-new"
scopes = ["hindsight:read", "facts_wiki:read"]
# With a write mode in [sources.facts_wiki] (and the agent wiki below):
# scopes = ["hindsight:read", "facts_wiki:read", "facts_wiki:write", "agent_wiki:read", "agent_wiki:write"]
```
Neu:
```toml
[clients.laptop]
token_sha256 = "replace-with-the-hash-from-kp-token-new"
scopes = ["hindsight:read", "facts_wiki:read", "stories:read"]
# With a write mode in [sources.facts_wiki] (and the agent wiki below):
# scopes = ["hindsight:read", "facts_wiki:read", "facts_wiki:write", "agent_wiki:read", "agent_wiki:write", "stories:read"]
```

Alt:
```toml
[clients.desktop]
token_sha256 = "replace-with-the-hash-from-kp-token-new"
scopes = ["hindsight:read", "facts_wiki:read"]
```
Neu:
```toml
[clients.desktop]
token_sha256 = "replace-with-the-hash-from-kp-token-new"
scopes = ["hindsight:read", "facts_wiki:read", "stories:read"]
```

In `README.md` (Einleitung: `check` fehlte seit Plan 5):

Alt:
```markdown
v1 sources: Hindsight (`explore`, `recall`, `reflect`) and git wikis (`search`, `read`, `list`; hybrid
```
Neu:
```markdown
v1 sources: Hindsight (`explore`, `recall`, `reflect`) and git wikis (`search`, `read`, `list`, `check`; hybrid
```

In `README.md`, Abschnitt „Development“ (wer LightRAG nicht betreibt, muss jetzt auch den Scope löschen, sonst startet der Server nicht):

Alt:
```markdown
`[sources.stories]` is the LightRAG example: delete it (or comment it out) unless you run LightRAG; otherwise set `url`
```
Neu:
```markdown
`[sources.stories]` is the LightRAG example: delete it (or comment it out) together with the `stories:read` scopes unless you run LightRAG (an unknown scope stops the server); otherwise set `url`
```

- [ ] **Step 4: Grün prüfen**

Run: `rtk proxy uv run pytest -q tests/test_example_config.py`
Expected: PASS, `1 passed`.

Run: `rtk proxy uv run pytest -q`
Expected: PASS, `633 passed`.

- [ ] **Step 5: Commit**

```bash
/usr/bin/git add config.example.toml README.md tests/test_example_config.py
/usr/bin/git commit -m "docs: example config gives every source a reader (stories:read); README lists the wiki check"
```

---

### Task 5: Gemeinsame Helfer im Core (Paket 3)

**Files:**
- Modify: `src/knowledge_proxy/core/source.py`, `src/knowledge_proxy/core/config.py`, `src/knowledge_proxy/sources/hindsight/__init__.py`, `src/knowledge_proxy/sources/hindsight/upstream.py`, `src/knowledge_proxy/sources/lightrag/__init__.py`, `src/knowledge_proxy/sources/lightrag/upstream.py`, `src/knowledge_proxy/sources/lightrag/capabilities.py`, `src/knowledge_proxy/sources/wiki/__init__.py`, `src/knowledge_proxy/cli.py`, `src/knowledge_proxy/interfaces/mcp/server.py`, `docs/extending.md`, `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md` (§4)
- Create: `tests/core/test_source.py`
- Test: `tests/core/test_config.py`, `tests/sources/hindsight/test_upstream.py`

**Interfaces:**
- Consumes: `resolve_secret(section, key, env=None) -> str`, `ConfigError`, `StrictModel`, `_table` (`core/config.py`); `_http_client` aus Task 2 (bleibt).
- Produces:
  - `core.source.elapsed_ms(started: float) -> int`
  - `core.source.describe(exc: BaseException) -> str` (`"Type: message"`, ohne Meldung nur `"Type"`)
  - `core.source.one_line(text: object, limit: int = 300) -> str` (ersetzt `_short` und `MAX_ERROR` in beiden Upstream-Modulen)
  - `core.config.parse_section(model: type[StrictModel], section: Any, where: str) -> Any` (bisher `_model`)
  - `core.config.section_secret(section: Mapping[str, Any], key: str, where: str) -> str`

Ein Umbau ohne Verhaltensänderung: Die bestehenden Tests auf Smoke-Details, `ConfigError`-Texte und Log-Zeilen bleiben unverändert grün.

- [ ] **Step 1: Die fehlschlagenden Tests schreiben**

`tests/core/test_source.py` (neu):

```python
import time

from knowledge_proxy.core.source import describe, elapsed_ms, one_line


def test_elapsed_ms_counts_from_a_perf_counter_value():
    assert 1500 <= elapsed_ms(time.perf_counter() - 1.5) < 2500


def test_describe_names_the_type_and_the_message_if_there_is_one():
    assert describe(ValueError("bad url")) == "ValueError: bad url"
    assert describe(TimeoutError()) == "TimeoutError"


def test_one_line_flattens_and_caps_any_value():
    assert one_line("a\n  b\tc") == "a b c"
    assert one_line({"detail": "x"}) == "{'detail': 'x'}"
    capped = one_line("x" * 1000)
    assert len(capped) == 300 and capped.endswith("…")
    assert one_line("abcdef", limit=4) == "abc…"
```

In `tests/core/test_config.py`:

Alt:
```python
from knowledge_proxy.core.config import ConfigError, load_config, parse_duration, resolve_secret
```
Neu:
```python
from knowledge_proxy.core.config import (
    ConfigError,
    ServerConfig,
    load_config,
    parse_duration,
    parse_section,
    resolve_secret,
    section_secret,
)
```

Ans Ende der Datei anhängen (zwei Leerzeilen davor):
```python
def test_parse_section_errors_start_with_the_section():
    assert parse_section(ServerConfig, {"port": 8080}, "[server]").port == 8080
    with pytest.raises(ConfigError) as exc:
        parse_section(ServerConfig, {"port": 0}, "[server]")
    assert str(exc.value).startswith("[server]: ")


def test_section_secret_errors_start_with_the_section(monkeypatch):
    monkeypatch.setenv("KP_TEST_SECTION_TOKEN", "s3cret")
    monkeypatch.delenv("KP_TEST_SECTION_UNSET", raising=False)
    assert section_secret({"token_env": "KP_TEST_SECTION_TOKEN"}, "token", "source 'x'") == "s3cret"
    with pytest.raises(ConfigError) as exc:
        section_secret({"token_env": "KP_TEST_SECTION_UNSET"}, "token", "source 'x'")
    assert str(exc.value) == "source 'x': environment variable KP_TEST_SECTION_UNSET (from 'token_env') is unset or empty"
```

In `tests/sources/hindsight/test_upstream.py` (der `_short`-Test wandert als `test_one_line_flattens_and_caps_any_value` in den Core):

Alt:
```python
from knowledge_proxy.sources.hindsight.upstream import MAX_ERROR, HindsightUpstream, _http_client, _payload, _short
```
Neu:
```python
from knowledge_proxy.sources.hindsight.upstream import HindsightUpstream, _http_client, _payload
```

Alt (wird ersatzlos gestrichen, samt der zwei Leerzeilen danach):
```python
def test_short_flattens_and_caps():
    assert _short("a\n  b") == "a b"
    capped = _short("x" * 1000)
    assert len(capped) == MAX_ERROR
    assert capped.endswith("…")


```

- [ ] **Step 2: Rot prüfen**

Run: `rtk proxy uv run pytest -q tests/core/test_source.py tests/core/test_config.py`
Expected: FAIL, `2 errors` beim Sammeln: `ImportError: cannot import name 'describe' from 'knowledge_proxy.core.source'` und `ImportError: cannot import name 'parse_section' from 'knowledge_proxy.core.config'`.

- [ ] **Step 3: Die Helfer im Core**

In `src/knowledge_proxy/core/source.py`:

Alt:
```python
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.envelope import Trust


class SourceError(Exception):
    """A source failed in an expected way (upstream down, upstream error). Shown to the client."""
```
Neu:
```python
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.envelope import Trust


class SourceError(Exception):
    """A source failed in an expected way (upstream down, upstream error). Shown to the client."""


def elapsed_ms(started: float) -> int:
    """Milliseconds since `started`, a `time.perf_counter()` value (smoke latency, call log)."""
    return int((time.perf_counter() - started) * 1000)


def describe(exc: BaseException) -> str:
    """An exception for `kp smoke` and CLI output: `Type: message`, the bare type without a message."""
    return f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__


def one_line(text: object, limit: int = 300) -> str:
    """Upstream text for the log, never for a client (it may hold internals): one line, at most `limit` chars."""
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"
```

In `src/knowledge_proxy/core/config.py`:

Alt:
```python
def _model(model: type[StrictModel], section: Any, where: str) -> Any:
    try:
        return model.model_validate(_table(section, where))
    except ValidationError as exc:
        raise ConfigError(f"{where}: {exc}") from None
```
Neu:
```python
def parse_section(model: type[StrictModel], section: Any, where: str) -> Any:
    """A config section as its model; errors start with `where` ("[server]", "source 'stories'")."""
    try:
        return model.model_validate(_table(section, where))
    except ValidationError as exc:
        raise ConfigError(f"{where}: {exc}") from None
```

Alt:
```python
    server = _model(ServerConfig, raw.get("server", {}), "[server]")
```
Neu:
```python
    server = parse_section(ServerConfig, raw.get("server", {}), "[server]")
```

Alt:
```python
        clients[name] = _model(ClientConfig, section, f"client {name!r}")
```
Neu:
```python
        clients[name] = parse_section(ClientConfig, section, f"client {name!r}")
```

Alt:
```python
    if not value.strip():
        raise ConfigError(f"{key}_file {file_name} is empty")
    return _printable(value.strip(), f"{key}_file {file_name}")
```
Neu:
```python
    if not value.strip():
        raise ConfigError(f"{key}_file {file_name} is empty")
    return _printable(value.strip(), f"{key}_file {file_name}")


def section_secret(section: Mapping[str, Any], key: str, where: str) -> str:
    """`resolve_secret` for a config section; errors start with `where`, like those of `parse_section`."""
    try:
        return resolve_secret(section, key)
    except ConfigError as exc:
        raise ConfigError(f"{where}: {exc}") from None
```

Run: `rtk proxy uv run pytest -q tests/core`
Expected: PASS, `111 passed`.

- [ ] **Step 4: Die Quellen auf die Helfer umstellen**

`src/knowledge_proxy/sources/hindsight/__init__.py` vollständig ersetzen:

```python
"""Hindsight (vectorize-io/hindsight) as a read-only memory source."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.config import AppConfig, parse_section, section_secret
from knowledge_proxy.core.drift import Contract, DriftWatch, smoke_warnings
from knowledge_proxy.core.source import SmokeResult, describe, elapsed_ms
from knowledge_proxy.sources.hindsight.capabilities import USED_BY, HindsightTools
from knowledge_proxy.sources.hindsight.config import HindsightConfig
from knowledge_proxy.sources.hindsight.upstream import HindsightUpstream

LOCK_PATH = Path(__file__).with_name("contract.lock.json")


class HindsightSource:
    lock_path: Path = LOCK_PATH

    def __init__(self, name: str, config: HindsightConfig, upstream: HindsightUpstream):
        self.name = name
        self.config = config
        self.upstream = upstream
        self.trust = config.trust
        self.purpose = config.purpose
        self.used_by = {up: [f"{name}_{suffix}" for suffix in tools] for up, tools in USED_BY.items()}
        self.drift = DriftWatch(self, config.drift_check_interval)
        self._tools = HindsightTools(name, config, upstream, self.drift.notices)

    def capabilities(self) -> list[Capability]:
        return self._tools.capabilities()

    async def contract(self) -> Contract:
        return await self.upstream.contract()

    async def start(self) -> None:
        self.drift.start()

    async def stop(self) -> None:
        await self.drift.stop()

    async def smoke(self) -> SmokeResult:
        started = time.perf_counter()
        try:
            report = await self.drift.current()
            if report.missing:
                detail = f"upstream tools missing: {sorted(report.missing)}"
                return SmokeResult(self.name, False, detail, elapsed_ms(started))
            items = await self._tools._recall(self.config.smoke_query, "low")
        except Exception as exc:
            return SmokeResult(self.name, False, describe(exc), elapsed_ms(started))
        warnings = smoke_warnings(self.name, report)
        return SmokeResult(self.name, True, f"recall ok ({len(items)} results)", elapsed_ms(started), warnings)


def build(name: str, section: dict[str, Any], app: AppConfig) -> HindsightSource:
    where = f"source {name!r}"
    config = parse_section(HindsightConfig, section, where)
    token = section_secret(section, "token", where)
    return HindsightSource(name, config, HindsightUpstream(config.url, token, config.timeout))
```

In `src/knowledge_proxy/sources/hindsight/upstream.py`:

Alt:
```python
from knowledge_proxy.core.drift import Contract
from knowledge_proxy.core.source import SourceError

log = logging.getLogger(__name__)

MAX_ERROR = 300


def _short(text: str) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= MAX_ERROR else text[: MAX_ERROR - 1] + "…"


def _http_client(
```
Neu:
```python
from knowledge_proxy.core.drift import Contract
from knowledge_proxy.core.source import SourceError, one_line

log = logging.getLogger(__name__)


def _http_client(
```
und im selben Modul die drei Aufrufe `_short(` durch `one_line(` ersetzen (in `call` zweimal, in `_payload` einmal):

Alt: `            text = _short(_text(result))` → Neu: `            text = one_line(_text(result))`
Alt: `            log.warning("hindsight %s reported an error: %s", tool, _short(payload["error"]))` → Neu: `            log.warning("hindsight %s reported an error: %s", tool, one_line(payload["error"]))`
Alt: `            log.warning("hindsight returned non-JSON text: %s", _short(data))` → Neu: `            log.warning("hindsight returned non-JSON text: %s", one_line(data))`

In `src/knowledge_proxy/sources/lightrag/upstream.py`:

Alt:
```python
from knowledge_proxy.core.drift import Contract
from knowledge_proxy.core.source import SourceError

log = logging.getLogger(__name__)

MAX_ERROR = 300
REF = "#/components/schemas/"


def _short(text: str) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= MAX_ERROR else text[: MAX_ERROR - 1] + "…"


class LightRagUpstream:
```
Neu:
```python
from knowledge_proxy.core.drift import Contract
from knowledge_proxy.core.source import SourceError, one_line

log = logging.getLogger(__name__)

REF = "#/components/schemas/"


class LightRagUpstream:
```
und in `request` die drei Aufrufe `_short(response.text)` durch `one_line(response.text)` ersetzen (zwei nach HTTP-Status, einer nach `response.json()`).

In `src/knowledge_proxy/sources/lightrag/capabilities.py`:

Alt:
```python
from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.lightrag.config import LightRagConfig
from knowledge_proxy.sources.lightrag.upstream import LightRagUpstream, _short
```
Neu:
```python
from knowledge_proxy.core.source import SourceError, one_line
from knowledge_proxy.sources.lightrag.config import LightRagConfig
from knowledge_proxy.sources.lightrag.upstream import LightRagUpstream
```

Alt: `            log.warning("lightrag search reported a failure: %s", _short(data.get("message")))` → Neu: `            log.warning("lightrag search reported a failure: %s", one_line(data.get("message")))`
Alt: `            log.warning("lightrag documents returned no document list: %s", _short(data))` → Neu: `            log.warning("lightrag documents returned no document list: %s", one_line(data))`

In `src/knowledge_proxy/sources/lightrag/__init__.py`:

Alt:
```python
import time
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.config import AppConfig, ConfigError, resolve_secret
from knowledge_proxy.core.drift import Contract, DriftWatch, smoke_warnings
from knowledge_proxy.core.envelope import Envelope
from knowledge_proxy.core.source import SmokeResult
from knowledge_proxy.sources.lightrag.capabilities import USED_BY, LightRagTools
from knowledge_proxy.sources.lightrag.config import LightRagConfig
from knowledge_proxy.sources.lightrag.upstream import LightRagUpstream

LOCK_PATH = Path(__file__).with_name("contract.lock.json")
MAX_LISTED = 5  # failed documents named in a smoke warning


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


class LightRagSource:
```
Neu:
```python
import time
from pathlib import Path
from typing import Any

from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.config import AppConfig, parse_section, section_secret
from knowledge_proxy.core.drift import Contract, DriftWatch, smoke_warnings
from knowledge_proxy.core.envelope import Envelope
from knowledge_proxy.core.source import SmokeResult, describe, elapsed_ms
from knowledge_proxy.sources.lightrag.capabilities import USED_BY, LightRagTools
from knowledge_proxy.sources.lightrag.config import LightRagConfig
from knowledge_proxy.sources.lightrag.upstream import LightRagUpstream

LOCK_PATH = Path(__file__).with_name("contract.lock.json")
MAX_LISTED = 5  # failed documents named in a smoke warning


class LightRagSource:
```

Alt:
```python
                detail = f"upstream operations missing: {sorted(report.missing)}"
                return SmokeResult(self.name, False, detail, _ms(started))
            documents = await self._tools.documents()
            found = await self._tools.search(self.config.smoke_query, "naive")
            ignored = self.config.workspace is not None and await self._same_as_default(documents)
        except Exception as exc:
            reason = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
            return SmokeResult(self.name, False, reason, _ms(started))
```
Neu:
```python
                detail = f"upstream operations missing: {sorted(report.missing)}"
                return SmokeResult(self.name, False, detail, elapsed_ms(started))
            documents = await self._tools.documents()
            found = await self._tools.search(self.config.smoke_query, "naive")
            ignored = self.config.workspace is not None and await self._same_as_default(documents)
        except Exception as exc:
            return SmokeResult(self.name, False, describe(exc), elapsed_ms(started))
```

Alt:
```python
        detail = f"{len(documents.items)} documents, search ok ({len(found.items)} results)"
        return SmokeResult(self.name, True, detail, _ms(started), warnings)
```
Neu:
```python
        detail = f"{len(documents.items)} documents, search ok ({len(found.items)} results)"
        return SmokeResult(self.name, True, detail, elapsed_ms(started), warnings)
```

Alt:
```python
def build(name: str, section: dict[str, Any], app: AppConfig) -> LightRagSource:
    try:
        config = LightRagConfig(**section)
    except ValidationError as exc:
        raise ConfigError(f"source {name!r}: {exc}") from None
    token = None
    if config.token_env or config.token_file:
        try:
            token = resolve_secret(section, "token")
        except ConfigError as exc:
            raise ConfigError(f"source {name!r}: {exc}") from None
    return LightRagSource(name, config, LightRagUpstream(config.url, token, config.workspace))
```
Neu:
```python
def build(name: str, section: dict[str, Any], app: AppConfig) -> LightRagSource:
    where = f"source {name!r}"
    config = parse_section(LightRagConfig, section, where)
    token = section_secret(section, "token", where) if config.token_env or config.token_file else None  # optional
    return LightRagSource(name, config, LightRagUpstream(config.url, token, config.workspace))
```

In `src/knowledge_proxy/sources/wiki/__init__.py`:

Alt:
```python
from typing import Any

from pydantic import ValidationError

from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.config import AppConfig, ConfigError, resolve_secret
from knowledge_proxy.core.source import SmokeResult, SourceError
```
Neu:
```python
from typing import Any

from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.config import AppConfig, parse_section, section_secret
from knowledge_proxy.core.source import SmokeResult, SourceError, describe, elapsed_ms
```

Alt:
```python
MIN_FILL_INTERVAL = 60.0


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


class WikiSource:
```
Neu:
```python
MIN_FILL_INTERVAL = 60.0


class WikiSource:
```

Alt:
```python
        except Exception as exc:
            reason = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
            if self.mirror.error:
                reason += f" ({self.mirror.error})"
            return SmokeResult(self.name, False, reason, _ms(started))
```
Neu:
```python
        except Exception as exc:
            reason = describe(exc)
            if self.mirror.error:
                reason += f" ({self.mirror.error})"
            return SmokeResult(self.name, False, reason, elapsed_ms(started))
```

Alt: `                return SmokeResult(self.name, False, "forge: " + "; ".join(errors), _ms(started), warnings)` → Neu: `                return SmokeResult(self.name, False, "forge: " + "; ".join(errors), elapsed_ms(started), warnings)`
Alt: `        return SmokeResult(self.name, True, detail, _ms(started), warnings)` → Neu: `        return SmokeResult(self.name, True, detail, elapsed_ms(started), warnings)`

Alt:
```python
def build(name: str, section: dict[str, Any], app: AppConfig) -> WikiSource:
    try:
        config = WikiConfig(**section)
    except ValidationError as exc:
        raise ConfigError(f"source {name!r}: {exc}") from None
    try:
        semantic_config = SemanticConfig(**app.semantic) if app.semantic is not None else None
    except ValidationError as exc:
        raise ConfigError(f"[semantic]: {exc}") from None
    rerank_token = None
    if semantic_config is not None and (semantic_config.rerank_token_env or semantic_config.rerank_token_file):
        try:
            rerank_token = resolve_secret(app.semantic, "rerank_token")
        except ConfigError as exc:
            raise ConfigError(f"[semantic]: {exc}") from None
    token = None
    if config.token_env or config.token_file:
        try:
            token = resolve_secret(section, "token")
        except ConfigError as exc:
            raise ConfigError(f"source {name!r}: {exc}") from None
    data = app.data_dir.absolute()
```
Neu:
```python
def build(name: str, section: dict[str, Any], app: AppConfig) -> WikiSource:
    where = f"source {name!r}"
    config = parse_section(WikiConfig, section, where)
    semantic_config = parse_section(SemanticConfig, app.semantic, "[semantic]") if app.semantic is not None else None
    rerank_token = None
    if semantic_config is not None and (semantic_config.rerank_token_env or semantic_config.rerank_token_file):
        rerank_token = section_secret(app.semantic, "rerank_token", "[semantic]")
    token = section_secret(section, "token", where) if config.token_env or config.token_file else None  # optional
    data = app.data_dir.absolute()
```

`import time` bleibt in allen drei Quellen (`smoke()` misst mit `time.perf_counter()`), ebenso in `server.py`.

- [ ] **Step 5: CLI und Server**

In `src/knowledge_proxy/cli.py`:

Alt:
```python
from knowledge_proxy.core.source import SmokeResult, Source
```
Neu:
```python
from knowledge_proxy.core.source import SmokeResult, Source, describe
```

Alt:
```python
            result = SmokeResult(source.name, False, f"smoke raised {type(exc).__name__}: {exc}")
```
Neu:
```python
            result = SmokeResult(source.name, False, f"smoke raised {describe(exc)}")
```

Alt:
```python
    except Exception as exc:
        reason = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
        print(f"cannot read the upstream contract of {name!r}: {reason}", file=sys.stderr)
```
Neu:
```python
    except Exception as exc:
        print(f"cannot read the upstream contract of {name!r}: {describe(exc)}", file=sys.stderr)
```

In `src/knowledge_proxy/interfaces/mcp/server.py`:

Alt:
```python
from knowledge_proxy.core.source import Source, SourceError
```
Neu:
```python
from knowledge_proxy.core.source import Source, SourceError, elapsed_ms
```

Alt:
```python
def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _shorten(value: object) -> object:
```
Neu:
```python
def _shorten(value: object) -> object:
```

und in `CallLogMiddleware` die drei `ms=_ms(started)` durch `ms=elapsed_ms(started)` ersetzen (bei `cancelled`/`error`, bei `pending`, bei `ok`).

Prüfen, dass nichts übrig ist:

Run: `/usr/bin/grep -rn "_short\|MAX_ERROR\|def _ms\|_ms(started)\|type(exc).__name__}: {exc}" src`
Expected: keine Ausgabe (Exit 1).

- [ ] **Step 6: Grün prüfen**

Run: `rtk proxy uv run pytest -q tests/core tests/sources tests/test_cli.py`
Expected: PASS (keine Fehlschläge; die bestehenden Tests auf Smoke-Details und `ConfigError`-Texte laufen unverändert).

Run: `rtk proxy uv run pytest -q`
Expected: PASS, `637 passed`.

- [ ] **Step 7: `docs/extending.md` und Spec §4**

In `docs/extending.md`:

Alt:
```markdown
   - `config.py`: a `StrictModel` for the `[sources.<name>]` section (`type: Literal["<type>"]`,
     `purpose: str`, `trust: Trust`, secret references as `<key>_env` / `<key>_file`). Declare both
     secret fields (`StrictModel` forbids extras) and read them with `core.config.resolve_secret`.
```
Neu:
```markdown
   - `config.py`: a `StrictModel` for the `[sources.<name>]` section (`type: Literal["<type>"]`,
     `purpose: str`, `trust: Trust`, secret references as `<key>_env` / `<key>_file`). Declare both
     secret fields (`StrictModel` forbids extras). In `build`, `core.config.parse_section` validates the
     section and `core.config.section_secret` reads a secret; both name the source in their errors.
```

Alt:
```markdown
   - Capabilities return `core.envelope.Envelope`; expected failures raise `SourceError`.
```
Neu:
```markdown
   - Capabilities return `core.envelope.Envelope`; expected failures raise `SourceError`.
   - `core.source` has the small shared helpers: `elapsed_ms` (smoke latency), `describe` (an exception
     as `Type: message` for the smoke detail) and `one_line` (upstream text for the log, never for clients).
```

In `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md` (§4, Struktur):

Alt:
```
    source.py               SourceError, SmokeResult, Source-Protocol
```
Neu:
```
    source.py               SourceError, SmokeResult, Source-Protocol; Helfer elapsed_ms, describe, one_line
```

Alt:
```
    config.py               TOML + Env laden; Quell-Sektionen validiert die Quelle selbst
```
Neu:
```
    config.py               TOML + Env laden; Quell-Sektionen validiert die Quelle selbst (parse_section,
                            section_secret)
```

- [ ] **Step 8: Commit**

```bash
/usr/bin/git add src/knowledge_proxy tests/core/test_source.py tests/core/test_config.py tests/sources/hindsight/test_upstream.py docs/extending.md docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md
/usr/bin/git commit -m "refactor: shared core helpers (elapsed_ms, describe, one_line, parse_section, section_secret) replace copies in the sources"
```

---

### Task 6: Spec, Übergabe und Plan dem Code nachziehen

**Files:**
- Modify: `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md` (Status), `docs/superpowers/plans/2026-10-05-plan-1-handoff.md`, dieser Plan

- [ ] **Step 1: Spec-Status**

Alt:
```markdown
Die Quelle LightRAG (§8a, Plan 6) ist umgesetzt und mit dem Code abgeglichen (2026-10-13); die Inbetriebnahme (Plan 6, Task 6) macht der User.
```
Neu:
```markdown
Die Quelle LightRAG (§8a, Plan 6) ist umgesetzt und mit dem Code abgeglichen (2026-10-13); die Inbetriebnahme (Plan 6, Task 6) macht der User.
Plan 7 (Härtung nach dem Projekt-Review vom 2026-10-13: Wiki-Suche §9.3, Hindsight-Client §8, Core-Helfer §4) ist umgesetzt (<Datum>).
```

- [ ] **Step 2: Übergabe**

In `docs/superpowers/plans/2026-10-05-plan-1-handoff.md`:
- Plan 7 in die Liste der Pläne oben aufnehmen (`2026-10-13-plan-7-hardening.md`).
- Einen Abschnitt „Stand Plan 7“ vor „Stand Plan 6“ anlegen: Anlass (Projekt-Review 2026-10-13, drei Reviewer; Urteil: Code dem Zweck angemessen, kein kritischer Sicherheitsfund, ein wichtiger Fund I-1), was umgesetzt ist (Paket 1 und 3, je ein Satz), Suite-Zahl und Laufzeit, Review-Funde der Umsetzung, und was bewusst offen bleibt (die Liste „Bewusst nicht im Plan“ dieses Plans, gekürzt; die Doku-Diät als offene Entscheidung des Users; `pytest-xdist`: Entscheidung nein).
- In „Stand Plan 6“, „Beschlüsse während der Umsetzung“: der Satz zu `_ms`, Smoke-Fehlergrund und Fehlerumschlag in `build` („stehen in beiden Quellen doppelt …“) bekommt den Nachsatz „; seit Plan 7 gemeinsame Helfer im Core“.
- In „Stand Plan 6“, „Bewusst offen“: die durch Plan 7 erledigten Punkte streichen (Start/Stop-Tests ohne Schleifendurchlauf; `_short` ohne eigenen Test; Lock-Test pinnt `server_version == '0344'`; `desktop` braucht `stories:read` in der Beispiel-Config) und dahinter „(erledigt in Plan 7)“ vermerken.
- „Nächste Schritte“: Reihenfolge unverändert (Task 6 von Plan 6 durch den User, dann Etappe 2b), dazu der Hinweis, dass Plan 7 gemergt ist (sobald er es ist).

- [ ] **Step 3: Dieser Plan**

Am Anfang die Zeile „> **Umgesetzt <Datum>:** Was der Code anders macht als der Plan-Text, steht am Ende unter „Abweichungen nach Review“.“ und am Ende den Abschnitt „Abweichungen nach Review“ (jede Abweichung mit Grund und Commit; „keine“, wenn es keine gibt).

- [ ] **Step 4: Prüfen und Commit**

Run: `rtk proxy uv run pytest -q`
Expected: PASS (637 plus die Tests aus Review-Fixes).

```bash
/usr/bin/git add docs/superpowers
/usr/bin/git commit -m "docs: plan 7 in spec status, handoff and plan deviations"
```

---

## Abweichungen nach Review (Umsetzung 2026-10-13)

Umgesetzt auf `claude/xenodochial-mcnulty-3b9495` (Worktree, Basis `main` = `c6edd61`, 628 passed) wie unter „Arbeitsweise“:
Implementer Sonnet; pro Task Spec-Review Sonnet und Code-Review parallel (Opus für Task 1, 2 und 5, Sonnet für Task 3 und 4).
Alle Reviews: Spec bestanden, Code „Approved“, kein Critical und kein Important, also keine Fix-Runden. Der Code im Branch
ist maßgeblich, nicht der Plan-Text oben; Spec und READMEs folgen dem Code.

**Testzahlen:** Task 1 630, Task 2 632, Task 3 633, Task 4 633, Task 5 637, jeweils wie geplant; Review-Fixes gab es nicht,
also keinen weiteren Test: **637 passed** (40,3 s; vorher 628 passed, 41,9 s).

**Abweichungen vom Plan-Text:**
1. **Zusätzlicher Commit `3d67d18`** (Task 4): Das Quellen-README der Wiki (`src/knowledge_proxy/sources/wiki/README.md`,
   Abschnitt „Search“) beschrieb die Query noch ohne die Kürzung und nennt sie jetzt („each cut to 64 characters“). Grund:
   Der Spec-Review von Task 1 fand die Datei; sie stand in keiner Dateiliste des Plans. Die Änderung ist ein eigener Commit
   im Rahmen von Task 4 (Doku).
2. **Task 5, Schritt 5, Prüfbefehl** (Commit `77bdff6`, kein Code): Das `grep` kann nicht „keine Ausgabe“ liefern. `_short`
   trifft `_shorten` in `interfaces/mcp/server.py` (ein anderer Helfer, er bleibt), `_ms(started)` trifft jedes
   `elapsed_ms(started)`, und das Muster `type(exc).__name__}: {exc}` trifft den Rumpf von `describe` selbst. Geprüft wurde
   mit einem engeren Muster: Es ist keine Kopie übrig.
3. **„Verifizierte Fakten“, der Satz „Task 5 ändert keinen sichtbaren Text“ gilt mit einer Ausnahme** (Commit `77bdff6`):
   `kp smoke` druckt für eine Quelle, deren `smoke()` eine Exception ohne Meldung wirft, jetzt „smoke raised X“ statt
   „smoke raised X: “ (`describe` in `cli.py`). Bewusst so gelassen: Der Pfad greift nur, wenn eine Quelle gegen die Regel
   „`smoke()` wirft nie“ verstößt, und kein Test prüft die Zeile. Alle anderen Texte (Smoke-Details, `ConfigError`, Logs)
   sind zeichengleich.
4. **Fix-Welle nach dem Abschluss-Review** (Opus, „mit Korrekturen“; Commit `a0d376d`): `parse_section` ist generisch
   (`def parse_section[M: StrictModel](…) -> M` statt `-> Any`, `build` behält die typisierte Config), die
   Token-im-Log-Tests setzen `caplog` auf INFO (wie der Server loggt), Spec §9.3 nennt das lineare Wachstum des
   schlimmsten Falls der Suche (Messung des Reviews), Spec §8 und der Docstring von `_http_client` nennen alle
   Proxy-Variablen (`HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`). Grund: der Abschluss-Review des ganzen Branches.
