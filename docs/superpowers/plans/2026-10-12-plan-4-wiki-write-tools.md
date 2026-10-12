# knowledge-proxy Plan 4: Wiki-Write-Tools

> **Umgesetzt 2026-10-12:** Was der Code anders macht als der Plan-Text, steht am Ende unter „Abweichungen nach Review“.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Agents schreiben über den Proxy in Wikis: `pr_only` öffnet für jede Änderung einen Pull Request (Facts-Wiki, gemergt nur vom User), `direct_write` committet in ein Agenten-Wiki. Beides nur mit `mode` in der Quelle **und** Scope `<wiki>:write` beim Client, immer erst nach dem Validator.

**Architecture:** `sources/wiki/write.py` (`WikiWriter`) wendet ein Change-Set (`put`/`edit`/`move`/`delete`) in einem eigenen Schreib-Klon an (zweite `WikiMirror`-Instanz mit TTL 0, nie der Lese-Spiegel), committet lokal, prüft mit `validate_repo(changed_since=<origin>)` und pusht erst danach: einen neuen Branch plus PR über `forge.py` (`Forge`-Protocol, `ForgejoForge`) oder direkt auf den Branch. Die Client-Identität kommt als ContextVar `core.auth.CLIENT` aus dem Interface. Spec: `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md` §9.6 (dazu §6, §7, §9.2, §12, §13, §15, §16).

**Tech Stack:** Python 3.13, uv, FastMCP 4.0.11, pydantic, httpx2 (`MockTransport` in Tests), git, pytest. Keine neue Abhängigkeit, also kein `uv lock`.

**Voraussetzung:** Plan 3 ist umgesetzt (`main` = `3ee011a` plus die Spec- und Plan-Commits vom 2026-10-12). Unverändert genutzt werden: `sources.wiki.schema` (`validate_repo`, `load_schema`, `SCHEMA_FILE`, `ValidateError`, `Issue`), `sources.wiki.repo` (`Git`, `WikiMirror`, `GitError`, `CLONE_TIMEOUT`, `FETCH_TIMEOUT`, `RENAME_LOG_ARGS`, `parse_renames`, `auth_header`), `sources.wiki.pages.is_ignored` und die Test-Klasse `Remote` aus `tests/sources/wiki/conftest.py`.

**Umgebung (für jeden Task):** nur im Worktree arbeiten; git immer als `/usr/bin/git …` (der RTK-Hook schreibt `git` zu `rtk git` um, das blockt der Worktree-Schutz); echte pytest-Ausgabe mit `rtk proxy uv run pytest -q …`; ein Befehl pro Shell-Aufruf; Dateien mit dem Write-Tool. Commit-Trailer: der des eigenen Modells.

**Verifizierte Fakten (Prototyp auf einer Kopie von `main` mit 442 Tests; nach dem Plan-Review Task für Task rot/grün auf einer frischen Kopie nachgespielt, Ende 520 passed):**
- FastMCP 4.0.11 nimmt `changes: Annotated[list[Change], Field(min_length=1)]` mit einem Pydantic-Modell als Tool-Parameter; der Handler bekommt `Change`-Objekte, Validierungsfehler kommen lesbar an (`changes.0 Value error, op 'edit' takes path plus ['new', 'old'], got ['old']`). Wegen `from __future__ import annotations` muss `Change` in `capabilities.py` auf Modulebene importiert sein (FastMCP löst die Annotation gegen die Modul-Globals auf).
- Ein in `_as_tool` gesetztes `CLIENT` erreicht den Handler direkt und im Job (Abholschein): `asyncio.create_task` kopiert den Kontext.
- httpx2 mit `follow_redirects=False`: Ein 302 kommt zurück, `raise_for_status()` wirft; der Token erreicht den Redirect-Host nie (der Test zählt die Requests).
- `push origin HEAD:refs/heads/<branch>` ohne Force scheitert, wenn sich der Branch inzwischen bewegt hat; ein `pre-receive`-Hook im Bare-Repo steht im Test für die Branch Protection und wird auch bei `file://` ausgeführt.
- `WikiMirror.ensure()` mit TTL 0 macht bei jedem Aufruf `fetch` + `reset --hard refs/remotes/origin/<branch>`, auch direkt nach der Übernahme eines vorhandenen Klons. Untracked Reste eines abgebrochenen Laufs räumt erst `clean -fdx` weg.
- Ein Schreibvorgang kostet lokal ~280 ms (~13 git-Aufrufe à ~15 ms plus `validate_repo` ~40 ms). Die neuen Tests verlängern die Suite von ~24 s auf ~33 s, fast nur durch echtes git in ~20 Schreibvorgängen. Die Op-Fehler laufen deshalb als reine Dateisystem-Tests gegen `apply_changes`.
- Auf macOS (APFS, ohne Groß-/Kleinschreibung) schreibt `put("schema.md")` in `SCHEMA.md`, und git meldet den Pfad als `SCHEMA.md`. Deshalb prüft `_commit` die Pfade aus `git diff` noch einmal gegen die Ignore-Listen. Der Test dazu läuft nur auf einem solchen Dateisystem (im Linux-Container wird er übersprungen).
- Mutationsprobe auf `write.py`: 25 von 25 gezielt eingebauten Fehlern fallen in den Tests auf (u. a. Lock, Shield, `clean`, Force-Push, `base` samt `to`, beide Ignore-Listen, Schreibweise, `.gitignore`, Symlink auch als letztes Pfadstück, Größe, Steuerzeichen, Reihenfolge im PR-Text, „gelandeter“ Push, Markierung „not in your change“); dazu `invalidate` ohne Lock in `repo.py`.
- Die auskommentierten Beispiele in `config.example.toml` (Task 7) sind, wenn man die Kommentarzeichen entfernt, gültige `WikiConfig`s (`pr_only` und `direct_write`).

**Abweichungen von der Spec:** keine. Zwei Befunde des Prototyps sind schon in die Spec eingeflossen (§9.2: Autor und Committer über die Umgebung des Schreib-Runners statt `-c user.*`; §9.6: ohne `token_*` startet ein Schreibmodus nicht).

**Plan-Review (2026-10-12, Opus, mit Proben am Prototyp):** 12 Funde, geprüft gegen Spec und Code.
- **Übernommen, schon im Plan-Code:**
  1. Ignore-Globs ließen sich auf APFS über die Schreibweise umgehen (per Probe gepusht).
  2. Kein Test für einen Symlink als letztes Pfadstück.
  3. `invalidate()` ging verloren, während ein Lese-Sync lief: Es wartet jetzt auf den Lock des Spiegels.
  4. Die Beschreibung des Agents konnte im PR-Text die Herkunft fälschen: Sie steht jetzt zuletzt.
  5. NUL im Titel ergab einen maskierten Fehler: `_one_line` lehnt Steuerzeichen ab.
  6. `kp smoke` sieht die Rechte des Users, nicht den Token-Scope: Text in Meldung, README und Task 8.
  8. Ein Push, der trotz Fehler angekommen ist, gilt als gelungen.
  9. Seiten unter der `.gitignore` des Repos werden abgelehnt.
  10. Test für `base` gegen `to`.
  12. Eindeutiger Fake-Token im Forge-Test.
- **Teilweise (7):** Ein Server-Stopp mitten im Schreiben kann einen git-Lock hinterlassen. Nur die Fehlermeldung nennt das jetzt, Spec §16.19 ebenso. `stop()` wartet bewusst nicht, wie beim Lese-Spiegel (Übergabe, „bewusst offen“).
- **Nicht übernommen (11):** Der Abbruch-Test hängt an der Reihenfolge der Event-Loop. Diese Reihenfolge ist in asyncio garantiert (FIFO), und bei einer Abweichung scheitert der Test laut statt still.

**Bewusst nicht im Plan** (geprüft, Ertrag zu klein oder später): Ratenlimit, Baseline („nur neue Fehler blocken“), automatischer Retry bei bewegtem Branch, eigenes Schema-Tool, weitere Forges (GitHub, GitLab), `pytest-xdist` (neue Dev-Abhängigkeit, Entscheidung des Users).

**Arbeitsweise (aus der Übergabe):** pro Task Implementer (Sonnet) → Spec-Review (Haiku, mechanischer Diff gegen den Task-Text) → Code-Review (Opus für Task 1, 2, 4, 5 und 6: Identität, Token, Pfade, Symlinks, git, Shield; Sonnet für Task 3 und 7) → Fixes per `SendMessage` an denselben Implementer. Review-Funde als Folge-Commits; alles, was vom Plan-Text abweicht, kommt am Ende in den Abschnitt „Abweichungen nach Review“ (Task 9).

---

## Dateistruktur nach Plan 4

```
src/knowledge_proxy/
  core/auth.py                        + CLIENT (ContextVar mit dem Client-Namen des laufenden Aufrufs)
  interfaces/mcp/server.py            + CLIENT.set in _as_tool; _shorten kürzt lange Strings im Call-Log
  sources/wiki/
    forge.py                          neu: Forge-Protocol, ForgejoForge (open_pr, check), FORGES
    config.py                         + ForgeConfig; WikiConfig: mode, forge, max_changes, max_page_kb, Regeln
    write.py                          neu: Change, apply_changes (Task 4); WikiWriter, IDENTITY (Task 5)
    pages.py                          + page_path (aus capabilities.py verschoben, sonst Importzyklus)
    repo.py                           + Git(identity=…), WikiMirror.invalidate()
    capabilities.py                   + <name>_propose (pr_only) bzw. <name>_write (direct_write)
    __init__.py                       + Schreib-Klon, Forge, Forge-Prüfung in smoke()
    README.md                         + Abschnitt „Write tools“
tests/
  fakes.py                            + FakeForge
  interfaces/test_server.py           + Call-Log-Kürzung, Client im Handler
  interfaces/test_tickets.py          + Client im Job
  sources/wiki/conftest.py            + v2_remote (gültiges v2-Wiki mit Schema, ignoriertem skill/ und Symlink)
  sources/wiki/test_forge.py          neu
  sources/wiki/test_config.py         + Schreibmodi
  sources/wiki/test_write.py          neu
  sources/wiki/test_source.py         + Tools je Modus, Schreib-Klon, Forge im Smoke
README.md, config.example.toml        Write-Tools, Härtung (Task 7)
```

---

### Task 1: Client-Identität und gekürzte Call-Log-Argumente

**Files:**
- Modify: `src/knowledge_proxy/core/auth.py`
- Modify: `src/knowledge_proxy/interfaces/mcp/server.py`
- Test: `tests/interfaces/test_server.py`, `tests/interfaces/test_tickets.py`

Quellen kennen FastMCP nicht (§4). Damit ein Write-Tool Branch und Commit nach dem Client benennen kann, setzt das Interface eine ContextVar im Core, bevor es den Handler startet; ein Job (Abholschein) erbt sie, weil `asyncio.create_task` den Kontext kopiert. Dazu kürzt das Call-Log lange Strings in den Argumenten, denn Write-Tools tragen ganze Seiten (§12).

- [ ] **Step 1: Die fehlschlagenden Tests schreiben**

In `tests/interfaces/test_server.py` die Imports ändern:
```python
from knowledge_proxy.core.auth import CLIENT, ClientRegistry, hash_token
```
```python
from knowledge_proxy.core.envelope import Envelope, Item
```

und direkt nach `test_calls_are_logged` einfügen:
```python
async def test_long_arguments_are_shortened_in_the_call_log(log_path):
    mcp = server([FakeSource("alpha")], log_path)
    async with asgi_client(mcp, auth="tok-hermes") as client:
        result = await client.call_tool("alpha_echo", {"text": "x" * 500})
    assert result.structured_content["items"][0]["content"] == "x" * 500  # the handler gets everything
    entry = json.loads(log_path.read_text().splitlines()[-1])
    assert entry["args"] == {"text": "x" * 200 + "…(+300)"}


class WhoAmISource(FakeSource):
    def capabilities(self):
        async def whoami(text: str) -> Envelope:
            return Envelope(source=self.name, trust=self.trust, items=[Item(ref="who", content=str(CLIENT.get()))])

        return [Capability(f"{self.name}_whoami", "Names the caller.", f"{self.name}:read", whoami)]


async def test_handlers_see_the_calling_client(log_path):
    mcp = server([WhoAmISource("alpha")], log_path)
    for token, name in (("tok-hermes", "hermes"), ("tok-laptop", "laptop")):
        async with asgi_client(mcp, auth=token) as client:
            result = await client.call_tool("alpha_whoami", {"text": "x"})
        assert result.structured_content["items"][0]["content"] == name
```

In `tests/interfaces/test_tickets.py` den Import ändern:
```python
from knowledge_proxy.core.auth import CLIENT, ClientRegistry, hash_token
```

und direkt vor `test_client_without_wait_gets_slow_results_directly` einfügen:
```python
class WhoAmISource(SlowSource):
    def capabilities(self):
        async def whoami(text: str, seconds: float = 0.0) -> Envelope:
            await asyncio.sleep(seconds)
            return Envelope(source=self.name, trust=self.trust, items=[Item(ref="who", content=str(CLIENT.get()))])

        return [Capability(f"{self.name}_whoami", "Names the caller.", f"{self.name}:read", whoami)]


async def test_jobs_keep_the_calling_client(log_path):
    async with asgi_client(server(log_path, WhoAmISource()), auth="tok-desktop") as client:
        fetched = await fetch(client, await ticket(client, tool="alpha_whoami"))
    assert fetched.structured_content["items"][0]["content"] == "desktop"
```

- [ ] **Step 2: Tests laufen lassen, sie müssen scheitern**

Run: `rtk proxy uv run pytest -q tests/interfaces/test_server.py tests/interfaces/test_tickets.py`
Expected: `2 errors` (ImportError: `cannot import name 'CLIENT' from 'knowledge_proxy.core.auth'`).

- [ ] **Step 3: Implementierung**

In `src/knowledge_proxy/core/auth.py` den Import ergänzen und die ContextVar vor `hash_token` anlegen:
```python
from collections.abc import Mapping
from contextvars import ContextVar
from dataclasses import dataclass

from knowledge_proxy.core.config import ClientConfig, ConfigError

# Name of the client whose tool call is running. The interface sets it; sources may read it (write tools name
# branches and commits after it) without knowing the interface. Tasks started inside a call inherit it.
CLIENT: ContextVar[str | None] = ContextVar("kp_client", default=None)
```

In `src/knowledge_proxy/interfaces/mcp/server.py`:

Import:
```python
from knowledge_proxy.core.auth import CLIENT, ClientRegistry
```

Unter `TIMEOUT_GRACE = 2.0`:
```python
MAX_LOGGED_CHARS = 200  # per string in logged arguments: write tools carry whole pages
```

Vor `def _write(log: CallLog, entry: dict) -> None:`:
```python
def _shorten(value):
    """Arguments for the call log: long strings cut to MAX_LOGGED_CHARS, also inside lists and objects."""
    if isinstance(value, str) and len(value) > MAX_LOGGED_CHARS:
        return f"{value[:MAX_LOGGED_CHARS]}…(+{len(value) - MAX_LOGGED_CHARS})"
    if isinstance(value, list):
        return [_shorten(v) for v in value]
    if isinstance(value, dict):
        return {k: _shorten(v) for k, v in value.items()}
    return value
```

