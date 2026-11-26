import json
import os
import stat
import sys

import pytest

from thalamus.core.observability import CallLog, read_all, read_recent


def test_write_appends_json_lines(tmp_path):
    path = tmp_path / "logs" / "calls.jsonl"
    log = CallLog(path)
    log.write({"client": "hermes", "tool": "x"})
    log.write({"client": "laptop", "tool": "y", "query": "Grüße"})
    entries = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [e["client"] for e in entries] == ["hermes", "laptop"]
    assert "ts" in entries[0]
    assert entries[1]["query"] == "Grüße"
    assert "Grüße" in path.read_text(encoding="utf-8")


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_file_is_private(tmp_path):
    path = tmp_path / "calls.jsonl"
    CallLog(path).write({"a": 1})
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_rotation_keeps_order_and_privacy(tmp_path):
    path = tmp_path / "calls.jsonl"
    log = CallLog(path, max_bytes=10, keep=3)
    for i in range(10):
        log.write({"i": i})

    def last_i(p):
        return json.loads(p.read_text(encoding="utf-8").splitlines()[-1])["i"]

    assert last_i(path) == 9
    assert [last_i(path.with_name(f"calls.jsonl.{n}")) for n in (1, 2, 3)] == [8, 7, 6]
    assert not path.with_name("calls.jsonl.4").exists()
    assert stat.S_IMODE(path.with_name("calls.jsonl.1").stat().st_mode) == 0o600


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_existing_file_is_tightened(tmp_path):
    path = tmp_path / "calls.jsonl"
    path.write_text("")
    path.chmod(0o644)
    CallLog(path).write({"a": 1})
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_unicode_line_separators_do_not_split_records(tmp_path):
    path = tmp_path / "calls.jsonl"
    log = CallLog(path)
    log.write({"query": "a b\u0085c d"})
    log.write({"query": "next"})
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["query"] == "a b\u0085c d"


def test_call_log_works_without_fchmod(monkeypatch, tmp_path):
    monkeypatch.delattr(os, "fchmod")  # Windows has none
    path = tmp_path / "calls.jsonl"
    CallLog(path).write({"a": 1})
    assert json.loads(path.read_text(encoding="utf-8"))["a"] == 1


def _lines(path, entries):
    path.write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")


def test_read_recent_newest_first_across_rotation(tmp_path):
    path = tmp_path / "calls.jsonl"
    _lines(path.with_name("calls.jsonl.1"), [{"i": 0}, {"i": 1}, {"i": 2}])
    _lines(path, [{"i": 3}, {"i": 4}])
    assert [e["i"] for e in read_recent(path, limit=4)] == [4, 3, 2, 1]
    assert [e["i"] for e in read_recent(path)] == [4, 3, 2, 1, 0]
    assert [e["i"] for e in read_recent(path, limit=2)] == [4, 3]


def test_read_recent_skips_broken_lines(tmp_path):
    path = tmp_path / "calls.jsonl"
    path.write_text('{"i": 0}\n{"i": 1, "half\n\n[1, 2]\n"text"\n{"i": 2}\n{"i": 3', encoding="utf-8")
    assert [e["i"] for e in read_recent(path)] == [2, 0]


def test_read_recent_without_a_file(tmp_path):
    assert read_recent(tmp_path / "calls.jsonl") == []
    _lines(tmp_path / "calls.jsonl.1", [{"i": 0}])
    assert read_recent(tmp_path / "calls.jsonl") == [{"i": 0}]


def test_read_recent_reads_what_call_log_writes(tmp_path):
    path = tmp_path / "calls.jsonl"
    log = CallLog(path, max_bytes=10, keep=3)
    for i in range(5):
        log.write({"i": i})
    assert [e["i"] for e in read_recent(path)] == [4, 3]  # calls.jsonl and calls.jsonl.1, not the older ones


def test_read_all_oldest_first_across_rotation(tmp_path):
    path = tmp_path / "calls.jsonl"
    _lines(path.with_name("calls.jsonl.1"), [{"i": 0}, {"i": 1}])
    path.write_text('{"i": 2}\n{"i": 3, "half\n[1]\n{"i": 4}\n', encoding="utf-8")
    assert [e["i"] for e in read_all(path)] == [0, 1, 2, 4]
