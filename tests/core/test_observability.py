import json
import stat

from knowledge_proxy.core.observability import CallLog


def test_write_appends_json_lines(tmp_path):
    path = tmp_path / "logs" / "calls.jsonl"
    log = CallLog(path)
    log.write({"client": "hermes", "tool": "x"})
    log.write({"client": "laptop", "tool": "y", "query": "Grüße"})
    entries = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [e["client"] for e in entries] == ["hermes", "laptop"]
    assert "ts" in entries[0]
    assert entries[1]["query"] == "Grüße"


def test_file_is_private(tmp_path):
    path = tmp_path / "calls.jsonl"
    CallLog(path).write({"a": 1})
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_rotation_keeps_a_bounded_number_of_files(tmp_path):
    path = tmp_path / "calls.jsonl"
    log = CallLog(path, max_bytes=50, keep=2)
    for i in range(10):
        log.write({"i": i, "pad": "x" * 20})
    assert path.exists()
    assert path.with_name("calls.jsonl.1").exists()
    assert path.with_name("calls.jsonl.2").exists()
    assert not path.with_name("calls.jsonl.3").exists()