In `CallLogMiddleware.on_call_tool` die Zeile `"args": dict(context.message.arguments or {}),` ersetzen durch:
```python
            "args": _shorten(dict(context.message.arguments or {})),
```

In `_as_tool` direkt nach `client = _client_id()`:
```python
        CLIENT.set(client)  # for the handler; a job task below copies the context and keeps it
```

- [ ] **Step 4: Tests laufen lassen**

Run: `rtk proxy uv run pytest -q tests/interfaces/test_server.py tests/interfaces/test_tickets.py`
Expected: `31 passed`.

- [ ] **Step 5: Commit**

```bash
/usr/bin/git add src/knowledge_proxy/core/auth.py src/knowledge_proxy/interfaces/mcp/server.py tests/interfaces/test_server.py tests/interfaces/test_tickets.py
/usr/bin/git commit -m "feat(core): client identity for sources (CLIENT) and shortened call-log arguments"
```

---

### Task 2: Forge (`forge.py`)

**Files:**
- Create: `src/knowledge_proxy/sources/wiki/forge.py`
- Test: `tests/sources/wiki/test_forge.py`

Der einzige Ort, der eine Forge-API kennt (§9.6). `FORGES` ist die Liste der Typen: Eine weitere Forge ist eine Klasse und ein Eintrag. `api_url` ist die volle API-Adresse des Repos (keine Ableitung aus `repo_url`). Keine Redirects (der Token folgt keiner Umleitung), Fehlertexte generisch, Details nur ins Log.

- [ ] **Step 1: Den fehlschlagenden Test schreiben**

`tests/sources/wiki/test_forge.py`:
```python
import json

import httpx2
import pytest

from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.wiki.forge import FORGES, ForgejoForge

API = "https://git.example/api/v1/repos/tc/wiki"
PR_URL = "https://git.example/tc/wiki/pulls/7"


TOKEN = "fake-forge-token-7q2"


def forge(*responses: httpx2.Response, token: str | None = TOKEN) -> tuple[ForgejoForge, list[httpx2.Request]]:
    """A ForgejoForge whose server answers with `responses` in turn; returns it and the recorded requests."""
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return responses[len(requests) - 1]

    return ForgejoForge(API + "/", token, transport=httpx2.MockTransport(handler)), requests


def test_forgejo_is_registered():
    assert FORGES["forgejo"] is ForgejoForge


async def test_open_pr_posts_branch_base_title_and_body():
    f, requests = forge(httpx2.Response(201, json={"number": 7, "html_url": PR_URL}))
    assert await f.open_pr("kp/laptop/2026-10-12-x-ab12", "main", "Add x", "Body") == PR_URL
    request = requests[0]
    assert (request.method, str(request.url)) == ("POST", API + "/pulls")
    payload = {"head": "kp/laptop/2026-10-12-x-ab12", "base": "main", "title": "Add x", "body": "Body"}
    assert json.loads(request.content) == payload
    assert request.headers["authorization"] == f"token {TOKEN}"


@pytest.mark.parametrize(
    "response",
    [
        httpx2.Response(409, json={"message": "pull request already exists for internal/secret"}),
        httpx2.Response(302, headers={"location": "https://evil.example/steal"}),
        httpx2.Response(201, json={"number": 7}),
        httpx2.Response(201, text="<html>not json</html>"),
    ],
)
async def test_open_pr_failures_are_generic_and_never_follow_redirects(response, caplog):
    f, requests = forge(response)
    with pytest.raises(SourceError) as exc:
        await f.open_pr("kp/laptop/x", "main", "t", "b")
    assert "pull request" in str(exc.value)
    assert "secret" not in str(exc.value) and "evil" not in str(exc.value)
    assert len(requests) == 1  # a redirect is not followed: the token never reaches another host
    assert TOKEN not in caplog.text


@pytest.mark.parametrize(
    ("response", "errors", "warnings"),
    [
        (httpx2.Response(200, json={"permissions": {"admin": False, "push": True, "pull": True}}), 0, 0),
        (httpx2.Response(200, json={"permissions": {"admin": False, "push": False, "pull": True}}), 1, 0),
        (httpx2.Response(200, json={"permissions": {"admin": True, "push": True, "pull": True}}), 0, 1),
        (httpx2.Response(401, json={"message": "token is required"}), 1, 0),
        (httpx2.Response(200, json={"name": "wiki"}), 1, 0),
    ],
)
async def test_check_reports_rights(response, errors, warnings):
    f, requests = forge(response)
    found = await f.check()
    assert (len(found[0]), len(found[1])) == (errors, warnings)
    assert (requests[0].method, str(requests[0].url)) == ("GET", API)


async def test_no_token_means_no_header():
    f, requests = forge(httpx2.Response(200, json={"permissions": {"push": True}}), token=None)
    await f.check()
    assert "authorization" not in requests[0].headers
```

- [ ] **Step 2: Test laufen lassen, er muss scheitern**

Run: `rtk proxy uv run pytest -q tests/sources/wiki/test_forge.py`
Expected: `1 error` (ModuleNotFoundError: `knowledge_proxy.sources.wiki.forge`).

- [ ] **Step 3: Implementierung**

`src/knowledge_proxy/sources/wiki/forge.py`:
```python
"""The forge that hosts a wiki: pull requests and a rights check (spec §9.6). FORGES lists the known types."""

from __future__ import annotations

import logging
from typing import Protocol

import httpx2

from knowledge_proxy.core.source import SourceError

log = logging.getLogger(__name__)

TIMEOUT = 15.0


class Forge(Protocol):
    async def open_pr(self, branch: str, base: str, title: str, body: str) -> str:
        """Open a pull request from `branch` into `base` and return its web URL; SourceError on failure."""
        ...

    async def check(self) -> tuple[list[str], list[str]]:
        """(errors, warnings) about the rights of the token's user on the repository, for `kp smoke`. Never raises.

        The token's own scope (e.g. write:repository) shows only on a real push."""
        ...


class ForgejoForge:
    """Forgejo (and Gitea). `api_url` is the repository's API address: https://<host>/api/v1/repos/<owner>/<repo>."""

    def __init__(self, api_url: str, token: str | None, transport: httpx2.AsyncBaseTransport | None = None):
        self.api_url = api_url.rstrip("/")
        self._headers = {"Authorization": f"token {token}"} if token else {}
        self._transport = transport  # tests: httpx2.MockTransport

    def _client(self) -> httpx2.AsyncClient:
        # No redirects: the token must never follow one to another host.
        return httpx2.AsyncClient(
            headers=self._headers, timeout=TIMEOUT, follow_redirects=False, trust_env=False, transport=self._transport
        )

    async def open_pr(self, branch: str, base: str, title: str, body: str) -> str:
        payload = {"head": branch, "base": base, "title": title, "body": body}
        try:
            async with self._client() as client:
                response = await client.post(f"{self.api_url}/pulls", json=payload)
            response.raise_for_status()
            url = response.json()["html_url"]
            if not isinstance(url, str):
                raise TypeError("html_url is not a string")
        except (httpx2.HTTPError, ValueError, KeyError, TypeError) as exc:
            log.warning("pull request at %s failed: %r", self.api_url, exc)  # details stay in the log
            raise SourceError("opening the pull request failed") from None
        return url

    async def check(self) -> tuple[list[str], list[str]]:
        try:
            async with self._client() as client:
                response = await client.get(self.api_url)
            response.raise_for_status()
            permissions = response.json()["permissions"]
            push, admin = permissions.get("push"), permissions.get("admin")
        except (httpx2.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
            log.warning("forge check at %s failed: %r", self.api_url, exc)
            return [f"forge API not usable ({type(exc).__name__}); check forge.api_url and the token"], []
        errors = [] if push is True else ["the token's user cannot push to the repository"]
        admin_warning = "the token's user has admin rights on the repository; use a bot user without admin"
        return errors, ([admin_warning] if admin else [])


FORGES = {"forgejo": ForgejoForge}
```

- [ ] **Step 4: Test laufen lassen**

Run: `rtk proxy uv run pytest -q tests/sources/wiki/test_forge.py`
Expected: `12 passed`.

- [ ] **Step 5: Commit**

```bash
/usr/bin/git add src/knowledge_proxy/sources/wiki/forge.py tests/sources/wiki/test_forge.py
/usr/bin/git commit -m "feat(wiki): forge protocol with Forgejo pull requests and a rights check"
```

---

### Task 3: Config der Schreibmodi

**Files:**
- Modify: `src/knowledge_proxy/sources/wiki/config.py` (ganz ersetzen)
- Test: `tests/sources/wiki/test_config.py`

Regeln (§6, §9.6): `mode` ist `read` (Default), `pr_only` oder `direct_write`. `forge` nur mit Schreibmodus, Pflicht bei `pr_only`. Ein Schreibmodus braucht `token_env`/`token_file`. `direct_write` verlangt Trust `unverified` oder `external`. `ForgeConfig.type` muss in `FORGES` stehen, `api_url` ohne Zugangsdaten. Die URL-Prüfung ohne Credentials wird eine Modulfunktion, die beide Modelle nutzen.

- [ ] **Step 1: Die fehlschlagenden Tests ergänzen**

In `tests/sources/wiki/test_config.py` nach `BASE = {…}`:
```python
FORGE = {"type": "forgejo", "api_url": "https://git.example/api/v1/repos/tc/facts"}
PR = {"mode": "pr_only", "token_env": "KP_WIKI_TOKEN", "forge": FORGE}
```

In `test_wiki_defaults` als letzte Zeile, dazu ein neuer Test dahinter:
```python
    assert (cfg.mode, cfg.forge, cfg.max_changes, cfg.max_page_kb) == ("read", None, 20, 100)


def test_write_modes():
    pr = WikiConfig(**BASE, **PR)
    assert (pr.mode, pr.forge.type, pr.forge.api_url) == ("pr_only", "forgejo", FORGE["api_url"])
    direct = WikiConfig(**BASE, mode="direct_write", trust="unverified", token_file="/run/secrets/agent_wiki_token")
    assert (direct.mode, direct.forge) == ("direct_write", None)  # forge is optional for direct_write
```

In der Parameterliste von `test_wiki_rejects` nach `{"mode": "pr_only"},`:
```python
        {"mode": "write"},
        {**PR, "forge": None},  # pr_only needs a forge
        {**PR, "token_env": None},  # a write mode needs a token
        {**PR, "mode": "read"},  # a forge without a write mode
        {**PR, "forge": {**FORGE, "type": "github"}},
        {**PR, "forge": {**FORGE, "api_url": "https://bot:pw@git.example/api/v1/repos/tc/facts"}},
        {**PR, "forge": {"type": "forgejo"}},
        {**PR, "forge": {**FORGE, "token": "x"}},
        {"mode": "direct_write", "token_env": "KP_WIKI_TOKEN"},  # trust curated by default
        {"mode": "direct_write", "token_env": "KP_WIKI_TOKEN", "trust": "conversational"},
        {"max_changes": 0},
        {"max_page_kb": 2000},
```

- [ ] **Step 2: Tests laufen lassen, sie müssen scheitern**

Run: `rtk proxy uv run pytest -q tests/sources/wiki/test_config.py`
Expected: `2 failed, 36 passed` (`test_wiki_defaults`: kein Attribut `mode`; `test_write_modes`: `Extra inputs are not permitted`). Die neuen Ablehnungsfälle sind schon grün, weil das alte Modell jedes unbekannte Feld ablehnt; nach Step 3 lehnen sie aus dem genannten Grund ab.

- [ ] **Step 3: Implementierung**

`src/knowledge_proxy/sources/wiki/config.py` vollständig:
```python
"""Config models: a `[sources.<name>]` section with `type = "wiki"` and the optional top-level `[semantic]`."""

from __future__ import annotations

from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator

from knowledge_proxy.core.config import Duration, PositiveDuration, StrictModel
from knowledge_proxy.core.envelope import Trust
from knowledge_proxy.sources.wiki.forge import FORGES


def _no_credentials(value: str) -> str:
    # Tokens belong in token_env/token_file; a URL ends up in git argv, .git/config, logs and client output.
    parts = urlsplit(value)
    if parts.username or parts.password:
        raise ValueError("put credentials in token_env or token_file, not in the URL")
    return value


class SemanticConfig(StrictModel):
    """The `[semantic]` section: TEI embeddings plus the llama.cpp reranker."""

    embed_url: str = Field(pattern=r"^https?://\S+$")  # TEI: /embed and /info
    rerank_url: str = Field(pattern=r"^https?://\S+$")  # llama-server (llama.cpp): POST /v1/rerank, Cohere/Jina API
    # API key of the reranker (llama-server --api-key); sent as Bearer to rerank_url only, never to embed_url.
    rerank_token_env: str | None = Field(None, min_length=1)
    rerank_token_file: str | None = Field(None, min_length=1)
    batch_size: int = Field(32, ge=1, le=256)  # = max_client_batch_size of TEI; the reranker gets the same chunks
    max_concurrent: int = Field(2, ge=1, le=16)  # per endpoint and per wiki source
    query_timeout: PositiveDuration = 10.0
    index_timeout: PositiveDuration = 120.0
    # Defaults sized for the current CPU reranker (~0.65 ms per token): 20 x 1000 chars ≈ 3 s.
    # Raise both with a faster reranker.
    rerank_candidates: int = Field(20, ge=2, le=200)  # FTS top N/2 plus vector top N/2
    rerank_max_chars: int = Field(1000, ge=20)  # each candidate text is cut to this length


class ForgeConfig(StrictModel):
    """`forge = { type, api_url }`: where pull requests are opened. api_url is the repository's full API address."""

    type: str
    api_url: str = Field(pattern=r"^https?://\S+$")  # Forgejo: https://<host>/api/v1/repos/<owner>/<repo>

    @field_validator("type")
    @classmethod
    def _known(cls, value: str) -> str:
        if value not in FORGES:
            raise ValueError(f"unknown forge type; known: {sorted(FORGES)}")
        return value

    _api_url = field_validator("api_url")(_no_credentials)


class WikiConfig(StrictModel):
    type: Literal["wiki"]
    purpose: str
    repo_url: str = Field(pattern=r"^(https?|file)://\S+$")  # file:// for tests
    web_url: str = Field(pattern=r"^https?://\S+$")  # page URL = web_url + quoted path
    branch: str = Field("main", pattern=r"^[A-Za-z0-9._][A-Za-z0-9._/-]*$")
    token_env: str | None = Field(None, min_length=1)  # optional without mode: a public repo needs no token
    token_file: str | None = Field(None, min_length=1)
    trust: Trust = Trust.CURATED
    pull_ttl: Duration = 300.0  # 0 = fetch before every call
    smoke_query: str = Field("ports", min_length=1)  # an empty query would make the smoke test vacuous
    ignore: list[str] = ["_*.md", "**/_*.md"]  # globs (PurePosixPath.full_match): not indexed, not listed, not writable
    # Write tools (spec §9.6): pr_only opens pull requests, direct_write commits to `branch` of an agent wiki.
    mode: Literal["read", "pr_only", "direct_write"] = "read"
    forge: ForgeConfig | None = None  # required for pr_only; for direct_write only `kp smoke` uses it
    max_changes: int = Field(20, ge=1, le=100)  # changes per write call
    max_page_kb: int = Field(100, ge=1, le=1024)  # size of every changed page after the change

    _urls = field_validator("repo_url", "web_url")(_no_credentials)

    @model_validator(mode="after")
    def _write_mode_rules(self) -> WikiConfig:
        if self.mode == "read":
            if self.forge is not None:
                raise ValueError("'forge' needs mode 'pr_only' or 'direct_write'")
            return self
        if not (self.token_env or self.token_file):
            raise ValueError(f"mode {self.mode!r} needs token_env or token_file (a token with write access)")
        if self.mode == "pr_only" and self.forge is None:
            raise ValueError("mode 'pr_only' needs 'forge' (where pull requests are opened)")
        if self.mode == "direct_write" and self.trust.rank < Trust.UNVERIFIED.rank:
            raise ValueError("mode 'direct_write' needs trust 'unverified' or 'external': nobody reviews the writes")
        return self
```

