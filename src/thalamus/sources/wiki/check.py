"""Wiki check (spec §9.7): the validator over the whole read mirror, once per HEAD, in the background."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from pathlib import Path

from thalamus.core.envelope import Notice
from thalamus.core.privacy import exc_info
from thalamus.core.source import cancel
from thalamus.sources.wiki.config import fix_hint
from thalamus.sources.wiki.repo import WikiMirror
from thalamus.sources.wiki.schema import (
    SCHEMA_FILE,
    Issue,
    ValidateError,
    load_schema,
    validate_repo,
    without_root,
)

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class CheckResult:
    head: str  # the commit the issues belong to
    issues: list[Issue] = field(default_factory=list)
    problem: str | None = None  # why the check could not run, for the agent
    schema: bool = True  # False: the wiki has no wiki-schema.toml, so there is nothing to check

    def count(self, severity: str) -> int:
        return sum(issue.severity == severity for issue in self.issues)


class WikiCheck:
    """Validator results of the read mirror, one per HEAD. A run holds the mirror's lock: no sync resets the working
    tree under it, so a result belongs to exactly the HEAD it names."""

    def __init__(self, name: str, mirror: WikiMirror, mode: str):
        self.name = name
        self.mirror = mirror
        self.mode = mode
        self.fix = fix_hint(name, mode)
        self.result: CheckResult | None = None
        self._task: asyncio.Task | None = None

    def kick(self) -> asyncio.Task | None:
        """The running check, or a new one if the result does not belong to the current HEAD; None if up to date."""
        if self._task is not None and not self._task.done():
            return self._task
        head = self.mirror.head
        if head is None or (self.result is not None and self.result.head == head):
            return None
        self._task = asyncio.create_task(self._run())
        return self._task

    async def current(self) -> CheckResult | None:
        """The result for the current HEAD, checking first if needed; a caller giving up does not stop the run."""
        task = self.kick()
        if task is not None:
            await asyncio.shield(task)
        return self.result

    async def stop(self) -> None:
        await cancel(self._task)  # the worker thread reads on; its result is dropped
        self._task = None

    async def _run(self) -> None:
        result = await self.mirror.examine(self._check)
        if result is not None:
            self.result = result

    def _check(self, root: Path, head: str) -> CheckResult:
        """Runs in a worker thread under the mirror lock."""
        try:
            schema = root / SCHEMA_FILE
            if not schema.exists() and not schema.is_symlink():
                return CheckResult(head, schema=False)
            issues = validate_repo(root)
            managed_by = load_schema(schema).managed_by
            if managed_by and self.mode != "read":  # writes are refused at runtime, the setting is wrong
                message = f'managed by {managed_by}: Thalamus does not write here; set mode = "read"'
                issues.insert(0, Issue("MANAGED", "warning", SCHEMA_FILE, 1, message))
            return CheckResult(head, issues)
        except ValidateError as exc:
            reason = without_root(str(exc), root)
            return CheckResult(head, problem=f"{reason} (only a human may change {SCHEMA_FILE})")
        except Exception as exc:  # a bug must not end in a notice-free wiki or a retry on every call
            log.error("%s: wiki check failed: %s", self.name, type(exc).__name__, exc_info=exc_info(exc))
            return CheckResult(head, problem="unexpected error, see the server log")

    def notices(self, head: str | None) -> list[Notice]:
        """`wiki_issues` for an answer built from `head`, if that HEAD's result has errors or could not run."""
        result = self.result
        if head is None or result is None or result.head != head:
            return []  # no result for this HEAD yet: rather no notice than a stale one
        if result.problem:
            return [Notice("wiki_issues", f"the wiki check could not run: {result.problem}; not caused by this call")]
        errors = result.count("error")
        if not errors:
            return []
        return [
            Notice(
                "wiki_issues",
                f"{errors} errors and {result.count('warning')} warnings in this wiki (background check, not caused "
                f"by this call): list them with {self.name}_check; {self.fix}",
            )
        ]
