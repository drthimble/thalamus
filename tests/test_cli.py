import asyncio
import copy
import json
import logging
import signal
from dataclasses import replace

import pytest
from fastmcp import Client, FastMCP
from fastmcp.utilities.http import find_available_port

from fakes import FakeSource
from thalamus.cli import cmd_smoke, cmd_upstream, main, serve
from thalamus.core import registry
from thalamus.core.access import hash_token
from thalamus.core.privacy import detail, log_queries
from thalamus.core.source import SmokeResult


class WarnSource(FakeSource):
    async def smoke(self):
        return SmokeResult(self.name, True, "ok", 1, ["drift"])


class FailSource(FakeSource):
    async def smoke(self):
        return SmokeResult(self.name, False, "down", 1)


class ContractSource(FakeSource):
    def __init__(self, name, lock_path, contract):
        super().__init__(name)
        self.lock_path = lock_path
        self.used_by = {"recall": [f"{name}_recall"]}
        self.current = contract

    async def contract(self):
        return self.current


CONTRACT = {
    "server_version": "1",
    "tools": {"recall": {"description": "d", "input_schema": {"type": "object"}, "annotations": None}},
}


def test_token_new_prints_v2_block(capsys):
    assert main(["token", "new", "laptop"]) == 0
    out = capsys.readouterr().out
    token = out.splitlines()[1].strip()
    assert "[clients.laptop]" in out
    assert f'token_sha256 = "{hash_token(token)}"' in out
    assert "read = []" in out
    assert "scopes" not in out