- [ ] **Step 4: Tests laufen lassen**

Run: `rtk proxy uv run pytest -q tests/sources/wiki/test_config.py tests/test_example_config.py`
Expected: `39 passed`.

- [ ] **Step 5: Commit**

```bash
/usr/bin/git add src/knowledge_proxy/sources/wiki/config.py tests/sources/wiki/test_config.py
/usr/bin/git commit -m "feat(wiki): config for write modes (mode, forge, limits) with startup rules"
```

---

### Task 4: Change-Sets anwenden (`apply_changes`)

**Files:**
- Create: `src/knowledge_proxy/sources/wiki/write.py` (erster Teil)
- Modify: `tests/sources/wiki/conftest.py`
- Test: `tests/sources/wiki/test_write.py`

Der reine Teil ohne git: das Tool-Eingabemodell `Change` und `apply_changes`, das ein Change-Set der Reihe nach auf einen Dateibaum anwendet. Es lehnt Pfade aus den Ignore-Globs ab, ebenso Symlinks auf dem Weg und Seiten über `max_kb`. Es liest und schreibt Bytes, damit Zeilenenden bleiben. Jeder Fehler nennt die Änderung (`changes[1] (edit homelab/host.md)`). Die Tests laufen ohne git gegen eine Kopie eines gültigen v2-Wikis; die neue Fixture `v2_remote` brauchen auch Task 5 und 6.

- [ ] **Step 1: Fixture und fehlschlagende Tests schreiben**

In `tests/sources/wiki/conftest.py` die Fixtures `_remote_template` und `remote` (von `@pytest.fixture(scope="module")` vor `def _remote_template` bis zum `return r` von `remote`) ersetzen durch:
```python
def _new_remote(root: Path) -> Remote:
    """An empty bare repo plus a work clone of it, both below root."""
    r = Remote(root)
    r.git("init", "--quiet", "--bare", "-b", "main", str(r.bare), cwd=root)
    r.git("init", "--quiet", "-b", "main", str(r.work), cwd=root)
    r.git("remote", "add", "origin", r.url)
    r.outside.write_text("# Secret\n\n## Data\noutside the repo\n", encoding="utf-8")
    return r


def _copy_remote(template: Path, tmp_path: Path) -> Remote:
    """A private copy of a template, so a test may commit, rename or break it freely."""
    shutil.copytree(template / "remote.git", tmp_path / "remote.git", symlinks=True)
    shutil.copytree(template / "work", tmp_path / "work", symlinks=True)
    shutil.copy2(template / "outside-secret.md", tmp_path / "outside-secret.md")
    r = Remote(tmp_path)
    r.git("remote", "set-url", "origin", r.url)  # the clone still points at the template's bare repo
    return r


@pytest.fixture(scope="module")
def _remote_template(tmp_path_factory) -> Path:
    """Built once per module, two commits: all PAGES plus a symlink leaving the repo,
    then old-name.md -> kitchen/new-name.md."""
    root = tmp_path_factory.mktemp("remote-template")
    r = _new_remote(root)
    (r.work / "escape.md").symlink_to(r.outside)
    r.commit("initial pages", PAGES)
    r.rename("old-name.md", "kitchen/new-name.md")
    return root


@pytest.fixture
def remote(tmp_path, _remote_template) -> Remote:
    return _copy_remote(_remote_template, tmp_path)


V2_SCHEMA = """
base = 1
ignore = ["skill/**", "**/_*.md", "SCHEMA.md"]

[frontmatter]
type = "object"
required = ["type", "updated"]
additionalProperties = false
[frontmatter.properties]
type = { enum = ["fact"] }
updated = { type = "string", format = "date" }

[types.fact]
paths = ["**"]
"""


def v2_page(title: str, body: str = "") -> str:
    return f"---\ntype: fact\nupdated: 2026-10-01\n---\n# {title}\n\n{body}"


V2_PAGES = {
    "wiki-schema.toml": V2_SCHEMA,
    "SCHEMA.md": "# Schema\n\nHow pages look.\n",
    "README.md": "# Wiki\n\n- [Ports](homelab/ports.md)\n- [Host](homelab/host.md)\n",
    "homelab/ports.md": v2_page("Ports", "## Assigned\n- **30008**: TEI embed\n\nRuns on the [host](host.md).\n"),
    "homelab/host.md": v2_page("Host", "## Facts\n- **CPU**: M4\n"),
    "_template.md": "# <Title>\n",
    "skill/SKILL.md": "# Skill\n",
    ".gitignore": "private/\n",
}


@pytest.fixture(scope="module")
def _v2_template(tmp_path_factory) -> Path:
    """A valid wiki in format v2 with wiki-schema.toml (0 errors, 0 warnings), plus the symlinks `linked` -> `homelab`
    and `escape.md` -> a file outside the repo."""
    root = tmp_path_factory.mktemp("v2-template")
    r = _new_remote(root)
    (r.work / "linked").symlink_to("homelab")
    (r.work / "escape.md").symlink_to(r.outside)
    r.commit("v2 wiki", V2_PAGES)
    return root


@pytest.fixture
def v2_remote(tmp_path, _v2_template) -> Remote:
    return _copy_remote(_v2_template, tmp_path)
```

`tests/sources/wiki/test_write.py`:
```python
import shutil

import pytest

from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.wiki.schema import validate_repo
from knowledge_proxy.sources.wiki.write import Change, apply_changes


def page(title: str, body: str = "") -> str:
    return f"---\ntype: fact\nupdated: 2026-10-01\n---\n# {title}\n\n{body}"


NOTES = page("Notes", "## Facts\n- **Disk**: 2 TB\n")
HOST_LINE = "- [Host](homelab/host.md)\n"


def put(path, content):
    return Change(op="put", path=path, content=content)


def edit(path, old, new):
    return Change(op="edit", path=path, old=old, new=new)


def move(path, to):
    return Change(op="move", path=path, to=to)


def delete(path):
    return Change(op="delete", path=path)


@pytest.fixture
def tree(v2_remote, tmp_path):
    """The files of the fixture wiki without git, for apply_changes."""
    root = tmp_path / "tree"
    shutil.copytree(v2_remote.work, root, symlinks=True, ignore=shutil.ignore_patterns(".git"))
    return root


def test_the_fixture_wiki_is_valid(v2_remote):
    assert validate_repo(v2_remote.work) == []


def test_edit_changes_nothing_but_the_replaced_text(tree):
    (tree / "homelab" / "crlf.md").write_bytes(b"# Crlf\r\n\r\n- **A**: 1\r\n- **B**: 1")
    apply_changes(tree, [edit("homelab/crlf.md", "**A**: 1", "**A**: 2")], [], max_kb=1)
    assert (tree / "homelab" / "crlf.md").read_bytes() == b"# Crlf\r\n\r\n- **A**: 2\r\n- **B**: 1"


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (edit("homelab/host.md", "nowhere", "x"), "occurs 0 times"),
        (edit("README.md", "homelab/", "lab/"), "occurs 2 times"),
        (edit("homelab/missing.md", "a", "b"), "no such page"),
        (move("homelab/host.md", "homelab/ports.md"), "exists already"),
        (move("homelab/missing.md", "homelab/x.md"), "no such page"),
        (delete("homelab/missing.md"), "no such page"),
        (put("homelab/big.md", page("Big", "x" * 2000)), "larger than 1 KB"),
        (edit("homelab/host.md", "M4", "M4 " + "x" * 2000), "larger than 1 KB"),
        (put("skill/new.md", NOTES), "ignore globs"),
        (move("homelab/host.md", "skill/host.md"), "ignore globs"),
        (put("linked/new.md", NOTES), "symlink"),
        (edit("linked/host.md", "M4", "M5"), "symlink"),
        (put("escape.md", NOTES), "symlink"),  # the page itself is a symlink leaving the repo
        (edit("escape.md", "Secret", "x"), "symlink"),
    ],
)
def test_bad_changes_are_named(tree, change, expected):
    with pytest.raises(SourceError) as exc:
        apply_changes(tree, [put("homelab/notes.md", NOTES), change], ["skill/**"], max_kb=1)
    assert f"changes[1] ({change.op} {change.path})" in str(exc.value)
    assert expected in str(exc.value)
```

- [ ] **Step 2: Tests laufen lassen, sie müssen scheitern**

Run: `rtk proxy uv run pytest -q tests/sources/wiki/test_write.py`
Expected: `1 error` (ModuleNotFoundError: `knowledge_proxy.sources.wiki.write`).

- [ ] **Step 3: Implementierung**

`src/knowledge_proxy/sources/wiki/write.py`:
```python
"""Write tools of a wiki (spec §9.6): change sets through a write clone of its own, validated before every push.

pr_only pushes a new branch kp/<client>/<date>-<slug>-<hex> and opens a pull request on the forge; direct_write
pushes to the configured branch. Never a force push, never a ref deletion; every refspec is built here.
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.wiki.pages import is_ignored

_FIELDS = {"put": {"content"}, "edit": {"old", "new"}, "move": {"to"}, "delete": set()}


class Change(BaseModel):
    """One step of a change set: put (path, content), edit (path, old, new), move (path, to), delete (path)."""

    model_config = ConfigDict(extra="forbid")

    op: Literal["put", "edit", "move", "delete"]
    path: str
    content: str | None = None
    old: str | None = None
    new: str | None = None
    to: str | None = None

    @model_validator(mode="after")
    def _fields_match_op(self) -> Change:
        given = {name for name in ("content", "old", "new", "to") if getattr(self, name) is not None}
        if given != _FIELDS[self.op]:
            raise ValueError(f"op {self.op!r} takes path plus {sorted(_FIELDS[self.op])}, got {sorted(given)}")
        if self.op == "edit" and not self.old:
            raise ValueError("op 'edit' needs a non-empty 'old'")
        return self


def _target(root: Path, rel: str, ignore: list[str], where: str) -> Path:
    """The file of `rel` in the clone; SourceError if it is excluded from the wiki or its way passes a symlink."""
    if is_ignored(rel, ignore):
        raise SourceError(f"{where}: {rel} is excluded by the wiki's ignore globs and cannot be written")
    current = root
    for part in PurePosixPath(rel).parts:
        current = current / part
        if current.is_symlink():
            raise SourceError(f"{where}: {rel} passes a symlink")
    return current


def _read(file: Path, where: str) -> str:
    try:
        return file.read_bytes().decode("utf-8")  # bytes: keep the line endings as they are
    except (FileNotFoundError, IsADirectoryError):
        raise SourceError(f"{where}: no such page") from None
    except (OSError, UnicodeDecodeError):
        raise SourceError(f"{where}: the page is not readable as UTF-8 text") from None


def _write(file: Path, text: str, where: str, max_kb: int) -> None:
    data = text.encode("utf-8")
    if len(data) > max_kb * 1024:
        raise SourceError(f"{where}: the page would be larger than {max_kb} KB")
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
    except OSError as exc:
        raise SourceError(f"{where}: cannot write ({exc.strerror})") from None


def apply_changes(root: Path, changes: list[Change], ignore: list[str], max_kb: int) -> None:
    """Apply a change set to the files below root, in order; SourceError names the failing change."""
    for i, change in enumerate(changes):
        where = f"changes[{i}] ({change.op} {change.path})"
        file = _target(root, change.path, ignore, where)
        if change.op == "put":
            _write(file, change.content, where, max_kb)
        elif change.op == "edit":
            text = _read(file, where)
            count = text.count(change.old)
            if count != 1:
                raise SourceError(f"{where}: 'old' occurs {count} times, it must occur exactly once")
            _write(file, text.replace(change.old, change.new, 1), where, max_kb)
        elif not file.is_file():
            raise SourceError(f"{where}: no such page")
        elif change.op == "move":
            target = _target(root, change.to, ignore, where)
            if target.exists() or target.is_symlink():
                raise SourceError(f"{where}: {change.to} exists already")
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                file.rename(target)
            except OSError as exc:
                raise SourceError(f"{where}: cannot move ({exc.strerror})") from None
        else:
            file.unlink()
```

- [ ] **Step 4: Tests laufen lassen**

Run: `rtk proxy uv run pytest -q tests/sources/wiki/test_write.py`
Expected: `16 passed`.

Run: `rtk proxy uv run pytest -q tests/sources/wiki`
Expected: alle grün (die umgebaute Fixture `remote` verhält sich wie vorher).

- [ ] **Step 5: Commit**

```bash
/usr/bin/git add src/knowledge_proxy/sources/wiki/write.py tests/sources/wiki/conftest.py tests/sources/wiki/test_write.py
/usr/bin/git commit -m "feat(wiki): change sets (put, edit, move, delete) applied to a wiki tree"
```

---

### Task 5: `WikiWriter` (propose, write)

**Files:**
- Modify: `src/knowledge_proxy/sources/wiki/write.py` (ganz ersetzen)
- Modify: `src/knowledge_proxy/sources/wiki/pages.py`, `src/knowledge_proxy/sources/wiki/capabilities.py` (`page_path` verschieben)
- Modify: `src/knowledge_proxy/sources/wiki/repo.py` (`Git(identity=…)`, `WikiMirror.invalidate()`)
- Modify: `tests/fakes.py` (`FakeForge`)
- Test: `tests/sources/wiki/test_write.py`, `tests/sources/wiki/test_repo.py`

