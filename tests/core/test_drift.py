import asyncio
import copy
import errno
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from thalamus.core import drift
from thalamus.core.config import ConfigError
from thalamus.core.drift import (
    DriftReport,
    DriftWatch,
    compare,
    diff_markdown,
    load_lock,
    pin,
    smoke_warnings,
    write_lock,
)


def tool(description="d", props=None):
    return {
        "description": description,
        "input_schema": {"type": "object", "properties": props or {"query": {"type": "string"}}},
        "annotations": {"read_only_hint": True},
    }


LOCK = {"server_version": "0.10.2", "tools": {"recall": tool(), "reflect": tool("r")}}


def test_no_lock():
    report = compare(None, LOCK, {"recall"})
    assert report.no_lock
    assert not report.needs_update


def test_no_lock_with_missing_tool():
    report = compare(None, {"server_version": None, "tools": {}}, {"recall"})
    assert report.missing == {"recall"}
    assert report.needs_update


def test_unchanged_contract():
    report = compare(LOCK, copy.deepcopy(LOCK), {"recall", "reflect"})
    assert not report.needs_update


def test_changed_description_or_schema():
    current = copy.deepcopy(LOCK)
    current["tools"]["recall"]["description"] = "new"
    current["tools"]["reflect"]["input_schema"]["properties"]["budget"] = {"type": "string"}
    report = compare(LOCK, current, {"recall", "reflect"})
    assert report.changed == {"recall", "reflect"}
    assert report.needs_update


def test_missing_tool():
    current = copy.deepcopy(LOCK)
    del current["tools"]["reflect"]
    report = compare(LOCK, current, {"recall", "reflect"})
    assert report.missing == {"reflect"}


def test_unused_changes_do_not_matter():
    current = copy.deepcopy(LOCK)
    current["tools"]["reflect"]["description"] = "new"
    assert not compare(LOCK, current, {"recall"}).needs_update


def test_new_upstream_tools_and_a_new_version_need_no_update():
    current = copy.deepcopy(LOCK)
    current["tools"]["retain"] = tool("writes")
    current["server_version"] = "0.11.0"
    assert not compare(LOCK, current, {"recall"}).needs_update


def test_used_tool_missing_from_lock_counts_as_changed():
    lock = {"server_version": "0.10.2", "tools": {"recall": tool()}}
    report = compare(lock, LOCK, {"reflect"})
    assert report.changed == {"reflect"}


def test_diff_markdown_shows_what_changed():
    current = {"server_version": "0.11.0", "tools": {"recall": tool("new description")}}
    report = compare(LOCK, current, {"recall", "reflect"})
    md = diff_markdown(
        "hindsight", LOCK, current, report,
        {"recall": ["hindsight_recall"], "reflect": ["hindsight_reflect"]},
    )
    assert "# Upstream drift: hindsight" in md
    assert "0.10.2 -> 0.11.0" in md
    assert "## recall" in md
    assert '-  "description": "d",' in md
    assert '+  "description": "new description",' in md
    assert "## reflect" in md
    assert "hindsight_reflect" in md
    assert "thalamus upstream accept hindsight" in md


def test_reordered_contract_is_not_a_change(tmp_path):
    path = tmp_path / "lock.json"
    write_lock(path, LOCK)
    reordered = {
        "tools": {"reflect": dict(reversed(list(tool("r").items()))), "recall": tool()},
        "server_version": "0.10.2",
    }
    report = compare(load_lock(path), reordered, {"recall", "reflect"})
    assert not report.needs_update


def test_diff_markdown_without_lock_shows_the_contract():
    report = compare(None, LOCK, {"recall"})
    md = diff_markdown("hindsight", None, LOCK, report, {"recall": ["hindsight_recall"]}, adapter_dir=Path("src/x"))
    assert "No lock file yet" in md
    assert "## recall" in md
    assert '+  "description": "d",' in md
    assert f"Adapter: `{Path('src/x')}`" in md
    assert "untrusted upstream data" in md


def test_diff_markdown_clean_report():
    report = compare(LOCK, copy.deepcopy(LOCK), {"recall"})
    md = diff_markdown("hindsight", LOCK, LOCK, report, {"recall": ["hindsight_recall"]})
    assert "No facade update needed" in md
    assert "## " not in md


