import copy
import json
import signal

import pytest
from fakes import FakeSource
from fastmcp import FastMCP

from knowledge_proxy.cli import cmd_smoke, cmd_upstream, main
from knowledge_proxy.core import registry
from knowledge_proxy.core.access import hash_token
from knowledge_proxy.core.source import SmokeResult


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


def test_token_new_prints_token_and_hash(capsys):
    assert main(["token", "new", "hermes"]) == 0
    out = capsys.readouterr().out
    token = out.splitlines()[1].strip()
    assert "[clients.hermes]" in out
    assert f'token_sha256 = "{hash_token(token)}"' in out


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


def write_config(tmp_path, clients=True, scopes='["fake:read"]'):
    text = '[server]\nport = 8123\n\n[sources.fake]\ntype = "fake"\n'
    if clients:
        text += f'\n[clients.hermes]\ntoken_sha256 = "{"a" * 64}"\nscopes = {scopes}\n'
    path = tmp_path / "kp.toml"
    path.write_text(text)
    return path


@pytest.fixture
def fake_builders(monkeypatch):
    monkeypatch.setattr(registry, "_builders", lambda: {"fake": lambda name, section, app: FakeSource(name)})


def test_serve_wires_http_transport_sigterm_and_call_log(tmp_path, monkeypatch, fake_builders):
    seen = {}

    def fake_run(self, **kwargs):
        seen.update(kwargs)
        seen["sigterm"] = signal.getsignal(signal.SIGTERM)

    monkeypatch.setattr(FastMCP, "run", fake_run)
    monkeypatch.setenv("KP_DATA_DIR", str(tmp_path / "data"))
    before = signal.getsignal(signal.SIGTERM)
    assert main(["--config", str(write_config(tmp_path)), "serve"]) == 0
    assert (seen["transport"], seen["path"], seen["host"], seen["port"]) == ("http", "/mcp", "127.0.0.1", 8123)
    assert seen["sigterm"] is signal.default_int_handler
    assert signal.getsignal(signal.SIGTERM) is before
    assert (tmp_path / "data" / "logs").is_dir()


SEMANTIC = '\n[semantic]\nembed_url = "http://tei:1"\nrerank_url = "http://llama:2"\n'
SEARCH_ALL = '\n[search_all]\npurpose = "When unsure, search all."\n'


def test_serve_wires_memory_search_all(tmp_path, monkeypatch, capsys, fake_builders):
    seen = {}
    monkeypatch.setattr(FastMCP, "run", lambda self, **kwargs: seen.update(instructions=self.instructions))
    monkeypatch.setenv("KP_DATA_DIR", str(tmp_path / "data"))
    path = write_config(tmp_path, scopes='["fake:read", "memory:read"]')
    base = path.read_text()
    path.write_text(base + SEMANTIC + SEARCH_ALL)
    assert main(["--config", str(path), "serve"]) == 0
    assert "- memory_search_all (all sources you may read): When unsure, search all." in seen["instructions"]
    path.write_text(base + SEMANTIC)  # memory:read without [search_all]: an unknown scope
    assert main(["--config", str(path), "serve"]) == 1
    assert "unknown scopes ['memory:read']" in capsys.readouterr().err
    path.write_text(base + SEARCH_ALL)
    assert main(["--config", str(path), "serve"]) == 1
    assert "[search_all] needs [semantic]" in capsys.readouterr().err


def test_serve_rejects_unknown_scopes(tmp_path, capsys, fake_builders):
    assert main(["--config", str(write_config(tmp_path, scopes='["fake:write"]')), "serve"]) == 1
    assert "unknown scopes" in capsys.readouterr().err


def test_serve_warns_without_clients(tmp_path, monkeypatch, caplog, fake_builders):
    monkeypatch.setattr(FastMCP, "run", lambda self, **kwargs: None)
    monkeypatch.setenv("KP_DATA_DIR", str(tmp_path / "data"))
    assert main(["--config", str(write_config(tmp_path, clients=False)), "serve"]) == 0
    assert "no clients configured" in caplog.text


def test_serve_reports_an_unusable_data_dir(tmp_path, monkeypatch, capsys, fake_builders):
    blocker = tmp_path / "blocker"
    blocker.write_text("")  # a file where the data directory should be
    monkeypatch.setenv("KP_DATA_DIR", str(blocker))
    assert main(["--config", str(write_config(tmp_path)), "serve"]) == 1
    assert "cannot create the call log directory" in capsys.readouterr().err


def test_main_dispatches_smoke_and_upstream(tmp_path, capsys, fake_builders):
    config = str(write_config(tmp_path))
    assert main(["--config", config, "smoke"]) == 0
    assert "OK   fake" in capsys.readouterr().out
    assert main(["--config", config, "upstream", "diff", "fake"]) == 1  # FakeSource has no upstream contract


def test_upstream_diff_reports_an_unreadable_lock_as_config_error(tmp_path, monkeypatch, capsys):
    lock = tmp_path / "lock.json"
    lock.write_text("{broken")
    builders = {"fake": lambda name, section, app: ContractSource(name, lock, copy.deepcopy(CONTRACT))}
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
    monkeypatch.setenv("KP_CONFIG", str(tmp_path / "missing.toml"))  # any load_config call would fail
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
