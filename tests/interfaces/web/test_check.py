""""Check" on the page Sources and its forms: a source's smoke test or a `[semantic]` probe runs in the app, and the
panel under the page's head shows its result and the log lines of the check itself, foreign texts in full even with
`log_queries` off (a check sends only fixed probe texts), never a line of another call running at the same time."""

import asyncio
import logging
import re
from pathlib import Path

import httpx2
from fakes import FakeSource

from thalamus.core.capability import Capability
from thalamus.core.privacy import HIDDEN, detail
from thalamus.core.semantic import SemanticConfig, TeiClient
from thalamus.core.source import SmokeResult
from thalamus.interfaces.web import check

TOML = """\
[server]
port = 8700

[wikis.w]
web_url = "https://g.x/a/w"
forge = "forgejo"

[sources.facts_wiki]
wiki = "w"
purpose = "Facts."

[sources.off]
wiki = "w"
purpose = "Switched off."
enabled = false
"""
SEMANTIC = '\n[semantic]\nembed_url = "http://tei:8080/v1/embeddings"\nrerank_url = "http://llama:8081/v1/rerank"\n'
log = logging.getLogger("thalamus.sources.fake")


class CheckSource(FakeSource):
    """A source whose smoke() is `smoke(source)`, a coroutine function the test sets; its tool's timeout
    `timeout`."""

    def __init__(self, name, purpose, smoke, timeout):
        super().__init__(name, purpose=purpose)
        self._smoke = smoke
        self.timeout = timeout
        self.smoked = 0

    def capabilities(self):
        echo = super().capabilities()[0].handler
        return [Capability(f"{self.name}_echo", "Echo.", f"{self.name}:read", echo, timeout=self.timeout)]

    async def smoke(self):
        self.smoked += 1
        return await self._smoke(self)


async def _ok(source):
    return SmokeResult(source.name, True, "ok", 12)


def _builders(smoke=_ok, timeout=10.0, built=None):
    def build(name, section, app):
        source = CheckSource(name, section.get("purpose", "Fake."), smoke, timeout)
        if built is not None:
            built[name] = source
        return source

    return {"wiki": build, "hindsight": build, "lightrag": build}


async def _open(make_web, login, toml=TOML, **kwargs):
    state, client = await make_web(toml=toml, builders=_builders(**kwargs))
    await login(client, state)
    return state, client


async def _finished(state, client) -> str:
    """The panel once the check has ended."""
    await state.check.task
    return (await client.get("/check")).text


async def test_check_source_shows_smoke_line(make_web, login, post):
    state, client = await _open(make_web, login)
    r = await post(client, "/check/source/facts_wiki", {"back": "/sources"})
    assert r.status_code == 303 and r.headers["location"] == "/sources"
    panel = await _finished(state, client)
    assert "OK   facts_wiki" in panel and "12 ms  ok" in panel and "passed" in panel
    assert "hx-get" not in panel and 'id="check-out"' in panel
    assert 'data-card="check"' in (await client.get("/sources")).text

    async def fail(source):
        return SmokeResult(source.name, False, "upstream down", 3)

    state, client = await _open(make_web, login, smoke=fail)
    await post(client, "/check/source/facts_wiki", {"back": "/sources"})
    panel = await _finished(state, client)
    assert "FAIL facts_wiki" in panel and "upstream down" in panel and "failed" in panel
    assert '<details class="run-out" open>' in panel


async def test_check_output_has_full_error_text_without_switch(make_web, login, post):
    async def smoke(source):
        log.warning("upstream failed: %s", detail("upstream said q_probe"))
        return SmokeResult(source.name, False, "upstream failed", 5)

    state, client = await _open(make_web, login, smoke=smoke)
    await post(client, "/check/source/facts_wiki", {"back": "/sources"})
    panel = await _finished(state, client)
    assert "WARNING thalamus.sources.fake: upstream failed: upstream said q_probe" in panel
    assert detail("q") == HIDDEN  # outside the check the switch holds