def test_diff_markdown_for_a_missing_tool():
    current = {"server_version": "0.11.0", "tools": {"recall_memory": tool("renamed"), "reflect": tool("r")}}
    report = compare(LOCK, current, {"recall", "reflect"})
    md = diff_markdown("hindsight", LOCK, current, report, {"recall": ["hindsight_recall"], "reflect": []})
    assert report.missing == {"recall"}
    assert "- missing: ['recall']" in md
    assert "## recall\nRemoved upstream: calls of the facade tools below fail." in md
    assert "recall_memory" not in md  # new upstream tools are not reported


def test_pin_keeps_the_version_and_the_used_tools_present_upstream():
    current = {"server_version": "0.11.0", "tools": {"recall": tool(), "reflect": tool("r"), "retain": tool("w")}}
    assert pin(current, {"recall", "gone"}) == {"server_version": "0.11.0", "tools": {"recall": tool()}}


@pytest.mark.parametrize("content", ["", "{trunc", "[]", '{"tools": []}', "null", '{"x": 1}'])
def test_unusable_lock_raises_config_error(tmp_path, content):
    path = tmp_path / "lock.json"
    path.write_text(content)
    with pytest.raises(ConfigError) as exc:
        load_lock(path)
    assert str(path) in str(exc.value)


def test_lock_roundtrip_is_atomic_and_leaves_no_temp_file(tmp_path):
    path = tmp_path / "lock.json"
    write_lock(path, LOCK)
    write_lock(path, LOCK)
    assert load_lock(path) == LOCK
    assert [p.name for p in tmp_path.iterdir()] == ["lock.json"]
    assert load_lock(tmp_path / "none.json") is None


class Contracted:
    """Minimal HasContract for DriftWatch: a lock path and a contract that can fail."""

    def __init__(self, tmp_path: Path, contract=LOCK):
        self.name = "up"
        self.lock_path = tmp_path / "contract.lock.json"
        self.used_by = {"recall": ["up_recall"], "reflect": ["up_reflect"]}
        self.result = contract
        self.calls = 0

    async def contract(self):
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return copy.deepcopy(self.result)


async def test_watch_without_lock_has_no_notice(tmp_path):
    watch = DriftWatch(Contracted(tmp_path), interval=3600.0)
    report = await watch.check()
    assert report.no_lock
    assert watch.notices() == []


async def test_watch_notice_names_changed_and_missing_tools(tmp_path):
    source = Contracted(tmp_path)
    write_lock(source.lock_path, LOCK)
    current = copy.deepcopy(LOCK)
    current["tools"]["recall"]["description"] = "new"
    del current["tools"]["reflect"]
    source.result = current
    watch = DriftWatch(source, interval=3600.0)
    await watch.check()
    assert [(n.code, n.message) for n in watch.notices()] == [
        ("upstream_drift", "Upstream tools changed (recall, reflect): facade update due – thalamus upstream diff up")
    ]


async def test_watch_current_compares_without_keeping_the_result(tmp_path):
    source = Contracted(tmp_path, contract={"server_version": None, "tools": {}})
    watch = DriftWatch(source, interval=3600.0)
    assert (await watch.current()).missing == {"recall", "reflect"}
    assert watch.notices() == []


@pytest.mark.parametrize("interval,retry", [(600.0, 60.0), (5.0, 5.0)])
async def test_watch_loop_waits_the_interval_after_success_and_retries_sooner_after_failure(
    monkeypatch, tmp_path, interval, retry
):
    watch = DriftWatch(Contracted(tmp_path), interval=interval)
    outcomes = iter([None, RuntimeError("down"), None])

    async def check():
        if (outcome := next(outcomes)) is not None:
            raise outcome

    delays = []

    async def sleep(delay):
        delays.append(delay)
        if len(delays) == 3:
            raise asyncio.CancelledError  # stops the endless loop

    monkeypatch.setattr(watch, "check", check)
    monkeypatch.setattr(drift, "asyncio", SimpleNamespace(sleep=sleep))  # not asyncio.sleep itself
    with pytest.raises(asyncio.CancelledError):
        await watch._loop()
    assert delays == [interval, retry, interval]


async def test_unreadable_lock_fails_the_check_and_the_loop_retries(monkeypatch, tmp_path, caplog):
    source = Contracted(tmp_path)
    source.lock_path.write_text("{broken")
    watch = DriftWatch(source, interval=3600.0)
    with pytest.raises(ConfigError):
        await watch.check()
    delays = []

    async def sleep(delay):
        delays.append(delay)
        raise asyncio.CancelledError

    monkeypatch.setattr(drift, "asyncio", SimpleNamespace(sleep=sleep))
    with pytest.raises(asyncio.CancelledError):
        await watch._loop()
    assert delays == [drift.RETRY_AFTER_FAILURE]
    assert "up: drift check failed" in caplog.text
    assert watch.notices() == []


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