Der Ablauf aus §9.6:
1. Eingaben ohne git prüfen (Titel ohne Steuerzeichen).
2. Schreib-Klon holen (`ensure`), dann `clean -fdx`.
3. `base` prüfen (`path` und `to`).
4. `apply_changes`, dann `add`; eine Datei unter der `.gitignore` des Repos oder keine Änderung → Abbruch.
5. Commit (Autor aus der Umgebung des eigenen `Git`-Runners, Trailer `Client: <client>`).
6. Die Pfade in git's Schreibweise gegen die Ignore-Listen prüfen, dann der Validator.
7. Erst dann Push:
   - `propose`: neuer Branch plus PR; im PR-Text stehen die Angaben der Facade vor der Beschreibung des Agents.
   - `write`: Push auf den Branch, danach ist der Lese-Spiegel fällig (`invalidate` wartet einen laufenden Sync ab). Ein Push, der trotz Fehler angekommen ist, gilt als gelungen.

Ein Lock pro Wiki macht die Schreibvorgänge seriell; `asyncio.shield` lässt einen begonnenen Schreibvorgang zu Ende laufen, wenn der Client aufgibt (Ergebnis dann nur im Log).

`page_path` zieht von `capabilities.py` nach `pages.py`. `write.py` braucht die Funktion, und ab Task 6 importiert `capabilities.py` `write.py`: Läge `page_path` weiter in `capabilities.py`, entstünde ein Importzyklus. `capabilities.py` importiert sie nur noch, `tests/sources/wiki/test_capabilities.py` bleibt unverändert.

- [ ] **Step 1: Die fehlschlagenden Tests schreiben**

Ans Ende von `tests/fakes.py` (und den Import `from knowledge_proxy.core.source import SmokeResult` zu `from knowledge_proxy.core.source import SmokeResult, SourceError` erweitern):
```python
class FakeForge:
    """In-memory forge (sources.wiki.forge.Forge): records pull requests, may fail; `check` answers as configured."""

    def __init__(self, fail: bool = False, errors: tuple[str, ...] = (), warnings: tuple[str, ...] = ()):
        self.fail = fail
        self.errors, self.warnings = list(errors), list(warnings)
        self.prs: list[dict[str, str]] = []

    async def open_pr(self, branch: str, base: str, title: str, body: str) -> str:
        if self.fail:
            raise SourceError("opening the pull request failed")
        self.prs.append({"branch": branch, "base": base, "title": title, "body": body})
        return f"https://git.example/tc/wiki/pulls/{len(self.prs)}"

    async def check(self) -> tuple[list[str], list[str]]:
        return self.errors, self.warnings
```

In `tests/sources/wiki/test_repo.py` vor `def mirror(`:
```python
class HeldGit(RecordingGit):
    """Every fetch waits for `release` and sets `inside` first."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.inside, self.release = asyncio.Event(), asyncio.Event()

    async def run(self, *args, **kwargs):
        if args[0] == "fetch":
            self.inside.set()
            await self.release.wait()
        return await super().run(*args, **kwargs)
```

und vor `test_new_commits_arrive`:
```python
async def test_invalidate_outlasts_a_running_sync(remote, tmp_path):
    m = WikiMirror("facts_wiki", remote.url, "main", tmp_path / "mirror", HeldGit(tmp_path / "git-home"), 60.0)
    await m.ensure()  # the clone
    await m.invalidate()
    sync = asyncio.create_task(m.ensure())
    await m.git.inside.wait()  # this sync fetched before a write pushed ...
    invalidated = asyncio.create_task(m.invalidate())  # ... and the write ends now
    m.git.release.set()
    await asyncio.gather(sync, invalidated)
    await m.ensure()
    assert m.git.calls.count("fetch") == 2  # the sync in flight did not count as fresh
```

In `tests/sources/wiki/test_write.py` den Import-Block (alles vor `def page(`) ersetzen durch:
```python
import asyncio
import logging
import shutil
import tempfile
from pathlib import Path

import pytest
from fakes import FakeForge

from knowledge_proxy.core.auth import CLIENT
from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.wiki import write as write_module
from knowledge_proxy.sources.wiki.config import WikiConfig
from knowledge_proxy.sources.wiki.repo import RENAME_LOG_ARGS, Git, GitError, WikiMirror, parse_renames
from knowledge_proxy.sources.wiki.schema import validate_repo
from knowledge_proxy.sources.wiki.write import IDENTITY, Change, WikiWriter, apply_changes
```

und ans Ende anhängen:
```python
WEB = "https://git.example/tc/wiki/src/branch/main/"
FORGE = {"type": "forgejo", "api_url": "https://git.example/api/v1/repos/tc/wiki"}


def _case_insensitive() -> bool:
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "probe").touch()
        return (Path(folder) / "PROBE").exists()


CASE_INSENSITIVE = _case_insensitive()


def make_writer(remote, tmp_path, mode="pr_only", forge=None, **extra) -> WikiWriter:
    settings = {"mode": mode, "token_env": "KP_UNUSED_TOKEN"}
    settings |= {"forge": FORGE} if mode == "pr_only" else {"trust": "unverified"}
    config = WikiConfig(type="wiki", purpose="Wiki.", repo_url=remote.url, web_url=WEB, **settings | extra)
    mirror = WikiMirror("wiki", remote.url, "main", tmp_path / "mirror", Git(tmp_path / "home"), config.pull_ttl)
    git = Git(tmp_path / "home", identity=IDENTITY)
    clone = WikiMirror("wiki (write)", remote.url, "main", tmp_path / "wiki.write", git, 0.0)
    return WikiWriter("wiki", config, clone, mirror, forge if forge is not None else FakeForge())


@pytest.fixture
def writer(v2_remote, tmp_path) -> WikiWriter:
    return make_writer(v2_remote, tmp_path)


@pytest.fixture
def direct(v2_remote, tmp_path) -> WikiWriter:
    return make_writer(v2_remote, tmp_path, mode="direct_write")


async def propose(writer, *changes, title="Add notes", client="laptop", **kwargs):
    CLIENT.set(client)
    return await writer.propose(title, list(changes), **kwargs)


async def write(writer, *changes, message="Update notes", client="laptop", **kwargs):
    CLIENT.set(client)
    return await writer.write(message, list(changes), **kwargs)


def at(remote, ref, path) -> str:
    return remote.git("show", f"{ref}:{path}", cwd=remote.bare)


def files(remote, ref="main") -> list[str]:
    return remote.git("ls-tree", "-r", "--name-only", ref, cwd=remote.bare).split()


def refs(remote) -> dict[str, str]:
    lines = remote.git("for-each-ref", "--format=%(refname) %(objectname)", cwd=remote.bare).splitlines()
    return dict(line.split() for line in lines)


def new_branches(remote) -> list[str]:
    return [ref.removeprefix("refs/heads/") for ref in refs(remote) if ref != "refs/heads/main"]


async def test_write_commits_to_main_and_the_read_mirror_follows(direct, v2_remote):
    await direct.mirror.ensure()
    env = await write(direct, edit("homelab/host.md", "M4", "M4 Pro"), message="Host CPU")
    head = refs(v2_remote)["refs/heads/main"]
    assert "- **CPU**: M4 Pro" in at(v2_remote, "main", "homelab/host.md")
    assert new_branches(v2_remote) == []
    assert env.items[0].ref == env.items[0].meta["commit"] == head[:10]
    assert env.items[0].meta["issues"] == []
    await direct.mirror.ensure()  # within its TTL, but the write made it due
    assert direct.mirror.head == head


async def test_move_edit_and_delete_in_one_change_set(direct, v2_remote):
    await write(
        direct,
        move("homelab/host.md", "homelab/server.md"),
        edit("README.md", "- [Ports](homelab/ports.md)\n" + HOST_LINE, "- [Server](homelab/server.md)\n"),
        delete("homelab/ports.md"),
    )
    tree = files(v2_remote)
    assert "homelab/server.md" in tree and "homelab/host.md" not in tree and "homelab/ports.md" not in tree
    renames = parse_renames(v2_remote.git(*RENAME_LOG_ARGS, cwd=v2_remote.bare).encode())
    assert renames == {"homelab/host.md": "homelab/server.md"}  # a read of the old path finds the page (§9.5)


async def test_excluded_paths_write_nothing(v2_remote, tmp_path):
    writer = make_writer(v2_remote, tmp_path, ignore=["drafts/**"])
    before = refs(v2_remote)
    excluded = {"drafts/idea.md": "ignore globs", "SCHEMA.md": "ignore globs", "private/x.md": "gitignore"}
    for path, reason in excluded.items():  # by the source config, by wiki-schema.toml, by the repo's .gitignore
        with pytest.raises(SourceError, match=reason):
            await propose(writer, put("homelab/notes.md", NOTES), put(path, NOTES))
    assert refs(v2_remote) == before and writer.forge.prs == []


@pytest.mark.skipif(not CASE_INSENSITIVE, reason="needs a case-insensitive file system (macOS)")
async def test_excluded_paths_stay_closed_in_another_spelling(direct, v2_remote):
    for path in ("schema.md", "Skill/SKILL.md"):  # the files SCHEMA.md and skill/SKILL.md
        with pytest.raises(SourceError, match="ignore globs"):
            await write(direct, put(path, NOTES))
    assert at(v2_remote, "main", "SCHEMA.md").startswith("# Schema")


@pytest.mark.parametrize(
    ("call", "expected"),
    [
        ({"client": None}, "authenticated client"),
        ({"changes": [put("../outside.md", NOTES)]}, "invalid page path"),
        ({"changes": [put("notes.txt", NOTES)]}, "invalid page path"),
        ({"changes": [move("homelab/host.md", ".git/hooks.md")]}, "invalid page path"),
        ({"changes": [put("homelab/notes.md", "a\0b")]}, "NUL"),
        ({"changes": [put(f"p{i}.md", NOTES) for i in range(21)]}, "between 1 and 20"),
        ({"title": "two\nlines"}, "one non-empty line"),
        ({"title": "nul\0byte"}, "one non-empty line"),
        ({"title": "x" * 201}, "one non-empty line"),
        ({"description": "x" * 10_001}, "description"),
        ({"base": "HEAD~1"}, "base must be a commit id"),
    ],
)
async def test_bad_calls_are_refused_before_any_git_work(writer, call, expected):
    call = {"client": "laptop", "title": "t", "changes": [put("homelab/notes.md", NOTES)], **call}
    CLIENT.set(call["client"])
    with pytest.raises(SourceError) as exc:
        await writer.propose(call["title"], call["changes"], call.get("description", ""), call.get("base", ""))
    assert expected in str(exc.value)
    assert not writer.clone.directory.exists()


async def test_unchanged_pages_are_refused(writer, v2_remote):
    with pytest.raises(SourceError, match="nothing to change"):
        await propose(writer, put("homelab/host.md", at(v2_remote, "main", "homelab/host.md")))


async def test_base_guards_against_changes_since_the_read(direct, v2_remote):
    read_at = refs(v2_remote)["refs/heads/main"][:10]
    v2_remote.commit("someone edits the host page", {"homelab/host.md": page("Host", "## Facts\n- **CPU**: M4 Max\n")})
    v2_remote.git("rm", "--quiet", "homelab/ports.md")
    v2_remote.commit("someone deletes the ports page")
    for change, path in ((edit("homelab/host.md", "M4 Max", "M4 Ultra"), "homelab/host.md"),
                         (move("README.md", "homelab/ports.md"), "homelab/ports.md")):  # `to` counts too
        with pytest.raises(SourceError) as exc:
            await write(direct, change, base=read_at)
        assert f"changed since base {read_at}: {path}" in str(exc.value)
    await write(direct, put("homelab/notes.md", NOTES), base=read_at)  # untouched since: fine
    with pytest.raises(SourceError, match="unknown base"):
        await write(direct, put("homelab/other.md", NOTES), base="0" * 40)


async def test_validator_errors_block_and_come_back_all_at_once(writer, v2_remote):
    before = refs(v2_remote)
    with pytest.raises(SourceError) as exc:
        await propose(writer, put("homelab/notes.md", "# Notes\n\nNo front matter.\n"), delete("homelab/host.md"))
    text = str(exc.value)
    assert text.startswith("validation failed with")
    assert "error FM homelab/notes.md" in text
    assert "error LINK README.md" in text and "(not in your change)" in text  # README links the deleted page
    assert "warning INDEX homelab/notes.md" in text  # warnings come along, so one round fixes everything
    assert refs(v2_remote) == before and writer.forge.prs == []


async def test_no_writes_without_a_valid_schema(writer, v2_remote):
    v2_remote.git("rm", "--quiet", "wiki-schema.toml")
    v2_remote.commit("drop the schema")
    with pytest.raises(SourceError, match="wiki-schema.toml"):
        await propose(writer, put("homelab/notes.md", NOTES))
    assert new_branches(v2_remote) == []


async def test_an_existing_branch_is_never_reused(writer, v2_remote, monkeypatch):
    monkeypatch.setattr(write_module.secrets, "token_hex", lambda n: "beef")
    await propose(writer, put("homelab/notes.md", NOTES), title="Notes")
    with pytest.raises(SourceError, match="exists already"):
        await propose(writer, put("homelab/notes.md", NOTES + "More.\n"), title="Notes")
    assert len(writer.forge.prs) == 1 and len(new_branches(v2_remote)) == 1


async def test_a_failed_pull_request_names_the_pushed_branch(v2_remote, tmp_path):
    writer = make_writer(v2_remote, tmp_path, forge=FakeForge(fail=True))
    with pytest.raises(SourceError) as exc:
        await propose(writer, put("homelab/notes.md", NOTES))
    [branch] = new_branches(v2_remote)
    assert branch in str(exc.value) and "by hand" in str(exc.value)


async def test_direct_write_reports_a_branch_that_moved_meanwhile(direct, v2_remote, monkeypatch):
    run = direct.clone.git.run

    async def racing(*args, **kwargs):
        if args[0] == "push":
            v2_remote.commit("someone else", {"homelab/other.md": page("Other")})
        return await run(*args, **kwargs)

    monkeypatch.setattr(direct.clone.git, "run", racing)
    with pytest.raises(SourceError, match="moved while writing"):
        await write(direct, edit("homelab/host.md", "M4", "M4 Pro"))
    assert "M4 Pro" not in at(v2_remote, "main", "homelab/host.md")


async def test_a_push_that_landed_counts_although_git_failed(direct, v2_remote, monkeypatch):
    run = direct.clone.git.run

    async def late(*args, **kwargs):  # the remote took the push, then git timed out
        out = await run(*args, **kwargs)
        if args[0] == "push":
            raise GitError("git push timed out")
        return out

    monkeypatch.setattr(direct.clone.git, "run", late)
    env = await write(direct, edit("homelab/host.md", "M4", "M4 Pro"))
    assert env.items[0].ref == refs(v2_remote)["refs/heads/main"][:10]


async def test_direct_write_reports_a_rejected_push(direct, v2_remote):
    hook = v2_remote.bare / "hooks" / "pre-receive"  # stands in for branch protection
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    with pytest.raises(SourceError, match="branch protection"):
        await write(direct, edit("homelab/host.md", "M4", "M4 Pro"))


async def test_each_write_starts_from_the_remote_branch(direct, v2_remote):
    with pytest.raises(SourceError):  # leaves a local commit behind
        await write(direct, put("homelab/broken.md", "no front matter\n"))
    (direct.clone.directory / "homelab" / "stray.md").write_text("# Stray\n")
    (direct.clone.directory / "homelab" / "ports.md").write_text("garbage\n")
    await write(direct, edit("homelab/host.md", "M4", "M4 Pro"))
    tree = files(v2_remote)
    assert "homelab/broken.md" not in tree and "homelab/stray.md" not in tree
    assert "garbage" not in at(v2_remote, "main", "homelab/ports.md")


async def test_concurrent_writes_take_turns(direct, v2_remote):
    CLIENT.set("laptop")
    await asyncio.gather(
        direct.write("first", [edit("homelab/host.md", "M4", "M4 Pro")]),
        direct.write("second", [edit("homelab/ports.md", "TEI embed", "TEI")]),
    )
    subjects = v2_remote.git("log", "-2", "--format=%s", "main", cwd=v2_remote.bare).split()
    assert sorted(subjects) == ["first", "second"]


async def test_a_write_finishes_after_its_caller_gave_up(direct, v2_remote, caplog):
    caplog.set_level(logging.INFO, logger="knowledge_proxy.sources.wiki.write")
    CLIENT.set("laptop")
    caller = asyncio.create_task(direct.write("late", [edit("homelab/host.md", "M4", "M4 Pro")]))
    await asyncio.sleep(0)  # the caller starts the write task
    caller.cancel()
    with pytest.raises(asyncio.CancelledError):
        await caller
    async with direct._lock:  # the write task took the lock first and holds it until it is done
        pass
    await asyncio.sleep(0)  # its done callback runs next
    assert "M4 Pro" in at(v2_remote, "main", "homelab/host.md")
    assert "finished after its caller gave up" in caplog.text
```