async def test_check_does_not_capture_other_calls(make_web, login, post):
    entered, release = asyncio.Event(), asyncio.Event()

    async def smoke(source):
        entered.set()
        await release.wait()
        log.warning("check line")
        return SmokeResult(source.name, True, "ok")

    state, client = await _open(make_web, login, smoke=smoke)
    await post(client, "/check/source/facts_wiki", {"back": "/sources"})
    await entered.wait()

    async def other_call():
        log.warning("another call: q_secret")

    await asyncio.create_task(other_call())
    log.warning("the test's own: q_secret")
    running = (await client.get("/check")).text
    assert 'hx-trigger="every 1s"' in running and 'data-check="running"' in running
    release.set()
    panel = await _finished(state, client)
    assert "check line" in panel and "q_secret" not in panel


async def test_task_started_by_a_check_is_no_part_of_it_after_it_ended(make_web, login, post):
    """A task smoke() starts that lives on (a wiki's index fill) hides foreign texts again once the check ended, and
    its lines stay out of the next check's panel."""
    late_go, second_entered, second_go = asyncio.Event(), asyncio.Event(), asyncio.Event()
    lingering, said = [], []

    async def late():
        await late_go.wait()
        said.append(detail("q_late"))
        log.warning("late: %s", detail("q_late"))

    async def smoke(source):
        if not lingering:
            lingering.append(asyncio.create_task(late()))
        else:
            second_entered.set()
            await second_go.wait()
        return SmokeResult(source.name, True, "ok")

    state, client = await _open(make_web, login, smoke=smoke)
    await post(client, "/check/source/facts_wiki", {"back": "/sources"})
    await _finished(state, client)
    await post(client, "/check/source/facts_wiki", {"back": "/sources"})
    await second_entered.wait()
    late_go.set()
    await lingering[0]
    second_go.set()
    panel = await _finished(state, client)
    assert said == [HIDDEN] and "late:" not in panel and "q_late" not in panel


async def test_one_check_at_a_time(make_web, login, post):
    entered, release = asyncio.Event(), asyncio.Event()
    built = {}

    async def smoke(source):
        entered.set()
        await release.wait()
        return SmokeResult(source.name, True, "ok")

    state, client = await make_web(toml=TOML, builders=_builders(smoke=smoke, built=built))
    await login(client, state)
    await post(client, "/check/source/facts_wiki", {"back": "/sources"})
    await entered.wait()
    first = state.check
    r = await post(client, "/check/source/facts_wiki", {"back": "/sources/source/facts_wiki"})
    assert r.status_code == 303 and r.headers["location"] == "/sources/source/facts_wiki"
    assert state.check is first and built["facts_wiki"].smoked == 1
    release.set()
    await _finished(state, client)
    await post(client, "/check/source/facts_wiki", {"back": "/sources"})  # once it ended, the next one runs
    await _finished(state, client)
    assert state.check is not first and built["facts_wiki"].smoked == 2


async def test_check_semantic_probes_both(make_web, login, post, fake_tei, monkeypatch):
    def client_on_fake(section, base=None):
        return TeiClient(SemanticConfig(**section), transport=httpx2.MockTransport(fake_tei.handler))

    monkeypatch.setattr(check, "semantic_client", client_on_fake)
    state, client = await _open(make_web, login, TOML + SEMANTIC)
    r = await post(client, "/check/semantic", {"back": "/sources/search"})
    assert r.status_code == 303 and r.headers["location"] == "/sources/search"
    panel = await _finished(state, client)
    assert "OK   embeddings" in panel and "OK   reranker" in panel and "passed" in panel
    assert fake_tei.count("embed") == 1 and fake_tei.count("rerank") == 1
    assert fake_tei.bodies[0]["input"] == ["thalamus check"]
    assert 'data-card="check"' in (await client.get("/sources/search")).text

    fake_tei.down.add("rerank")
    await post(client, "/check/semantic", {"back": "/sources"})
    panel = await _finished(state, client)
    assert "OK   embeddings" in panel and "FAIL reranker" in panel and "failed" in panel
    line = next(line for line in panel.splitlines() if "WARNING thalamus.core.semantic: tei rerank failed:" in line)
    assert "503 Service Unavailable" in line  # the log line, whole: the upstream's error text