def test_smoke_warnings_for_a_missing_lock_and_changed_tools():
    assert smoke_warnings("up", DriftReport(no_lock=True)) == ["no contract lock – run `thalamus upstream accept up`"]
    assert smoke_warnings("up", DriftReport(changed={"reflect", "recall"})) == [
        "upstream changed ['recall', 'reflect'] – run `thalamus upstream diff up`"
    ]
    assert smoke_warnings("up", DriftReport()) == []


async def test_a_second_start_runs_no_second_loop(tmp_path):
    source = Contracted(tmp_path)
    watch = DriftWatch(source, interval=3600.0)
    watch.start()
    watch.start()  # a second loop would be orphaned: stop() cancels only the last one
    await asyncio.sleep(0)
    assert source.calls == 1
    await watch.stop()
    assert not watch.running


async def test_unreachable_since_first_failure(tmp_path):
    source = Contracted(tmp_path, contract=RuntimeError("down"))
    watch = DriftWatch(source, interval=3600.0)
    assert (watch.failing_since, watch.failure) == (None, None)
    before = datetime.now(UTC)
    with pytest.raises(RuntimeError):
        await watch.check()
    first = watch.failing_since
    assert first is not None and before <= first <= datetime.now(UTC)
    assert watch.failure == "RuntimeError"
    with pytest.raises(RuntimeError):
        await watch.check()
    assert watch.failing_since == first  # the first failure in a row, not the latest
    source.result = LOCK
    await watch.check()
    assert (watch.failing_since, watch.failure) == (None, None)


def _no_route() -> RuntimeError:
    error = RuntimeError("Client failed to connect")
    error.__cause__ = OSError(errno.EHOSTUNREACH, "No route to host")
    return error


async def test_local_network_hint_on_macos(tmp_path, monkeypatch, caplog):
    source = Contracted(tmp_path, contract=_no_route())
    monkeypatch.setattr(drift.lan, "MACOS", True)
    watch = DriftWatch(source, interval=3600.0, url="http://192.0.2.10:30007/mcp/x/")

    def hints() -> list[str]:
        return [r.getMessage() for r in caplog.records if "Local Network" in r.getMessage()]

    for _ in range(2):
        with pytest.raises(RuntimeError):
            await watch.check()
    status = watch.status()
    assert status.state == "unreachable" and status.local_network
    assert len(hints()) == 1  # once when the failure starts, not every minute
    assert "up: no route to a local address" in hints()[0] and drift.lan.interpreter() in hints()[0]
    source.result = LOCK
    await watch.check()
    assert not watch.status().local_network
    source.result = _no_route()
    with pytest.raises(RuntimeError):
        await watch.check()
    assert len(hints()) == 2  # a new run of failures says it again


async def test_hint_logged_when_a_run_turns_into_no_route(tmp_path, monkeypatch, caplog):
    source = Contracted(tmp_path, contract=RuntimeError("HTTP 502"))
    monkeypatch.setattr(drift.lan, "MACOS", True)
    watch = DriftWatch(source, interval=3600.0, url="http://192.168.1.2:1")
    with pytest.raises(RuntimeError):
        await watch.check()
    source.result = _no_route()
    with pytest.raises(RuntimeError):
        await watch.check()
    assert watch.status().local_network
    assert sum("Local Network" in r.getMessage() for r in caplog.records) == 1


async def test_no_local_network_hint_elsewhere(tmp_path, monkeypatch):
    refused = RuntimeError("down")
    refused.__cause__ = ConnectionRefusedError()  # the host answered: the service is down, not blocked
    monkeypatch.setattr(drift.lan, "MACOS", True)
    cases = (("https://hindsight.example.org/", _no_route()), ("http://192.168.1.2:1", refused))
    for url, error in cases:
        watch = DriftWatch(Contracted(tmp_path, contract=error), interval=3600.0, url=url)
        with pytest.raises(RuntimeError):
            await watch.check()
        assert not watch.status().local_network
    watch = DriftWatch(Contracted(tmp_path, contract=_no_route()), interval=3600.0)  # no url known
    with pytest.raises(RuntimeError):
        await watch.check()
    assert not watch.status().local_network
