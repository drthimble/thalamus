import copy
import json

from knowledge_proxy.cli import cmd_smoke, cmd_upstream, main
from knowledge_proxy.core.auth import hash_token
from knowledge_proxy.core.source import FakeSource, SmokeResult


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
    assert "OK   a" in out


async def test_upstream_reports_an_unreachable_contract(tmp_path, capsys):
    source = BrokenContractSource("hs", tmp_path / "lock.json", CONTRACT)
    assert await cmd_upstream("diff", "hs", [source]) == 1
    assert "cannot read the upstream contract" in capsys.readouterr().err


async def test_upstream_accept_reports_an_unwritable_lock(tmp_path, capsys):
    source = ContractSource("hs", tmp_path / "missing-dir" / "lock.json", CONTRACT)
    assert await cmd_upstream("accept", "hs", [source]) == 1
    assert "cannot write" in capsys.readouterr().err