async def test_check_timeout_fails(make_web, login, post, monkeypatch):
    async def hang(source):
        await asyncio.Event().wait()

    monkeypatch.setattr(check, "MARGIN", 0.05)
    state, client = await _open(make_web, login, smoke=hang, timeout=0.05)
    await post(client, "/check/source/facts_wiki", {"back": "/sources"})
    panel = await _finished(state, client)
    assert state.check.state == "fail" and "FAIL facts_wiki" in panel and "timed out" in panel


async def test_back_only_local_pages(make_web, login, post):
    state, client = await _open(make_web, login)
    for back in ("https://example.org", "//example.org/sources", "/log", ""):
        r = await post(client, "/check/source/facts_wiki", {"back": back})
        assert r.status_code == 303 and r.headers["location"] == "/sources", back
        await state.check.task
    assert (await post(client, "/check/source/off", {"back": "/sources"})).status_code == 404
    assert (await post(client, "/check/semantic", {"back": "/sources"})).status_code == 404  # not set up


async def test_sources_rows_have_check_buttons(make_web, login):
    _, client = await _open(make_web, login)
    page = (await client.get("/sources")).text
    assert 'action="/check/source/facts_wiki"' in page and 'action="/check/source/off"' not in page
    assert 'action="/check/semantic"' not in page and 'data-card="check"' not in page  # no check yet
    assert 'action="/check/connection/wikis/w"' in (await client.get("/sources/connections")).text

    _, client = await _open(make_web, login, TOML + SEMANTIC)
    page = (await client.get("/sources/search")).text
    assert page.count('action="/check/') == 1 and 'action="/check/semantic"' in page  # [search_all] has none


async def test_panel_has_the_hooks_of_app_js(make_web, login, post):
    """app.js keeps the output open across the poll, holds the poll while text in the panel is selected, its "Copy"
    is in use or its "Output" pressed, and says a new state in the live region beside the panel while the check runs:
    it finds the panel by its id, the output by its class, the state by data-state and the region by its id."""
    script = (Path(check.__file__).parent / "static" / "app.js").read_text(encoding="utf-8")
    assert 'getElementById("check")' in script and '"#check details.run-out"' in script
    assert '"#check [data-copy]:hover"' in script and '"#check [data-copied]"' in script
    assert '"#check details.run-out > summary"' in script
    assert 'getElementById("check-live")' in script and '"#check [data-state]"' in script
    entered, release = asyncio.Event(), asyncio.Event()

    async def smoke(source):
        entered.set()
        await release.wait()
        return SmokeResult(source.name, True, "ok")

    state, client = await _open(make_web, login, smoke=smoke)
    await post(client, "/check/source/facts_wiki", {"back": "/sources"})
    await entered.wait()
    running = (await client.get("/check")).text
    assert '<section class="card run" id="check"' in running and '<details class="run-out">' in running
    assert 'hx-get="/check"' in running
    page = (await client.get("/sources")).text
    state_text = re.search(r'<div class="run-state" data-state>([^<]*)</div>', page).group(1)
    live = f'<div class="sr" id="check-live" role="status" aria-live="polite">{state_text}</div>'
    assert state_text.startswith("running · started ") and live in page
    release.set()
    await _finished(state, client)
    assert 'id="check-live"' not in (await client.get("/sources")).text  # only while the check runs


