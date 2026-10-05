import copy

from knowledge_proxy.core.drift import compare, diff_markdown, load_lock, write_lock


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
    assert not report.added
    assert not report.version_changed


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


def test_added_tools_are_reported_but_need_no_update():
    current = copy.deepcopy(LOCK)
    current["tools"]["retain"] = tool("writes")
    report = compare(LOCK, current, {"recall"})
    assert report.added == {"retain"}
    assert not report.needs_update


def test_version_change_only():
    current = copy.deepcopy(LOCK)
    current["server_version"] = "0.11.0"
    report = compare(LOCK, current, {"recall"})
    assert report.version_changed
    assert not report.needs_update


def test_used_tool_missing_from_lock_counts_as_changed():
    lock = {"server_version": "0.10.2", "tools": {"recall": tool()}}
    report = compare(lock, LOCK, {"reflect"})
    assert report.changed == {"reflect"}


def test_lock_roundtrip(tmp_path):
    path = tmp_path / "contract.lock.json"
    write_lock(path, LOCK)
    assert load_lock(path) == LOCK
    assert load_lock(tmp_path / "none.json") is None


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
    assert "kp upstream accept hindsight" in md