- [ ] **Step 2: Tests laufen lassen, sie müssen scheitern**

Run: `rtk proxy uv run pytest -q tests/sources/wiki/test_write.py tests/sources/wiki/test_repo.py`
Expected: `1 error` (ImportError: `cannot import name 'IDENTITY' from 'knowledge_proxy.sources.wiki.write'`; pytest bricht beim Sammeln ab). Allein gestartet scheitert `test_repo.py::test_invalidate_outlasts_a_running_sync` (`'WikiMirror' object has no attribute 'invalidate'`).

- [ ] **Step 3: Implementierung**

`src/knowledge_proxy/sources/wiki/pages.py`: Import und Funktion vor `is_ignored`:
```python
from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.wiki.page import Page, parse_page

log = logging.getLogger(__name__)


def page_path(path: str) -> str:
    """Client path -> repo-relative POSIX path of a .md file; SourceError for anything else."""
    rel = PurePosixPath(path.strip().lstrip("/"))
    if "\0" in path or ".." in rel.parts or ".git" in rel.parts or rel.suffix != ".md":
        raise SourceError(f"invalid page path: {path[:200]!r} (expected a .md path inside the wiki)")
    return rel.as_posix()
```

`src/knowledge_proxy/sources/wiki/capabilities.py`: die Funktion `page_path` löschen und nach `from knowledge_proxy.sources.wiki.page import Page, parse_page` importieren:
```python
from knowledge_proxy.sources.wiki.pages import page_path
```

`src/knowledge_proxy/sources/wiki/repo.py`: `Git.__init__` ersetzen durch:
```python
    def __init__(self, home: Path, token: str | None = None, identity: tuple[str, str] | None = None):
        self.home = home
        self._env = git_env(home, token)
        if identity is not None:  # (name, email): author and committer of the commits this runner makes
            name, email = identity
            self._env |= {
                "GIT_AUTHOR_NAME": name,
                "GIT_AUTHOR_EMAIL": email,
                "GIT_COMMITTER_NAME": name,
                "GIT_COMMITTER_EMAIL": email,
            }
```

und in `WikiMirror` nach `_due`:
```python
    async def invalidate(self) -> None:
        """Make the next ensure() sync regardless of the TTL (after a write changed the remote branch).

        Waits for a sync in flight: it may have fetched before the write and would then count as fresh."""
        async with self._lock:
            self._attempt = None
```

`src/knowledge_proxy/sources/wiki/write.py` vollständig (der Teil aus Task 4 ist unverändert enthalten):
```python
"""Write tools of a wiki (spec §9.6): change sets through a write clone of its own, validated before every push.

pr_only pushes a new branch kp/<client>/<date>-<slug>-<hex> and opens a pull request on the forge; direct_write
pushes to the configured branch. Never a force push, never a ref deletion; every refspec is built here.
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import unicodedata
from collections.abc import Coroutine
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, model_validator

from knowledge_proxy.core.auth import CLIENT
from knowledge_proxy.core.envelope import Envelope, Item
from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.wiki.config import WikiConfig
from knowledge_proxy.sources.wiki.forge import Forge
from knowledge_proxy.sources.wiki.pages import is_ignored, page_path
from knowledge_proxy.sources.wiki.repo import GitError, WikiMirror
from knowledge_proxy.sources.wiki.schema import SCHEMA_FILE, Issue, ValidateError, load_schema, validate_repo

log = logging.getLogger(__name__)

MAX_LINE = 200  # title or commit message: one line
MAX_DESCRIPTION = 10_000
MAX_REPORT = 50  # issue lines in one answer
IDENTITY = ("knowledge-proxy", "knowledge-proxy@localhost")  # author and committer of every write (repo.Git)
_COMMIT = re.compile(r"[0-9a-f]{7,40}")
_FIELDS = {"put": {"content"}, "edit": {"old", "new"}, "move": {"to"}, "delete": set()}


class Change(BaseModel):
    """One step of a change set: put (path, content), edit (path, old, new), move (path, to), delete (path)."""

    model_config = ConfigDict(extra="forbid")

    op: Literal["put", "edit", "move", "delete"]
    path: str
    content: str | None = None
    old: str | None = None
    new: str | None = None
    to: str | None = None

    @model_validator(mode="after")
    def _fields_match_op(self) -> Change:
        given = {name for name in ("content", "old", "new", "to") if getattr(self, name) is not None}
        if given != _FIELDS[self.op]:
            raise ValueError(f"op {self.op!r} takes path plus {sorted(_FIELDS[self.op])}, got {sorted(given)}")
        if self.op == "edit" and not self.old:
            raise ValueError("op 'edit' needs a non-empty 'old'")
        return self


def _client() -> str:
    client = CLIENT.get()
    if client is None:
        raise SourceError("writing needs an authenticated client")
    return client


def _one_line(text: str, field: str) -> str:
    text = text.strip()
    if not text or len(text) > MAX_LINE or any(ord(char) < 32 for char in text):  # also NUL: git's argv
        raise SourceError(f"{field} must be one non-empty line of at most {MAX_LINE} characters")
    return text


def _base(base: str) -> str:
    base = base.strip().lower()
    if base and not _COMMIT.fullmatch(base):
        raise SourceError("base must be a commit id (7 to 40 hex characters), e.g. meta.commit of a read")
    return base


def _normalized(changes: list[Change], limit: int) -> list[Change]:
    """Checked copies with repo-relative paths; SourceError before any git work."""
    if not 1 <= len(changes) <= limit:
        raise SourceError(f"between 1 and {limit} changes per call, got {len(changes)}")
    normalized = []
    for i, change in enumerate(changes):
        if "\0" in (change.content or "") + (change.new or ""):
            raise SourceError(f"changes[{i}]: text must not contain NUL characters")
        update = {"path": page_path(change.path)}
        if change.to is not None:
            update["to"] = page_path(change.to)
        normalized.append(change.model_copy(update=update))
    return normalized


def _paths(raw: bytes) -> list[str]:
    """Sorted paths from git's `-z` output."""
    return sorted(path for path in raw.decode("utf-8", errors="replace").split("\0") if path)


def _slug(title: str) -> str:
    """Branch-safe slug of a title: ASCII, lowercase, kebab-case, at most 40 characters."""
    text = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:40].strip("-") or "change"


def _target(root: Path, rel: str, ignore: list[str], where: str) -> Path:
    """The file of `rel` in the clone; SourceError if it is excluded from the wiki or its way passes a symlink."""
    if is_ignored(rel, ignore):
        raise SourceError(f"{where}: {rel} is excluded by the wiki's ignore globs and cannot be written")
    current = root
    for part in PurePosixPath(rel).parts:
        current = current / part
        if current.is_symlink():
            raise SourceError(f"{where}: {rel} passes a symlink")
    return current


def _read(file: Path, where: str) -> str:
    try:
        return file.read_bytes().decode("utf-8")  # bytes: keep the line endings as they are
    except (FileNotFoundError, IsADirectoryError):
        raise SourceError(f"{where}: no such page") from None
    except (OSError, UnicodeDecodeError):
        raise SourceError(f"{where}: the page is not readable as UTF-8 text") from None


def _write(file: Path, text: str, where: str, max_kb: int) -> None:
    data = text.encode("utf-8")
    if len(data) > max_kb * 1024:
        raise SourceError(f"{where}: the page would be larger than {max_kb} KB")
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
    except OSError as exc:
        raise SourceError(f"{where}: cannot write ({exc.strerror})") from None


def apply_changes(root: Path, changes: list[Change], ignore: list[str], max_kb: int) -> None:
    """Apply a change set to the files below root, in order; SourceError names the failing change."""
    for i, change in enumerate(changes):
        where = f"changes[{i}] ({change.op} {change.path})"
        file = _target(root, change.path, ignore, where)
        if change.op == "put":
            _write(file, change.content, where, max_kb)
        elif change.op == "edit":
            text = _read(file, where)
            count = text.count(change.old)
            if count != 1:
                raise SourceError(f"{where}: 'old' occurs {count} times, it must occur exactly once")
            _write(file, text.replace(change.old, change.new, 1), where, max_kb)
        elif not file.is_file():
            raise SourceError(f"{where}: no such page")
        elif change.op == "move":
            target = _target(root, change.to, ignore, where)
            if target.exists() or target.is_symlink():
                raise SourceError(f"{where}: {change.to} exists already")
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                file.rename(target)
            except OSError as exc:
                raise SourceError(f"{where}: cannot move ({exc.strerror})") from None
        else:
            file.unlink()


def _issue_line(issue: Issue, changed: set[str]) -> str:
    fix = f" — fix: {issue.fix}" if issue.fix else ""
    outside = "" if issue.path in changed else " (not in your change)"
    return f"{issue.severity} {issue.code} {issue.path}:{issue.line}: {issue.message}{fix}{outside}"


def _report(headline: str, issues: list[Issue], changed: set[str]) -> str:
    ordered = sorted(issues, key=lambda issue: issue.severity != "error")  # stable: errors first, path order kept
    lines = [headline, *(f"- {_issue_line(issue, changed)}" for issue in ordered[:MAX_REPORT])]
    if len(ordered) > MAX_REPORT:
        lines.append(f"- … and {len(ordered) - MAX_REPORT} more")
    return "\n".join(lines)


def _fenced(text: str) -> str:
    """A Markdown code block the text cannot close."""
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}\n{text}\n{fence}"


def _pr_body(description: str, client: str, changed: list[str], issues: list[Issue]) -> str:
    """The facade's facts first, the agent's description last: it cannot hide or fake them."""
    lines = [f"Proposed by client `{client}` through knowledge-proxy.", "", "Changed pages:"]
    lines += [f"- `{path}`" for path in changed]
    if issues:
        report = "\n".join(_issue_line(issue, set(changed)) for issue in issues[:MAX_REPORT])
        lines += ["", "Validator warnings and hints:", _fenced(report)]
    if description:
        lines += ["", "Description by the agent:", "", description]
    return "\n".join(lines)


@dataclass(frozen=True)
class _Commit:
    """A validated commit in the write clone, not pushed yet."""

    sha: str
    changed: list[str]  # paths, a move as old and new path
    issues: list[Issue]  # warnings and hints only: errors stop before this


class WikiWriter:
    """Applies change sets through its own write clone (never the read mirror), one at a time per wiki."""

    def __init__(self, name: str, config: WikiConfig, clone: WikiMirror, mirror: WikiMirror, forge: Forge | None):
        self.name = name
        self.config = config
        self.clone = clone  # TTL 0: every ensure() fetches and resets to origin/<branch>
        self.mirror = mirror  # the read mirror: only told to sync early after a direct write
        self.forge = forge
        self._lock = asyncio.Lock()

    async def propose(self, title: str, changes: list[Change], description: str = "", base: str = "") -> Envelope:
        """pr_only: the change set as one commit on a new branch plus a pull request into the configured branch."""
        client = _client()
        title = _one_line(title, "title")
        if len(description) > MAX_DESCRIPTION:
            raise SourceError(f"description is longer than {MAX_DESCRIPTION} characters")
        changes = _normalized(changes, self.config.max_changes)
        return await self._shielded(self._propose(client, title, description.strip(), changes, _base(base)))

    async def write(self, message: str, changes: list[Change], base: str = "") -> Envelope:
        """direct_write: the change set as one commit pushed to the configured branch."""
        client = _client()
        message = _one_line(message, "message")
        changes = _normalized(changes, self.config.max_changes)
        return await self._shielded(self._write(client, message, changes, _base(base)))

    async def _shielded(self, work: Coroutine[Any, Any, Envelope]) -> Envelope:
        """Run one write to its end even if the caller gives up: git killed midway leaves lock files behind, and a
        branch pushed without its pull request would be lost silently. The outcome then reaches the log only."""
        task = asyncio.create_task(self._serial(work))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            task.add_done_callback(self._log_orphan)
            raise

    async def _serial(self, work: Coroutine[Any, Any, Envelope]) -> Envelope:
        async with self._lock:  # one write clone, one write at a time
            return await work

    def _log_orphan(self, task: asyncio.Task) -> None:
        if task.cancelled():
            log.warning("%s: a write was cancelled after its caller gave up", self.name)
        elif task.exception() is not None:
            log.warning("%s: a write failed after its caller gave up: %s", self.name, task.exception())
        else:
            log.info("%s: a write finished after its caller gave up: %s", self.name, task.result().items[0].ref)

    async def _propose(self, client: str, title: str, description: str, changes: list[Change], base: str) -> Envelope:
        done = await self._commit(title, client, changes, base)
        day = datetime.now(timezone.utc).date().isoformat()
        branch = f"kp/{client}/{day}-{_slug(title)}-{secrets.token_hex(2)}"
        git, root = self.clone.git, self.clone.directory
        try:
            if await git.run("ls-remote", "--heads", "origin", f"refs/heads/{branch}", cwd=root):
                raise SourceError(f"branch {branch} exists already; nothing was written, call again")
            await git.run("push", "--quiet", "origin", f"HEAD:refs/heads/{branch}", cwd=root)
        except GitError as exc:
            raise SourceError(f"{self.name}: {exc}; nothing was written") from None
        body = _pr_body(description, client, done.changed, done.issues)
        try:
            url = await self.forge.open_pr(branch, self.config.branch, title, body)
        except SourceError:
            raise SourceError(f"pushed branch {branch}, but opening the pull request failed: open it by hand") from None
        text = f"Opened pull request {url} (branch {branch}); it changes nothing until a human merges it."
        return self._result(done, url, title, text, branch, url)

    async def _write(self, client: str, message: str, changes: list[Change], base: str) -> Envelope:
        done = await self._commit(message, client, changes, base)
        git, root, branch = self.clone.git, self.clone.directory, self.config.branch
        try:
            await git.run("push", "--quiet", "origin", f"HEAD:refs/heads/{branch}", cwd=root)
        except GitError:
            problem = await self._rejected(done.sha)
            if problem is not None:
                raise SourceError(problem) from None
        await self.mirror.invalidate()  # the next read pulls the new commit
        return self._result(done, done.sha[:10], message, f"Committed {done.sha[:10]} to {branch}.", branch)

    async def _commit(self, subject: str, client: str, changes: list[Change], base: str) -> _Commit:
        """Write clone at origin/<branch> plus the change set as one local, validated commit. Pushes nothing."""
        await self.clone.ensure()
        if self.clone.error is not None or self.clone.head is None:
            raise SourceError(
                f"{self.name}: cannot update the write clone ({self.clone.error or 'no clone'}): the repository is "
                "unreachable, or a git lock file left by an interrupted write blocks it (README)"
            )
        git, root, origin = self.clone.git, self.clone.directory, self.clone.head
        try:
            await git.run("clean", "--quiet", "-f", "-d", "-x", cwd=root)  # leftovers of an aborted write
            if base:
                await self._check_base(base, origin, changes)
            ignore = self.config.ignore + self._schema_ignore(root)
            apply_changes(root, changes, ignore, self.config.max_page_kb)
            await git.run("add", "--all", cwd=root)
            left_out = _paths(await git.run("ls-files", "--others", "--ignored", "--exclude-standard", "-z", cwd=root))
            if left_out:  # validated in the tree but never committed
                raise SourceError(f"{', '.join(left_out)}: excluded by the repository's .gitignore")
            if not await git.run("status", "--porcelain", cwd=root):
                raise SourceError("nothing to change: the pages already look like this")
            await git.run("commit", "--quiet", "-m", subject, "-m", f"Client: {client}", cwd=root)
            sha = (await git.run("rev-parse", "HEAD", cwd=root)).decode().strip()
            changed = _paths(await git.run("diff", "--name-only", "--no-renames", "-z", origin, "HEAD", cwd=root))
        except GitError as exc:
            raise SourceError(f"{self.name}: {exc}; nothing was written") from None
        # git's spelling: on a case-insensitive file system "schema.md" is SCHEMA.md
        excluded = [path for path in changed if is_ignored(path, ignore)]
        if excluded:
            raise SourceError(f"{', '.join(excluded)}: excluded by the wiki's ignore globs and cannot be written")
        return _Commit(sha, changed, await self._validate(root, origin, set(changed)))

    def _schema_ignore(self, root: Path) -> list[str]:
        try:
            return load_schema(root / SCHEMA_FILE).ignore
        except ValidateError as exc:
            raise SourceError(f"{self.name}: cannot write without a valid {SCHEMA_FILE}: {exc}") from None

    async def _check_base(self, base: str, origin: str, changes: list[Change]) -> None:
        git, root = self.clone.git, self.clone.directory
        try:
            await git.run("rev-parse", "--quiet", "--verify", f"{base}^{{commit}}", cwd=root)
        except GitError:
            raise SourceError(f"unknown base commit {base}: read the pages again and pass their meta.commit") from None
        paths = sorted({change.path for change in changes} | {change.to for change in changes if change.to})
        pathspecs = [f":(literal){path}" for path in paths]  # no pathspec magic from page names
        diff = ("diff", "--name-only", "--no-renames", "-z", base, origin, "--", *pathspecs)
        moved = _paths(await git.run(*diff, cwd=root))
        if moved:
            raise SourceError(f"changed since base {base}: {', '.join(moved)}; read them again, then retry")

    async def _validate(self, root: Path, origin: str, changed: set[str]) -> list[Issue]:
        try:
            issues = await asyncio.to_thread(validate_repo, root, origin)
        except ValidateError as exc:
            raise SourceError(f"{self.name}: validation could not run: {exc}") from None
        errors = sum(issue.severity == "error" for issue in issues)
        if errors:
            raise SourceError(_report(f"validation failed with {errors} errors; nothing was written", issues, changed))
        return issues

    async def _rejected(self, sha: str) -> str | None:
        """Why the push of `sha` to the branch failed (it moved, or the remote refused); None if it landed after all."""
        git, root, branch = self.clone.git, self.clone.directory, self.config.branch
        try:
            await git.run("fetch", "--quiet", "origin", cwd=root)
            now = (await git.run("rev-parse", f"refs/remotes/origin/{branch}", cwd=root)).decode().strip()
        except GitError:
            now = self.clone.head
        if now == sha:  # e.g. git timed out after the remote had taken the push
            return None
        if now != self.clone.head:
            return f"{branch} moved while writing; nothing was written, call again"
        return f"the push to {branch} was rejected (write permission or branch protection?); nothing was written"

    def _result(self, done: _Commit, ref: str, title: str, text: str, branch: str, url: str | None = None) -> Envelope:
        if done.issues:
            text += "\n" + _report(f"Validator: {len(done.issues)} warnings or hints.", done.issues, set(done.changed))
        issues = [asdict(issue) for issue in done.issues]
        meta = {"branch": branch, "commit": done.sha[:10], "changed": done.changed, "issues": issues}
        item = Item(ref=ref, content=text, title=title, url=url, meta=meta)
        return Envelope(source=self.name, trust=self.config.trust, items=[item])
```