def test_cli_is_called_thalamus(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.startswith("usage: thalamus")


@pytest.fixture
def app_calls(monkeypatch):
    """The calls of launcher.main that `thalamus app` makes (none starts anything)."""
    from thalamus.app import launcher

    calls = []
    monkeypatch.setattr(launcher, "main", lambda *args, **kwargs: calls.append((args, kwargs)) or 0)
    return calls


def test_cli_app_parses_config_after_command(app_calls, monkeypatch):
    monkeypatch.setenv("THALAMUS_CONFIG", "/elsewhere.toml")  # not for `app`: its folder or --config
    assert main(["app", "--config", "p.toml", "--url"]) == 0
    assert main(["--config", "g.toml", "app", "--include", "s.toml", "--no-browser"]) == 0
    assert main(["app", "--quit"]) == 0
    assert app_calls == [
        (("p.toml", None), {"browser": True, "quit": False, "url": True}),
        (("g.toml", "s.toml"), {"browser": False, "quit": False, "url": False}),
        ((None, None), {"browser": True, "quit": True, "url": False}),
    ]


def test_cli_app_options_exclude_each_other(app_calls, capsys):
    with pytest.raises(SystemExit) as exc:
        main(["app", "--quit", "--url"])
    assert exc.value.code == 2
    assert app_calls == []


def test_config_error_gives_exit_code_1(tmp_path, capsys):
    assert main(["--config", str(tmp_path / "missing.toml"), "smoke"]) == 1
    assert "config error" in capsys.readouterr().err


async def test_smoke_exit_codes(capsys):
    assert await cmd_smoke([FakeSource("a")]) == 0
    assert await cmd_smoke([FakeSource("a"), WarnSource("b")]) == 2
    assert await cmd_smoke([WarnSource("b"), FailSource("c")]) == 1
    out = capsys.readouterr().out
    assert "FAIL c" in out
    assert "! drift" in out
    assert await cmd_smoke([]) == 1
    assert "no sources configured" in capsys.readouterr().err


async def test_upstream_accept_then_diff(tmp_path, capsys):
    source = ContractSource("hs", tmp_path / "lock.json", copy.deepcopy(CONTRACT))
    assert await cmd_upstream("diff", "hs", [source]) == 2
    assert await cmd_upstream("accept", "hs", [source]) == 0
    assert json.loads((tmp_path / "lock.json").read_text()) == CONTRACT
    assert await cmd_upstream("diff", "hs", [source]) == 0
    source.current["tools"]["recall"]["description"] = "changed"
    assert await cmd_upstream("diff", "hs", [source]) == 2
    out = capsys.readouterr().out
    assert "## recall" in out
    assert "Adapter: `" in out


async def test_upstream_accept_pins_only_the_used_tools(tmp_path):
    current = copy.deepcopy(CONTRACT)
    current["tools"]["retain"] = {"description": "writes", "input_schema": {"type": "object"}, "annotations": None}
    source = ContractSource("hs", tmp_path / "lock.json", current)
    assert await cmd_upstream("accept", "hs", [source]) == 0
    assert json.loads((tmp_path / "lock.json").read_text()) == CONTRACT
    assert await cmd_upstream("diff", "hs", [source]) == 0


async def test_upstream_unknown_source(capsys):
    assert await cmd_upstream("diff", "nope", [FakeSource("a")]) == 1
    assert "no upstream contract" in capsys.readouterr().err


class RaisingSource(FakeSource):
    async def smoke(self):
        raise RuntimeError("boom")


class BrokenContractSource(ContractSource):
    async def contract(self):
        raise TimeoutError()


def test_token_new_rejects_invalid_client_names(capsys):
    assert main(["token", "new", "My Laptop"]) == 1
    assert "invalid client name" in capsys.readouterr().err


async def test_smoke_survives_a_raising_source(capsys):
    assert await cmd_smoke([RaisingSource("r"), FakeSource("a")]) == 1
    out = capsys.readouterr().out
    assert "FAIL r" in out
    assert "smoke raised RuntimeError: boom" in out
    assert "OK   a" in out


async def test_upstream_reports_an_unreachable_contract(tmp_path, capsys):
    source = BrokenContractSource("hs", tmp_path / "lock.json", CONTRACT)
    assert await cmd_upstream("diff", "hs", [source]) == 1
    assert "cannot read the upstream contract" in capsys.readouterr().err


async def test_upstream_accept_reports_an_unwritable_lock(tmp_path, capsys):
    source = ContractSource("hs", tmp_path / "missing-dir" / "lock.json", CONTRACT)
    assert await cmd_upstream("accept", "hs", [source]) == 1
    assert "cannot write" in capsys.readouterr().err


REPO = 'web_url = "https://g.x/a/{0}"\nforge = "forgejo"\n'


def source(name):
    return f'\n[sources.{name}]\nwiki = "w"\npurpose = "{name.title()}."\n'


def client(name, read='["@all"]'):
    return f'\n[clients.{name}]\ntoken_sha256 = "{hash_token(f"tok-{name}")}"\nread = {read}\n'


def write_config(tmp_path, clients=True, extra=""):
    text = '[server]\nport = 8123\n\n[wikis.w]\n' + REPO.format("w") + source("fake") + extra
    if clients:
        text += client("hermes")
    path = tmp_path / "kp.toml"
    path.write_text(text)
    return path


class Builders:
    """Wiki builders that record every FakeSource they build; `fail` names sources whose build raises."""

    def __init__(self, fail=()):
        self.built: list[FakeSource] = []
        self.fail = set(fail)

    def wiki(self, name, section, app):
        if name in self.fail:
            raise RuntimeError("a message that might hold a value")
        self.built.append(FakeSource(name, purpose=section["purpose"]))
        return self.built[-1]


@pytest.fixture
def fake_builders(monkeypatch):
    builders = Builders()
    monkeypatch.setattr(registry, "_builders", lambda: {"wiki": builders.wiki})
    return builders


def test_serve_refuses_broken_own_file(tmp_path, capsys):
    path = tmp_path / "kp.toml"
    path.write_text('[sources.fake]\ntype = "wiki"\npurpose = "-"\n')  # no connection: an override, which takes no `type`
    assert main(["--config", str(path), "serve"]) == 1
    assert "config error:" in capsys.readouterr().err


def test_serve_wires_http_transport_sigterm_call_log_and_closes_the_state(tmp_path, monkeypatch, fake_builders):
    seen = {}

    async def fake_run(self, **kwargs):
        seen.update(kwargs)
        seen["sigterm"] = signal.getsignal(signal.SIGTERM)
        seen["started"] = [s.started and not s.stopped for s in fake_builders.built]

    monkeypatch.setattr(FastMCP, "run_http_async", fake_run)
    monkeypatch.setenv("THALAMUS_DATA_DIR", str(tmp_path / "data"))
    before = signal.getsignal(signal.SIGTERM)
    assert main(["--config", str(write_config(tmp_path)), "serve"]) == 0
    assert (seen["transport"], seen["path"], seen["host"], seen["port"]) == ("http", "/mcp", "127.0.0.1", 8123)
    assert seen["show_banner"] is False
    assert seen["sigterm"] is signal.default_int_handler
    assert signal.getsignal(signal.SIGTERM) is before
    assert (tmp_path / "data" / "logs").is_dir()
    assert seen["started"] == [True]
    assert [s.stopped for s in fake_builders.built] == [True]  # live.close() after the server


def test_serve_turns_access_log_off(tmp_path, monkeypatch, fake_builders):
    seen = {}

    async def fake_run(self, **kwargs):
        seen.update(kwargs)

    monkeypatch.setattr(FastMCP, "run_http_async", fake_run)
    monkeypatch.setenv("THALAMUS_DATA_DIR", str(tmp_path / "data"))
    assert main(["--config", str(write_config(tmp_path)), "serve"]) == 0
    assert seen["uvicorn_config"]["access_log"] is False  # a request line names the client's address and path


def test_serve_ends_quietly_on_sigterm(tmp_path, monkeypatch, fake_builders):
    async def fake_run(self, **kwargs):
        signal.raise_signal(signal.SIGTERM)  # as uvicorn does after its graceful shutdown

    monkeypatch.setattr(FastMCP, "run_http_async", fake_run)
    monkeypatch.setenv("THALAMUS_DATA_DIR", str(tmp_path / "data"))
    assert main(["--config", str(write_config(tmp_path)), "serve"]) == 0
    assert [s.stopped for s in fake_builders.built] == [True]


SEMANTIC = '\n[semantic]\nembed_url = "http://tei:1"\nrerank_url = "http://llama:2"\n'
SEARCH_ALL = '\n[search_all]\npurpose = "When unsure, search all."\n'


def test_serve_refuses_search_all_without_semantic(tmp_path, capsys, fake_builders):
    assert main(["--config", str(write_config(tmp_path, extra=SEARCH_ALL)), "serve"]) == 1
    assert "[search_all] needs [semantic]" in capsys.readouterr().err


def test_serve_warns_without_clients(tmp_path, monkeypatch, caplog, fake_builders):
    async def fake_run(self, **kwargs):
        pass

    monkeypatch.setattr(FastMCP, "run_http_async", fake_run)
    monkeypatch.setenv("THALAMUS_DATA_DIR", str(tmp_path / "data"))
    assert main(["--config", str(write_config(tmp_path, clients=False)), "serve"]) == 0
    assert "no clients configured" in caplog.text


def test_serve_reports_an_unusable_data_dir(tmp_path, monkeypatch, capsys, fake_builders):
    blocker = tmp_path / "blocker"
    blocker.write_text("")  # a file where the data directory should be
    monkeypatch.setenv("THALAMUS_DATA_DIR", str(blocker))
    assert main(["--config", str(write_config(tmp_path)), "serve"]) == 1
    assert "cannot create the call log directory" in capsys.readouterr().err
    assert [s.stopped for s in fake_builders.built] == [True]


async def wait_for_port(port, task):
    """Until the server under `task` accepts connections; a failed start raises its error."""
    for _ in range(250):
        if task.done():
            task.result()
        try:
            _, writer = await asyncio.open_connection("127.0.0.1", port)
        except OSError:
            await asyncio.sleep(0.02)
            continue
        writer.close()
        await writer.wait_closed()
        return
    raise AssertionError(f"nothing listens on port {port}")


async def tool_names(mcp):
    return {tool.name for tool in await mcp.list_tools()}


async def test_serve_end_to_end(tmp_path):
    path = tmp_path / "kp.toml"
    base = "[wikis.w]\n" + REPO.format("w") + source("alpha") + client("laptop")
    path.write_text(base, encoding="utf-8")
    builders = Builders()
    port = find_available_port()
    env = {"THALAMUS_DATA_DIR": str(tmp_path / "data")}
    task = asyncio.create_task(serve(path, env=env, builders={"wiki": builders.wiki}, port=port, interval=0.05))
    try:
        await wait_for_port(port, task)
        async with Client(f"http://127.0.0.1:{port}/mcp", auth="tok-laptop") as mcp:
            assert await tool_names(mcp) == {"alpha_echo", "memory_guide"}
            result = await mcp.call_tool("alpha_echo", {"text": "hello"})
            assert "hello" in result.content[0].text
            path.write_text(base + source("beta"), encoding="utf-8")
            for _ in range(250):  # watch() reloads within a few intervals; the session stays open
                if "beta_echo" in await tool_names(mcp):
                    break
                await asyncio.sleep(0.02)
            assert await tool_names(mcp) == {"alpha_echo", "beta_echo", "memory_guide"}
    finally:
        task.cancel()
        await asyncio.wait({task})
    assert task.cancelled()
    assert [s.name for s in builders.built] == ["alpha", "beta"]  # alpha carried over, not rebuilt
    assert all(s.stopped for s in builders.built)  # live.close() ran on cancel
    assert (tmp_path / "data" / "logs" / "calls.jsonl").is_file()


def test_main_dispatches_smoke_and_upstream(tmp_path, capsys, fake_builders):
    config = str(write_config(tmp_path))
    assert main(["--config", config, "smoke"]) == 0
    assert "OK   fake" in capsys.readouterr().out
    assert main(["--config", config, "upstream", "diff", "fake"]) == 1  # FakeSource has no upstream contract
    assert not any(s.started for s in fake_builders.built)  # built, never started


def test_smoke_prints_resolution_warnings_first(tmp_path, monkeypatch, capsys, caplog):
    spine = tmp_path / "spine.toml"
    spine.write_text("[wikis.x]\n" + REPO.format("x") + "\n[wikis.y]\n" + REPO.format("y"), encoding="utf-8")
    override = '\n[sources.gone]\ntrust = "selected"\n'
    path = write_config(tmp_path, extra=override)
    path.write_text(f'include = ["{spine.as_posix()}"]\n' + path.read_text())
    builders = Builders(fail={"x"})
    monkeypatch.setattr(registry, "_builders", lambda: {"wiki": builders.wiki})
    assert main(["--config", str(path), "smoke"]) == 0
    captured = capsys.readouterr()
    assert f"warning: {spine}: source 'x' skipped: RuntimeError" in captured.err
    assert "warning: source 'gone': override without a source" in captured.err
    assert "might hold a value" not in captured.err
    assert "building source x failed: RuntimeError" in caplog.text
    assert "might hold a value" in caplog.text  # a CLI diagnostic shows foreign texts; the warning names the class
    assert [line.split()[:2] for line in captured.out.splitlines()] == [["OK", "fake"], ["OK", "y"]]


class UpstreamFailSource(FakeSource):
    """A smoke test whose upstream answers with a text of its own, logged as a source logs it."""

    async def smoke(self):
        logging.getLogger("thalamus.sources.fake").warning("fake answered HTTP 500: %s", detail("upstream says no"))
        return SmokeResult(self.name, False, "fake failed (upstream error)", 1)


def test_smoke_shows_foreign_texts_without_log_queries(tmp_path, monkeypatch, capsys, own_log):
    monkeypatch.setattr(registry, "_builders", lambda: {"wiki": lambda name, section, app: UpstreamFailSource(name)})
    assert main(["--config", str(write_config(tmp_path)), "smoke"]) == 1  # the config has no log_queries
    assert "fake answered HTTP 500: upstream says no" in own_log()
    assert "FAIL fake" in capsys.readouterr().out


def test_serve_leaves_the_switch_to_the_config(tmp_path, monkeypatch, fake_builders):
    seen = {}

    async def fake_run(self, **kwargs):
        seen["on"] = log_queries()

    monkeypatch.setattr(FastMCP, "run_http_async", fake_run)
    monkeypatch.setenv("THALAMUS_DATA_DIR", str(tmp_path / "data"))
    assert main(["--config", str(write_config(tmp_path)), "serve"]) == 0
    assert seen["on"] is False


class SharedTool(FakeSource):
    """One tool, `shared_echo`, whatever the source's name."""

    def capabilities(self):
        return [replace(cap, name="shared_echo") for cap in super().capabilities()]


def test_smoke_refuses_an_own_tool_clash(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(registry, "_builders", lambda: {"wiki": lambda name, section, app: SharedTool(name)})
    assert main(["--config", str(write_config(tmp_path, extra=source("other"))), "smoke"]) == 1
    assert "config error: tool 'shared_echo' is offered by both 'fake' and 'other'" in capsys.readouterr().err


def test_smoke_skips_a_derived_source_whose_tool_is_taken(tmp_path, monkeypatch, capsys):
    spine = tmp_path / "spine.toml"
    spine.write_text("[wikis.x]\n" + REPO.format("x"), encoding="utf-8")
    path = write_config(tmp_path)
    path.write_text(f'include = ["{spine.as_posix()}"]\n' + path.read_text())
    monkeypatch.setattr(registry, "_builders", lambda: {"wiki": lambda name, section, app: SharedTool(name)})
    assert main(["--config", str(path), "smoke"]) == 0
    captured = capsys.readouterr()
    assert f"warning: {spine}: source 'x' skipped: tool 'shared_echo' is offered by 'fake'" in captured.err
    assert [line.split()[:2] for line in captured.out.splitlines()] == [["OK", "fake"]]


def test_smoke_refuses_a_broken_own_source(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(registry, "_builders", lambda: {"hindsight": None})  # no builder for kind "wiki"
    assert main(["--config", str(write_config(tmp_path)), "smoke"]) == 1
    assert "config error: source 'fake': no builder for kind 'wiki'" in capsys.readouterr().err


def test_upstream_diff_reports_an_unreadable_lock_as_config_error(tmp_path, monkeypatch, capsys):
    lock = tmp_path / "lock.json"
    lock.write_text("{broken")
    builders = {"wiki": lambda name, section, app: ContractSource(name, lock, copy.deepcopy(CONTRACT))}
    monkeypatch.setattr(registry, "_builders", lambda: builders)
    assert main(["--config", str(write_config(tmp_path)), "upstream", "diff", "fake"]) == 1
    err = capsys.readouterr().err
    assert "config error" in err
    assert str(lock) in err


WIKI_SCHEMA = 'base = 1\n[frontmatter]\ntype = "object"\nrequired = ["type", "updated"]\n[types.fact]\npaths = ["**"]\n'


def write_wiki(tmp_path, page):
    (tmp_path / "wiki-schema.toml").write_text(WIKI_SCHEMA)
    (tmp_path / "README.md").write_text("# Wiki\n\n- [Page](page.md)\n")
    (tmp_path / "page.md").write_text(page)
    return str(tmp_path)


def test_validate_needs_no_config_and_exits_1_only_on_errors(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("THALAMUS_CONFIG", str(tmp_path / "missing.toml"))  # any load_config call would fail
    repo = write_wiki(tmp_path, "---\ntype: fact\nupdated: 2026-06-03\n---\n# Page\n\nTODO\n")
    assert main(["validate", repo]) == 0  # a warning only
    assert "0 errors, 1 warnings, 0 infos" in capsys.readouterr().out
    (tmp_path / "page.md").write_text("# Page\n\nTODO\n")
    assert main(["validate", repo, "--format", "json"]) == 1
    assert [i["code"] for i in json.loads(capsys.readouterr().out)] == ["FM", "PLACEHOLDER"]


def test_validate_without_schema_fails(tmp_path, capsys):
    assert main(["validate", str(tmp_path)]) == 1
    assert "validate: wiki-schema.toml not found" in capsys.readouterr().err


def test_validate_passes_changed_since_on(tmp_path, capsys):
    write_wiki(tmp_path, "# Page\n")
    assert main(["validate", str(tmp_path), "--changed-since", "HEAD"]) == 1
    assert "needs a git repository" in capsys.readouterr().err
