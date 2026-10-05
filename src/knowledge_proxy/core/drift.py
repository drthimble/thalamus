"""Upstream contract lock: notice when an upstream changes the tools a source depends on."""

from __future__ import annotations

import difflib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

# {"server_version": str | None, "tools": {name: {"description", "input_schema", "annotations"}}}
Contract = dict[str, Any]


@dataclass
class DriftReport:
    missing: set[str] = field(default_factory=set)  # used upstream tools that disappeared
    changed: set[str] = field(default_factory=set)  # used upstream tools whose definition changed
    added: set[str] = field(default_factory=set)  # new upstream tools (never exposed)
    version_changed: bool = False
    no_lock: bool = False

    @property
    def needs_update(self) -> bool:
        return bool(self.missing or self.changed)


@runtime_checkable
class HasContract(Protocol):
    name: str
    lock_path: Path
    used_by: dict[str, list[str]]  # upstream tool -> facade tools depending on it

    async def contract(self) -> Contract: ...


def _canon(tool: Any) -> str:
    return json.dumps(tool, sort_keys=True, ensure_ascii=False)


def compare(lock: Contract | None, current: Contract, used: set[str]) -> DriftReport:
    now = current["tools"]
    if lock is None:
        return DriftReport(missing={t for t in used if t not in now}, no_lock=True)
    locked = lock["tools"]
    return DriftReport(
        missing={t for t in used if t not in now},
        changed={t for t in used if t in now and (t not in locked or _canon(now[t]) != _canon(locked[t]))},
        added=set(now) - set(locked),
        version_changed=lock.get("server_version") != current.get("server_version"),
    )


def load_lock(path: Path) -> Contract | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def write_lock(path: Path, contract: Contract) -> None:
    path.write_text(json.dumps(contract, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")


def _pretty(tool: Any) -> list[str]:
    return json.dumps(tool, indent=2, sort_keys=True, ensure_ascii=False).splitlines()


def diff_markdown(
    source: str,
    lock: Contract | None,
    current: Contract,
    report: DriftReport,
    used_by: dict[str, list[str]],
) -> str:
    old_tools = (lock or {}).get("tools", {})
    out = [f"# Upstream drift: {source}", ""]
    if report.no_lock:
        out += [f"No lock file yet. Review the contract below, then run `kp upstream accept {source}`.", ""]
    out += [
        f"- server version: {(lock or {}).get('server_version')} -> {current.get('server_version')}",
        f"- missing (facade tools disabled): {sorted(report.missing) or '-'}",
        f"- changed: {sorted(report.changed) or '-'}",
        f"- new upstream tools (not exposed): {sorted(report.added) or '-'}",
        "",
    ]
    for name in sorted(report.missing | report.changed):
        out += [f"## {name}", f"Affected facade tools: {', '.join(used_by.get(name, [])) or '-'}", ""]
        diff = difflib.unified_diff(
            _pretty(old_tools.get(name, {})), _pretty(current["tools"].get(name, {})),
            "locked", "current", lineterm="",
        )
        out += ["```diff", *diff, "```", ""]
    out.append(
        f"Next: update the adapter(s), run the tests, then `kp upstream accept {source}` "
        "and commit the lock file."
    )
    return "\n".join(out)