- [ ] **Step 4: Tests laufen lassen**

Run: `rtk proxy uv run pytest -q tests/sources/wiki/test_write.py tests/sources/wiki/test_repo.py`
Expected: `67 passed` (~13 s: echte git-Aufrufe; auf einem Dateisystem mit Groß-/Kleinschreibung `66 passed, 1 skipped`).

Run: `rtk proxy uv run pytest -q tests/sources/wiki`
Expected: alle grün.

- [ ] **Step 5: Commit**

```bash
/usr/bin/git add src/knowledge_proxy/sources/wiki/write.py src/knowledge_proxy/sources/wiki/pages.py src/knowledge_proxy/sources/wiki/capabilities.py src/knowledge_proxy/sources/wiki/repo.py tests/fakes.py tests/sources/wiki/test_write.py tests/sources/wiki/test_repo.py
/usr/bin/git commit -m "feat(wiki): WikiWriter: validated change sets as pull request or direct commit"
```

---

### Task 6: Tools und Aufbau

**Files:**
- Modify: `src/knowledge_proxy/sources/wiki/capabilities.py`
- Modify: `src/knowledge_proxy/sources/wiki/__init__.py`
- Test: `tests/sources/wiki/test_source.py`, `tests/sources/wiki/test_write.py`

`build` legt bei einem Schreibmodus den Schreib-Klon `$KP_DATA_DIR/wikis/<name>.write` an, mit eigenem `Git`-Runner: dasselbe Token, dazu die Identität `knowledge-proxy`. Die Forge baut `build` aus `FORGES`. `WikiTools` bietet je nach `mode` `<name>_propose` oder `<name>_write` mit Scope `<name>:write` an; die Startprüfung der Scopes (§7) kommt damit ohne Änderung aus. `smoke()` fragt nach einer erfolgreichen Suche die Forge (`check`): Fehler → nicht ok, Warnungen → Warnung. Der Tool-Timeout deckt einen Klon plus Fetch, `ls-remote`, Push, PR und einen Fetch nach einem abgelehnten Push (`CLONE_TIMEOUT + 6 × FETCH_TIMEOUT` = 210 s).

- [ ] **Step 1: Die fehlschlagenden Tests schreiben**

In `tests/sources/wiki/test_source.py` die Imports ergänzen (neu: `FakeForge`, `ForgejoForge`, `IDENTITY`):
```python
import pytest
from fakes import FakeForge
from fastmcp.utilities.tests import asgi_client
```
```python
from knowledge_proxy.sources.wiki.forge import ForgejoForge
from knowledge_proxy.sources.wiki.repo import auth_header
from knowledge_proxy.sources.wiki.write import IDENTITY
```

nach `WEB = …`:
```python
API = "https://git.example/api/v1/repos/tc/facts"
PR_ONLY = {"mode": "pr_only", "token_env": "KP_TEST_WIKI_TOKEN", "forge": {"type": "forgejo", "api_url": API}}
DIRECT = {"mode": "direct_write", "trust": "unverified", "token_env": "KP_TEST_WIKI_TOKEN"}
```

vor `test_build_rejects_invalid_sections`:
```python
@pytest.mark.parametrize(
    ("extra", "write_tool"), [({}, None), (PR_ONLY, "facts_wiki_propose"), (DIRECT, "facts_wiki_write")]
)
def test_write_tools_follow_the_mode(remote, tmp_path, monkeypatch, extra, write_tool):
    monkeypatch.setenv("KP_TEST_WIKI_TOKEN", "tok")
    scopes = {cap.name: cap.scope for cap in make_source(remote, tmp_path, **extra).capabilities()}
    expected = {f"facts_wiki_{verb}": "facts_wiki:read" for verb in ("search", "read", "list")}
    if write_tool:
        expected[write_tool] = "facts_wiki:write"
    assert scopes == expected


def test_build_gives_writes_their_own_clone(remote, tmp_path, monkeypatch):
    monkeypatch.setenv("KP_TEST_WIKI_TOKEN", "tok")
    source = make_source(remote, tmp_path, **PR_ONLY)
    clone, data = source.writer.clone, (tmp_path / "data").absolute()
    assert (clone.directory, clone.ttl) == (data / "wikis" / "facts_wiki.write", 0.0)
    assert source.writer.mirror is source.mirror and clone.git is not source.mirror.git
    assert clone.git._env["GIT_CONFIG_VALUE_0"] == auth_header("tok")  # the source's one token
    assert (clone.git._env["GIT_AUTHOR_NAME"], clone.git._env["GIT_COMMITTER_EMAIL"]) == (IDENTITY[0], IDENTITY[1])
    assert "GIT_AUTHOR_NAME" not in source.mirror.git._env
    assert isinstance(source.forge, ForgejoForge) and source.writer.forge is source.forge
    assert source.forge.api_url == API
    assert make_source(remote, tmp_path).writer is None and make_source(remote, tmp_path).forge is None
```

und vor `test_end_to_end_through_the_mcp_server`:
```python
async def test_smoke_checks_the_forge(remote, tmp_path):
    built = make_source(remote, tmp_path)
    admin = WikiSource(built.name, built.config, built.mirror, forge=FakeForge(warnings=("admin rights",)))
    result = await admin.smoke()
    assert result.ok and result.warnings == ["forge: admin rights"]
    no_push = WikiSource(built.name, built.config, built.mirror, forge=FakeForge(errors=("cannot push",)))
    result = await no_push.smoke()
    assert not result.ok and result.detail == "forge: cannot push"
```

In `tests/sources/wiki/test_write.py` den Import-Block (alles vor `def page(`) ersetzen durch:
```python
import asyncio
import logging
import re
import shutil
import tempfile
from pathlib import Path

import pytest
from fakes import FakeForge
from fastmcp.utilities.tests import asgi_client

from knowledge_proxy.core.auth import CLIENT, ClientRegistry, hash_token
from knowledge_proxy.core.config import AppConfig, ClientConfig, ServerConfig
from knowledge_proxy.core.observability import CallLog
from knowledge_proxy.core.source import SourceError
from knowledge_proxy.interfaces.mcp.server import build_server
from knowledge_proxy.sources.wiki import build
from knowledge_proxy.sources.wiki import write as write_module
from knowledge_proxy.sources.wiki.config import WikiConfig
from knowledge_proxy.sources.wiki.repo import RENAME_LOG_ARGS, Git, GitError, WikiMirror, parse_renames
from knowledge_proxy.sources.wiki.schema import validate_repo
from knowledge_proxy.sources.wiki.write import IDENTITY, Change, WikiWriter, apply_changes
```

und ans Ende anhängen:
```python
async def test_propose_through_the_mcp_server(v2_remote, tmp_path, monkeypatch):
    monkeypatch.setenv("KP_TEST_WIKI_TOKEN", "tok")
    raw = {"type": "wiki", "purpose": "Wiki.", "repo_url": v2_remote.url, "web_url": WEB}
    raw |= {"token_env": "KP_TEST_WIKI_TOKEN", "mode": "pr_only", "forge": FORGE}
    source = build("wiki", raw, AppConfig(ServerConfig(), {}, {"wiki": raw}, tmp_path / "data"))
    source.writer.forge = forge = FakeForge()
    registry = ClientRegistry(
        {
            "laptop": ClientConfig(token_sha256=hash_token("tok-laptop"), scopes=["wiki:read", "wiki:write"]),
            "hermes": ClientConfig(token_sha256=hash_token("tok-hermes"), scopes=["wiki:read"]),
        }
    )
    mcp = build_server([source], registry, CallLog(tmp_path / "calls.jsonl"))
    main = refs(v2_remote)["refs/heads/main"]
    async with asgi_client(mcp, auth="tok-hermes") as client:
        assert "wiki_propose" not in {tool.name for tool in await client.list_tools()}
    async with asgi_client(mcp, auth="tok-laptop") as client:
        changes = [{"op": "put", "path": "homelab/notes.md", "content": NOTES}]
        args = {"title": "Add disk notes", "changes": changes, "description": "The Mini got a disk."}
        result = await client.call_tool("wiki_propose", args)
    [branch] = new_branches(v2_remote)
    assert re.fullmatch(r"kp/laptop/\d{4}-\d{2}-\d{2}-add-disk-notes-[0-9a-f]{4}", branch)
    assert at(v2_remote, branch, "homelab/notes.md") == NOTES
    assert refs(v2_remote)["refs/heads/main"] == main  # main is untouched
    log = v2_remote.git("log", "-1", "--format=%an <%ae>|%cn|%B", branch, cwd=v2_remote.bare)
    assert log.startswith("knowledge-proxy <knowledge-proxy@localhost>|knowledge-proxy|Add disk notes\n")
    assert "Client: laptop" in log
    [pr] = forge.prs
    assert (pr["branch"], pr["base"], pr["title"]) == (branch, "main", "Add disk notes")
    assert pr["body"].startswith("Proposed by client `laptop` through knowledge-proxy.")  # the agent cannot fake it
    assert pr["body"].endswith("Description by the agent:\n\nThe Mini got a disk.")
    assert "`homelab/notes.md`" in pr["body"]
    assert "```\nwarning INDEX homelab/notes.md" in pr["body"]  # linked from no README.md
    item = result.structured_content["items"][0]
    assert item["ref"] == item["url"] == "https://git.example/tc/wiki/pulls/1"
    assert (item["meta"]["branch"], item["meta"]["changed"]) == (branch, ["homelab/notes.md"])
    assert [issue["code"] for issue in item["meta"]["issues"]] == ["INDEX"]
    assert "warning INDEX homelab/notes.md" in item["content"]