async def test_check_on_a_refused_form_returns_to_its_tab(make_web, login, post):
    """A refused POST shows the tab under the POST's path: "Check" there still goes back to the tab."""
    state, client = await _open(make_web, login, TOML + SEMANTIC)
    r = await post(client, "/settings/semantic", {"adv.embed_url": "", "embed_token_mode": "none"})
    assert r.status_code == 400
    assert 'action="/check/semantic"><input type="hidden" name="back" value="/sources/search">' in r.text


HS_LR = """\
[hindsight.mini]
url = "http://hs:8888"
token_env = "HS_KEY"

[hindsight.idle]
url = "http://idle:8888"

[sources.memory]
hindsight = "mini"
bank = "knowledge"
purpose = "Memory."

[lightrag.books]
url = "http://lr:9621"
token_env = "LR_KEY"
"""


async def test_check_connection_probes_hindsight_mcp_and_lightrag(make_web, login, post, monkeypatch):
    from thalamus.interfaces.web import connection_check

    asked = []

    async def contract(self):
        asked.append((self._url, self._token))
        if self._token != "hs-secret":
            raise RuntimeError("Client error '401 Unauthorized'")
        return {"server_version": "x", "tools": {"recall": {}, "reflect": {}, "retain": {}}}

    def handler(request):
        assert request.headers.get("x-api-key") == "lr-secret"
        return httpx2.Response(200, json={"documents": [], "pagination": {}})

    monkeypatch.setattr(connection_check.HindsightUpstream, "contract", contract)
    monkeypatch.setattr(connection_check, "TRANSPORT", httpx2.MockTransport(handler))
    monkeypatch.setenv("HS_KEY", "hs-secret")
    monkeypatch.setenv("LR_KEY", "lr-secret")
    state, client = await _open(make_web, login, TOML + HS_LR)
    page = (await client.get("/sources/connections")).text
    assert 'action="/check/connection/hindsight/mini"' in page and 'action="/check/connection/lightrag/books"' in page
    r = await post(client, "/check/connection/hindsight/mini", {"back": "/sources/connections"})
    assert r.status_code == 303 and r.headers["location"] == "/sources/connections"
    panel = await _finished(state, client)
    assert state.check.state == "ok" and "Check: [hindsight.mini]" in panel and "MCP of bank knowledge: 3 tools" in panel
    assert asked == [("http://hs:8888/mcp/knowledge/", "hs-secret")]  # the bank its source names
    await post(client, "/check/connection/lightrag/books", {"back": "/sources/connections"})
    panel = await _finished(state, client)
    assert state.check.state == "ok" and "token accepted, documents listed" in panel and "secret" not in panel

    await post(client, "/check/connection/hindsight/idle", {"back": "/sources/connections"})
    panel = await _finished(state, client)
    assert state.check.state == "warn" and "no source names a bank on this connection" in panel

    monkeypatch.setenv("HS_KEY", "wrong")
    await post(client, "/check/connection/hindsight/mini", {"back": "/sources/connections"})
    panel = await _finished(state, client)
    assert state.check.state == "fail" and "401" in panel and "wrong" not in panel


async def test_check_connection_unknown_is_404(make_web, login, post):
    state, client = await _open(make_web, login)
    for path in ("/check/connection/wikis/nope", "/check/connection/clients/w"):
        assert (await post(client, path, {"back": "/sources/connections"})).status_code == 404


async def test_check_wiki_connection_names_a_missing_branch(make_web, login, post, monkeypatch):
    from thalamus.interfaces.web import connection_check

    async def run(self, *args, **kwargs):
        assert args[:2] == ("ls-remote", "--heads") and args[2] == "https://g.x/a/w.git" and args[3] == "main"
        return b""

    monkeypatch.setattr(connection_check.Git, "run", run)
    state, client = await _open(make_web, login)
    await post(client, "/check/connection/wikis/w", {"back": "/sources/connections"})
    panel = await _finished(state, client)
    assert state.check.state == "fail" and "no branch &#39;main&#39;" in panel
