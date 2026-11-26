"""Append-only JSONL log of tool calls: which client used which tool for which query."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class CallLog:
    """File mode 0600, no result contents. Rotates to calls.jsonl.1 … .<keep> by size.

    Not thread-safe: `write` is only called from the event loop."""

    def __init__(self, path: Path, max_bytes: int = 10_000_000, keep: int = 3):
        self.path = path
        self.max_bytes = max_bytes
        self.keep = keep
        path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, entry: dict[str, Any]) -> None:
        record = {"ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), **entry}
        line = json.dumps(record, ensure_ascii=False, default=str)
        # JSON leaves these raw, but line-based readers split on them.
        line = line.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029").replace("\x85", "\\u0085")
        self._rotate_if_needed()
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        if hasattr(os, "fchmod"):  # not on Windows
            os.fchmod(fd, 0o600)  # also tightens a file that already existed with looser rights
        with os.fdopen(fd, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    def _rotate_if_needed(self) -> None:
        try:
            size = self.path.stat().st_size
        except FileNotFoundError:
            return
        if size < self.max_bytes:
            return
        for i in range(self.keep - 1, 0, -1):
            older = self.path.with_name(f"{self.path.name}.{i}")
            if older.exists():
                older.replace(self.path.with_name(f"{self.path.name}.{i + 1}"))
        self.path.replace(self.path.with_name(f"{self.path.name}.1"))


def read_recent(path: Path, limit: int = 500) -> list[dict[str, Any]]:
    """The latest `limit` entries of the call log at `path`, newest first: from the file and, when it holds fewer,
    from `<name>.1`, the newest rotated one (no older one is read). A line that is not a JSON object (cut off by a
    crash, edited by hand) is skipped; a missing file gives nothing."""
    entries: list[dict[str, Any]] = []
    for file in (path, path.with_name(f"{path.name}.1")):
        if len(entries) >= limit:
            break
        try:
            text = file.read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            continue
        for line in reversed(text.split("\n")):  # not splitlines(): it also splits on other separators
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict):
                entries.append(entry)
                if len(entries) >= limit:
                    break
    return entries


def rotated_lines(path: Path) -> list[str]:
    """The lines of the log at `path` (the call log or the app log), oldest first: from `<name>.1`, the newest rotated
    one (no older one is read), then from the file; empty ones dropped. A missing file gives nothing; another OSError
    (a file that is there and cannot be read) is raised."""
    lines: list[str] = []
    for file in (path.with_name(f"{path.name}.1"), path):
        try:
            text = file.read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            continue
        lines.extend(line for line in text.split("\n") if line)  # not splitlines(): it splits on other separators
    return lines


def read_all(path: Path) -> list[dict[str, Any]]:
    """Every entry of the call log at `path`, oldest first (rotated_lines). A line that is not a JSON object is
    skipped and a missing file gives nothing, as in read_recent; another OSError is raised."""
    entries: list[dict[str, Any]] = []
    for line in rotated_lines(path):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            entries.append(entry)
    return entries