```

- [ ] **Step 2: Tests laufen lassen, sie müssen scheitern**

Run: `rtk proxy uv run pytest -q tests/sources/wiki/test_source.py tests/sources/wiki/test_write.py`
Expected: `5 failed, 62 passed`. Betroffen sind `test_write_tools_follow_the_mode` (2 Fälle), `test_build_gives_writes_their_own_clone`, `test_smoke_checks_the_forge` und `test_propose_through_the_mcp_server`. Ohne Writer fehlen Tool und Klon, und `WikiSource` kennt `forge` noch nicht.

- [ ] **Step 3: Implementierung**

`src/knowledge_proxy/sources/wiki/capabilities.py`:

Docstring:
```python
"""Facade tools of one wiki: <name>_search, <name>_read, <name>_list and, with a write mode, <name>_propose or
<name>_write. Tool texts live here."""
```

Imports (`repo` und neu `write`):
```python
from knowledge_proxy.sources.wiki.repo import CLONE_TIMEOUT, FETCH_TIMEOUT, WikiMirror, follow_rename
```
```python
from knowledge_proxy.sources.wiki.write import Change, WikiWriter
```

unter `SYNC_FAILED = …`:
```python
# A first write clones; then fetch, ls-remote, push, the pull request and a fetch after a rejected push.
WRITE_TIMEOUT = CLONE_TIMEOUT + 6 * FETCH_TIMEOUT
CHANGES_HELP = (
    "`changes` is applied in order; each item is one of: {op: 'put', path, content} creates or replaces a whole "
    "page; {op: 'edit', path, old, new} replaces text `old` that must occur exactly once; {op: 'move', path, to} "
    "renames a page; {op: 'delete', path}. "
)
```

`WikiTools.__init__` bekommt den Writer (letzter Parameter, Default `None`; die bestehenden Aufrufe bleiben gültig):
```python
        semantic: Semantic | None,
        writer: WikiWriter | None = None,
    ):
        self.name = name
        self.config = config
        self.mirror = mirror
        self.refresh = refresh  # pulls if due and returns the index of the current HEAD
        self.semantic = semantic
        self.writer = writer  # set exactly when the config has a write mode
```

In `capabilities()` aus `return [` ein `tools = [` machen und nach der schließenden `]` der Liste anhängen (dazu die neue Methode):
```python
        if self.writer is not None:
            tools.append(self._write_capability())
        return tools

    def _write_capability(self) -> Capability:
        n, writer = self.name, self.writer
        rules = (
            f"Read the pages first ({n}_read) and pass meta.commit of that read as `base`: the call fails if a touched "
            "page changed since. Pages need front matter like the existing pages of the same folder (see SCHEMA.md if "
            "present) with `updated` set to today's date (YYYY-MM-DD). The wiki validator runs before anything is "
            f"pushed and reports all findings in one answer. At most {self.config.max_changes} changes per call."
        )
        if self.config.mode == "pr_only":

            async def propose(
                title: str,
                changes: Annotated[list[Change], Field(min_length=1)],
                description: str = "",
                base: str = "",
            ) -> Envelope:
                return await writer.propose(title, changes, description, base)

            text = "Propose a change as a pull request for human review; nothing changes until a human merges it. "
            text += CHANGES_HELP + rules + " Returns the pull request URL."
            return Capability(f"{n}_propose", text, f"{n}:write", propose, timeout=WRITE_TIMEOUT)

        async def write(
            message: str,
            changes: Annotated[list[Change], Field(min_length=1)],
            base: str = "",
        ) -> Envelope:
            return await writer.write(message, changes, base)

        text = "Write a change directly to the wiki: one commit, no review. `message` is the commit message. "
        text += CHANGES_HELP + rules + " Returns the commit."
        return Capability(f"{n}_write", text, f"{n}:write", write, timeout=WRITE_TIMEOUT)
```

`src/knowledge_proxy/sources/wiki/__init__.py`:

Imports:
```python
from knowledge_proxy.sources.wiki.forge import FORGES, Forge
```
```python
from knowledge_proxy.sources.wiki.write import IDENTITY, WikiWriter
```

`WikiSource.__init__`:
```python
    def __init__(
        self,
        name: str,
        config: WikiConfig,
        mirror: WikiMirror,
        semantic: Semantic | None = None,
        writer: WikiWriter | None = None,
        forge: Forge | None = None,
    ):
        self.name = name
        self.config = config
        self.trust = config.trust
        self.purpose = config.purpose
        self.mirror = mirror
        self.semantic = semantic
        self.writer = writer
        self.forge = forge  # `kp smoke` checks the token's rights with it
        self._pages: dict[str, Page] = {}
        self._index: SectionIndex | None = None
        self._head: str | None = None  # HEAD that _pages and _index were built from
        self._started = False
        self._task: asyncio.Task | None = None
        self._tools = WikiTools(name, config, mirror, self.refresh, semantic, writer)
```

In `smoke()` nach dem Hinweis `semantic unavailable …`:
```python
        if self.forge is not None:
            errors, forge_warnings = await self.forge.check()
            if errors:
                return SmokeResult(self.name, False, "forge: " + "; ".join(errors), _ms(started), warnings)
            warnings += [f"forge: {warning}" for warning in forge_warnings]
```

Am Ende von `build` statt `return WikiSource(name, config, mirror, semantic)`:
```python
    forge = FORGES[config.forge.type](config.forge.api_url, token) if config.forge is not None else None
    writer = None
    if config.mode != "read":  # writes go through a clone of their own, never the read mirror (spec §9.6)
        clone_dir, clone_git = data / "wikis" / f"{name}.write", Git(data / "git-home", token, identity=IDENTITY)
        clone = WikiMirror(f"{name} (write)", config.repo_url, config.branch, clone_dir, clone_git, 0.0)
        writer = WikiWriter(name, config, clone, mirror, forge)
    return WikiSource(name, config, mirror, semantic, writer, forge)
```

- [ ] **Step 4: Tests laufen lassen**

Run: `rtk proxy uv run pytest -q tests/sources/wiki/test_source.py tests/sources/wiki/test_write.py`
Expected: `67 passed`.

Run: `rtk proxy uv run pytest -q`
Expected: `520 passed` (~33 s).

- [ ] **Step 5: Commit**

```bash
/usr/bin/git add src/knowledge_proxy/sources/wiki/capabilities.py src/knowledge_proxy/sources/wiki/__init__.py tests/sources/wiki/test_source.py tests/sources/wiki/test_write.py
/usr/bin/git commit -m "feat(wiki): write tools per mode (<wiki>_propose, <wiki>_write) and forge check in smoke"
```

---

### Task 7: Doku (README, Wiki-README, Beispiel-Config)

**Files:**
- Modify: `README.md`, `src/knowledge_proxy/sources/wiki/README.md`, `config.example.toml`

- [ ] **Step 1: `README.md`**

Im Härtungsabschnitt den Block **Forgejo** ersetzen durch:
```markdown
**Forgejo**
- [ ] Wiki repos private.
- [ ] Every token of the proxy belongs to a bot user without admin rights that is a collaborator on
      the wiki repos only (read; write only on wikis with a write `mode`). Forgejo tokens are scoped by
      category (`read:repository`, `write:repository`), not by repository: the bot's collaborator
      rights draw the line. One `token_*` per source; sources may share a token file; one bot per
      wiki if wikis must stay apart. A token of your own account reads all your private repos: replace it.
- [ ] `main` of the facts wiki (`pr_only`) protected: no push, merge only after your approval (the bot
      cannot merge its own pull requests), later the validator as status check.
- [ ] `main` of the agent wiki (`direct_write`): push allowed for the bot, no force push, no deletion.
- [ ] `kp smoke` with `forge` set: bot user without push right → error, with admin right → warning. It
      sees the user's rights, not the token's scope: the first pull request (or commit) shows a token
      without `write:repository`.
```

Unter „Operations notes“, Punkt **Call log**: `It contains the queries (tool arguments) per client, never the results.` wird zu:
```markdown
It contains the queries (tool arguments, strings cut to 200 characters) per client, never the results.
```

Vor `## Upgrading an upstream deliberately` einen Abschnitt einfügen:
```markdown
## Wiki write tools

Off by default. A wiki gets write tools only with `mode` in its source section **and** for clients
with the scope `<wiki>:write` (spec §9.6):

- `mode = "pr_only"` → `<wiki>_propose(title, changes, description, base)`: one commit on a new
  branch `kp/<client>/<date>-<slug>-<hex>`, then a pull request on the `forge`
  (`forge = { type = "forgejo", api_url = "https://<host>/api/v1/repos/<owner>/<repo>" }`). Nothing
  changes on `main` until you merge.
- `mode = "direct_write"` → `<wiki>_write(message, changes, base)`: one commit pushed to the branch of
  an agent wiki; needs `trust = "unverified"` (or `external`).

`changes` is a list of `put` (whole page), `edit` (`old` → `new`, `old` exactly once), `move` and
`delete`; at most `max_changes` (20) per call, every changed page at most `max_page_kb` (100 KB).
Paths matching `ignore` (source or `wiki-schema.toml`, in any spelling) or the repository's `.gitignore`
are never written, nor is `wiki-schema.toml`.
`base` (the `commit` of a read) refuses a change to a page that changed since. Before any push the
validator runs on the change (`--changed-since` semantics): errors block and come back in one answer,
warnings come along (and into the pull request). The token of the source needs `write:repository`.

Writes go through `$KP_DATA_DIR/wikis/<name>.write`, a clone of its own (never the read mirror), one
at a time per wiki. A client that gives up does not stop a write: it finishes and lands in the log.
Like the mirror, a write killed by a server stop can leave a git lock file there
(`.git/index.lock`): remove it by hand if writes keep failing.
```

- [ ] **Step 2: `src/knowledge_proxy/sources/wiki/README.md`**

Die ersten beiden Sätze ersetzen durch:
```markdown
Adapter for a Markdown wiki in a git repository (e.g. Forgejo). One `[sources.<name>]` section with
`type = "wiki"` per wiki. Read tools always; write tools only with `mode` (see "Write tools").
```

In der Tool-Tabelle nach der Zeile `<name>_list` zwei Zeilen ergänzen:
```markdown
| `<name>_propose(title, changes, description="", base="")` | `mode = "pr_only"`, scope `<name>:write`: pull request URL, branch, commit, changed paths, validator issues |
| `<name>_write(message, changes, base="")` | `mode = "direct_write"`, scope `<name>:write`: commit, changed paths, validator issues |
```

und ans Ende anhängen:
```markdown
## Write tools

`write.py` (spec §9.6). `WikiWriter` works in its own clone `$KP_DATA_DIR/wikis/<name>.write` (a second
`WikiMirror` with TTL 0 and a `Git` runner whose commits are by `knowledge-proxy`), one write at a time
per wiki (`asyncio.Lock`), shielded like the sync. Per call:

1. Check the input without git: client identity (`core.auth.CLIENT`), one-line `title`/`message`,
   `max_changes`, page paths as for `read`, no NUL, `base` as 7–40 hex characters.
2. `ensure()` (fetch, `reset --hard origin/<branch>`), then `clean -fdx`.
3. With `base`: refuse if a touched path differs between `base` and `origin/<branch>`.
4. `apply_changes`: in order, refuses ignored paths (source `ignore` plus `wiki-schema.toml` `ignore`),
   symlinks on the way and pages above `max_page_kb`; reads and writes bytes (line endings stay).
5. `git add --all`; a file the repository's `.gitignore` leaves out → refused (it would be validated but
   not committed); nothing staged → "nothing to change". Commit with the trailer `Client: <client>`.
6. The changed paths in git's spelling must not match an ignore glob (on a case-insensitive file system
   `schema.md` is `SCHEMA.md`). Then `validate_repo(clone, changed_since=<origin/<branch>>)`; errors →
   `SourceError` listing every issue (at most 50 lines; pages outside the change marked "(not in your change)").
7. `pr_only`: `ls-remote` must not know the new branch; push `HEAD:refs/heads/kp/…`; `forge.open_pr`
   (body: client, changed pages, validator warnings, then the agent's description).
   `direct_write`: push `HEAD:refs/heads/<branch>`; afterwards the read mirror is due at once
   (`invalidate` waits for a sync in flight). On a failed push one fetch tells "landed after all" (e.g. a
   timeout after the remote took it) from "moved while writing" and "rejected (permission or protection?)".

No force push, no ref deletion; every refspec is built in `write.py`. `forge.py` holds the `Forge`
protocol and `FORGES = {"forgejo": ForgejoForge}`: `open_pr` (`POST {api_url}/pulls`) and `check`
(`GET {api_url}` → `permissions` of the token's user, not the token's scope; no `push` is an error, `admin`
a warning in `kp smoke`), with
`Authorization: token …`, no redirects, 15 s timeout and generic errors.
```

- [ ] **Step 3: `config.example.toml`**

Kommentar über `[clients.hermes]`:
```toml
# Scopes: "<source>:read"; "<wiki>:write" only for a wiki with a write `mode`. Unknown scopes stop the server.
```

In `[sources.facts_wiki]` die Zeile `token_file` ersetzen durch:
```toml
token_file = "/run/secrets/facts_wiki_token"   # read:repository (write:repository with a write mode); bot user
```

und die letzte Zeile der Datei (`ignore = …`) ersetzen durch (alles Weitere ist neu):
```toml
ignore = ["skill/**", "_*.md", "**/_*.md"]     # not indexed, not listed, never written (still readable by path)
# Write tools (spec §9.6, README "Wiki write tools"), off by default. pr_only: agents propose changes as
# pull requests, you merge; the token then needs write:repository, clients the scope "facts_wiki:write".
# mode = "pr_only"
# forge = { type = "forgejo", api_url = "https://git.example.com/api/v1/repos/tcgoellnitz/facts" }
# max_changes = 20                             # changes per call
# max_page_kb = 100                            # size of every changed page

# An agent wiki: agents write directly (one commit per call, no review), so its trust is unverified.
# The repository needs a wiki-schema.toml; without one every write is refused.
# [sources.agent_wiki]
# type = "wiki"
# purpose = """Notes written by agents without human review: observations, working notes, \
# intermediate results. Unverified: confirm in facts_wiki or with the user before relying on it."""
# repo_url = "https://git.example.com/tcgoellnitz/agent-wiki.git"
# web_url = "https://git.example.com/tcgoellnitz/agent-wiki/src/branch/main/"
# token_file = "/run/secrets/agent_wiki_token"  # write:repository
# trust = "unverified"                          # direct_write needs unverified or external
# mode = "direct_write"
# forge = { type = "forgejo", api_url = "https://git.example.com/api/v1/repos/tcgoellnitz/agent-wiki" }  # optional: kp smoke checks the token's rights
```

- [ ] **Step 4: Prüfen**

Run: `rtk proxy uv run pytest -q tests/test_example_config.py`
Expected: `1 passed`.

Die auskommentierten Beispiele lesen: Ohne die Kommentarzeichen sind `facts_wiki` (mit `mode`, `forge`, Grenzen) und `agent_wiki` gültige Sektionen (im Prototyp mit `WikiConfig` geprüft).

- [ ] **Step 5: Commit**

```bash
/usr/bin/git add README.md src/knowledge_proxy/sources/wiki/README.md config.example.toml
/usr/bin/git commit -m "docs: wiki write tools (README, wiki README, example config, hardening)"
```

---

### Task 8 (User, manuell): Forgejo und Inbetriebnahme

Nach dem Merge im Haupt-Checkout; `kp serve` in Terminal.app, nicht aus einem Worktree. Claude fasst weder Tokens noch die Forgejo-Einstellungen an.

- [ ] **Step 1: Bot-User und Token**
  - Bot-User ohne Adminrechte anlegen.
  - Den Bot als Collaborator mit **Schreibrecht** auf `facts` und dem Agenten-Wiki eintragen, auf weitere nur lesbare Wikis mit Leserecht.
  - Token des Bots mit `write:repository` erzeugen; es ersetzt das heutige Lese-Token der Wikis (§15: gehört dieses deinem Hauptkonto, liest es alle deine privaten Repos).
- [ ] **Step 2: Agenten-Wiki anlegen**
  - Privates Repo `agent-wiki` mit `main`.
  - Mindestens diese `wiki-schema.toml` (ohne sie lehnt das Tool jedes Schreiben ab):
    ```toml
    base = 1
    ignore = ["**/_*.md"]

    [frontmatter]
    type = "object"
    required = ["type", "updated"]
    additionalProperties = false
    [frontmatter.properties]
    type = { enum = ["note"] }
    updated = { type = "string", format = "date" }
    status = { enum = ["draft", "stable"] }
    tags = { type = "array", items = { type = "string" } }

    [types.note]
    paths = ["**"]
    ```
  - Dazu eine `README.md` mit H1. Seiten, die keine README verlinkt, ergeben nur `INDEX`-Warnungen.
- [ ] **Step 3: Branch Protection**
  - `facts` `main`: Push gesperrt, Merge nur mit deiner Freigabe.
  - `agent-wiki` `main`: Push für den Bot erlaubt, Force-Push und Löschen gesperrt.
- [ ] **Step 4: Config**
  - `[sources.facts_wiki]`: `mode = "pr_only"`, `forge = { type = "forgejo", api_url = "https://git.example.com/api/v1/repos/tcgoellnitz/facts" }`, `token_*` auf das Bot-Token.
  - `[sources.agent_wiki]` nach dem auskommentierten Beispiel in `config.example.toml`.
  - Für den Client, der schreiben soll (z. B. `laptop`): `facts_wiki:write`, `agent_wiki:read`, `agent_wiki:write`.
  - Hermes vorerst ohne `:write`.
- [ ] **Step 5: `kp smoke`**
  - Erwartet: beide Wikis ok, keine `forge:`-Warnung.
  - `forge: … admin rights` → Bot-Rechte prüfen; `forge: the token's user cannot push` → Collaborator-Recht prüfen.
  - `kp smoke` sieht nur die Rechte des Bot-Users, nicht den Scope des Tokens: Ob das Token `write:repository` hat, zeigt erst Step 6 bzw. 7 (ohne den Scope: „push … rejected“).
- [ ] **Step 6: Probe-PR** über Claude Code (`kp serve` läuft):
  - Eine harmlose Änderung mit `facts_wiki_propose`; erwartet: PR in Forgejo auf Branch `kp/laptop/<datum>-…`, `main` unverändert, Validator-Warnungen im PR-Text.
  - Danach den PR **schließen, nicht mergen**, und den Branch von Hand löschen (die Facade löscht nie).
  - Gegenprobe: Ein `edit` mit `base` aus einem älteren `facts_wiki_read` auf eine inzwischen geänderte Seite wird abgelehnt („changed since base“).
- [ ] **Step 7: Probe-Commit** mit `agent_wiki_write`: eine Notiz anlegen. Erwartet: Commit von `knowledge-proxy` auf `main`, `agent_wiki_read` liefert die Seite sofort.
- [ ] **Step 8: Sichtbarkeit**
  - Ein Client ohne `:write` (z. B. `hermes`) sieht weder `facts_wiki_propose` noch `agent_wiki_write`.
  - Im Call-Log sind lange Argumente gekürzt (`…(+N)`).

---

### Task 9: Abschluss

- [ ] **Step 1:** Abschnitt „Abweichungen nach Review“ am Ende dieses Plans: was der Code anders macht als der Plan-Text (Review-Funde, Testzahlen, Laufzeit der Suite).
- [ ] **Step 2:** Spec (§9.6 und Umgebung), README und Wiki-README dem Code nachziehen, falls Reviews etwas geändert haben.
- [ ] **Step 3:** Übergabe `docs/superpowers/plans/2026-10-05-plan-1-handoff.md`:
  - Abschnitt „Stand Plan 4“ mit Suite-Zahl und Merkpunkten aus Task 8.
  - Unter „Nächste Schritte“: als Nächstes LightRAG (Etappe 2).
- [ ] **Step 4:** Commit; der Merge nach `main` und der Push nach Forgejo laufen über den User.

---

## Abweichungen nach Review (Umsetzung 2026-10-12)

Umgesetzt auf `claude/quizzical-curie-4fb9f8` (Worktree, Basis `main` = `512848d`, 442 passed, 24,3 s) wie unter
„Arbeitsweise“ oben, mit zwei Änderungen: Spec-Review mit Sonnet statt Haiku (Freigabe des Users: „besseres Model
wo sinnvoll“), Code-Review Opus für Task 1–6 und Sonnet für die Doku (Task 7); beide Reviews liefen parallel,
danach Fixes an denselben Implementer und ein Re-Review nur der Fixes. Abschluss-Review des ganzen Branches (Opus):
keine Sicherheitslücke, Urteil „with fixes“, eine Fix-Welle. Der Code im Branch ist maßgeblich, nicht der
Plan-Text oben; Spec, README, Wiki-README und Beispiel-Config folgen dem Code. Testzahlen: geplant Ende Task 6
**520**, tatsächlich 546 nach Task 6 samt Fix-Runden (~36 s), nach der Fix-Welle des Abschluss-Reviews **550
passed** (~37 s); die „Expected“-Zahlen oben stimmen deshalb nicht. Zwei Tests (Ignore-Globs und `base`-Prüfung
in anderer Schreibweise) tragen `skipif`: Sie laufen nur auf einem Dateisystem ohne Groß-/Kleinschreibung (macOS)
und werden im Linux-Container übersprungen.

**Aus den Reviews, pro Task (Details in den Commits):**
- **Task 1** (`1a00c7c`, Fix `cc56777`): Der Job-Test ruft zwischen Abholschein und Abholung einen anderen Client
  auf (mit den Plan-Tests wäre auch eine globale Variable statt der ContextVar grün gewesen). `_shorten` kürzt auch
  Schlüssel, mit Type-Hints und eigenem Unit-Test (verschachtelt, Grenze 200/201, Eingabe unverändert).
- **Task 2** (`f64bf70`, Fix `40f4241`): `open_pr` und `check` fangen `Exception` (eine `api_url` mit kaputtem Port
  warf `httpx2.InvalidURL`: Der gepushte Branch hätte seine Meldung verloren, `check()` hätte geworfen);
  `asyncio.timeout(TIMEOUT)` begrenzt den ganzen Request (eine tröpfelnde Forge hielt sonst den Schreib-Lock); die
  ersten 300 Zeichen der Forge-Antwort stehen im Log. Tests für eine unbrauchbare `api_url` und `permissions: null`.
- **Task 3** (`fefb2a6`, Fix `869a569`): URLs brauchen einen Host (`https:///<token>@host/…` umging
  `_no_credentials`; git las die Userinfo und schrieb sie ungeschwärzt in Fehlertexte und `.git/config`); `api_url`
  ohne Query und Fragment (ein `?access_token=` wäre bei jedem Fehler ins Log gegangen); Positivfälle
  `direct_write` mit `external` und mit `forge`.
- **Task 4** (`e32d309`, Fixes `46426c3`, `557b1b0`):
  - **Kritisch:** Auf APFS kam `.Git/…` an `page_path` vorbei und schrieb ins `.git` des Schreib-Klons (`clean
    -fdx` räumt das nicht; danach scheiterte jeder Fetch). `page_path` lehnt `.git` jetzt in jeder Schreibweise ab,
    auch für `read`, dazu Steuerzeichen (ein `\n` brach im PR-Text aus der Liste aus).
  - `_target` prüft selbst per `page_path` und lehnt nicht normalisierte Pfade ab: `apply_changes` bleibt auch
    ohne die Vorprüfung der Tools im Klon.
  - Ein äußeres `except OSError` gibt „cannot apply (…)“ mit Index (vorher eine rohe `OSError` bei zu langen
    Namen oder fehlenden Rechten); `NotADirectoryError` → „no such page“.
  - „Genau einmal“ zählt überlappende Treffer (zwei `find`, linear; Meldung „occurs more than once“ statt einer
    Anzahl). Der erste Fix per Regex-Lookahead war quadratisch (2,2 s pro 100-KB-Edit auf der Event-Loop) und fiel
    erst im Re-Review auf.
  - Pfade in Meldungen auf 200 Zeichen gekürzt; Test für die `Change`-Validierung.
- **Task 5** (`54cf9b9`, Fixes `87d00be`, `69a68f2`):
  - Geänderte Seiten im PR-Text in einem Codeblock (über Backticks ließ sich sonst Inline-Markdown wie „approved
    by tc“ in den Teil der Facade schreiben).
  - Ehrliche Push-Ergebnisse: `pr_only` prüft nach einem Push-Fehler per `ls-remote`, ob der Branch mit genau dem
    Commit angekommen ist, und öffnet dann trotzdem den PR (sonst „branch … may exist“ bzw. „nothing was
    written“); `direct_write` zählt einen Commit als gelandet, wenn er Vorfahr von `origin/<branch>` ist; scheitert
    der Fetch dafür, „could not check …“.
  - Die `base`-Prüfung läuft zusätzlich nach dem Commit mit git's Schreibweise der Pfade (auf APFS umging
    `homelab/HOST.md` den Schutz für `homelab/host.md`).
  - Fehlertexte ohne absolute Server-Pfade (`_local`; `clone.error` nur ins Log).
  - Titel, Commit-Nachricht und Pfade ohne Steuer- und Formatzeichen (Unicode Cc, Cf, Cs, Zl, Zp;
    `has_hidden_characters` in `pages.py`). Der erste Fix nahm `isprintable()`, das auch NBSP und U+202F ablehnte.
  - Log nach jedem bestätigten Push (Branch, SHA), Warnung bei einem unbestätigten.
  - `work.close()`, wenn ein Schreibvorgang schon vor dem Lock abgebrochen wird (keine „never awaited“-Warnung).
  - `SectionIndex` öffnet SQLite mit `check_same_thread=False` (die GC im `to_thread`-Worker des Validators gab
    eine Warnung).
- **Task 6** (`3fe6faa`, Fixes `ad156d1`, `6756c89`): Der Tool-Text sagt, dass ein Timeout den Schreibvorgang nicht
  stoppt. MCP-Test für `<wiki>_write`, auch mit veraltetem `base`; der Sichtbarkeitstest prüft die genaue
  Tool-Menge.
- **Task 7** (`906e03c`): Doku wie im Plan; die 12 Funde des Doku-Reviews sind in Task 9 eingearbeitet.
- **Abschluss-Review, Fix-Welle** (`0a5f9a5`):
  - Sieht der Schreib-Klon einen neueren Stand als der Lese-Spiegel, ist der Spiegel sofort fällig („read them
    again“ lief sonst bis zu `pull_ttl` ins Leere; ein Agent ohne `base` hätte eine gerade gemergte Änderung
    überschrieben).
  - NUL in `description` abgelehnt (die Forge lehnte sie sonst erst nach dem Push ab). Pfadfehler nennen
    `changes[i]`. Ein abgelehnter `pr_only`-Push nennt wie `direct_write` „(write permission or branch
    protection?)“.
  - Die Agent-Texte verlangen nichts Unmögliches mehr (kein „open it by hand“, kein „check the open pull
    requests“): Der Agent sagt dem User Bescheid bzw. liest erst und fragt vor einem zweiten Vorschlag.
  - „… and N more“ auch im PR-Text; Test für die Log-Warnung.
- **Task 9:** Spec (§9.2, §9.4, §9.6, §12, §15, §16, §19), README, Wiki-README, Beispiel-Config (Client mit
  Write-Scope als Kommentar) und Modul-Docstring folgen dem Code.

**Bewusst nicht übernommen** (geprüft; Triage des Abschluss-Reviews: kann warten oder entfällt):
- Call-Log: keine Grenze für Listenlänge und Tool-Namen (es rufen nur authentifizierte Clients).
- `invalidate()` lässt einen gelandeten `direct_write` auf einen laufenden Lese-Sync warten (verlangt die Spec;
  höchstens 120 s gegen 210 s Tool-Timeout).
- Ein Schreibvorgang beim Server-Stopp läuft über das Ende der Lifespan hinaus (Plan-Entscheidung, Spec §16.19;
  der Push steht jetzt mit Branch und SHA im Log).
- Kein `maxItems` im Tool-Schema (FastMCP löst die Annotation gegen die Modul-Globals auf); `_normalized` setzt
  `max_changes` vor jeder git-Arbeit durch.
- Kleinkram: Forge-Antworttext per `%s` im Log; `escape.md` der Test-Fixtures zeigt auf die gemeinsame Vorlage;
  eine Umbenennung nur in Groß-/Kleinschreibung wird auf APFS abgelehnt; `load_pages` indiziert Namen mit
  Steuerzeichen; die Ablehnung von „/ a.md“ nennt „ a.md“; der Ablehnungsgrund in `test_wiki_rejects` ist nicht
  festgenagelt.

**Umfang:** `write.py` 365 nicht-leere Zeilen, `forge.py` 60; im ganzen Paket rund 600 hinzugefügte nicht-leere
Zeilen (Spec-Budget §19: ~350). Das Mehr steckt in den Review-Fixes (ehrliche Push-Ergebnisse, Pfad- und
Zeichenprüfungen, Fehlertexte), nicht in Extras.

**Task 8 (User):** erledigt am 2026-10-12, alle Proben bestanden (Details in der Übergabe unter „Stand Plan 4“).
Abweichungen vom Task-Text: Der schreibende Client ist `desktop` (Claude Desktop samt Code-Tab, `wait = "40s"`),
nicht `laptop` (entfernt); die Branches heißen daher `kp/desktop/…`. Das Agenten-Wiki gehört dem Bot-User `Karl`
(`Karl/agent-wiki`), dessen Token auf die beiden Wiki-Repos beschränkt ist; `[sources.agent_wiki]` ohne `forge`.
Die `wiki-schema.toml` des Agenten-Wikis hat zusätzlich `"SCHEMA.md"` in `ignore`, und das Repo hat eine
`SCHEMA.md` mit dem Seitenformat (auf sie verweisen die Tool-Beschreibungen).
