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
    validate_repo,
    without_root,
)
from thalamus.sources.wiki.settings import SETTINGS_FILE, WikiSettingsError, read_settings

log = logging.getLogger(__name__)
# Who fixes missing or invalid settings: thalamus cannot, and an agent's write is refused without valid ones.
SETTINGS_FIX = "the maintainer adds it (Spine: spine wiki init/settings; a wiki without a Spine sink: by hand)"


def settings_issue(root: Path) -> Issue | None:
    """The check finding for missing or invalid settings, else None."""
    try:
        read_settings(root)
    except WikiSettingsError as exc:
        return Issue("SETTINGS", "error", SETTINGS_FILE, 1, str(exc), SETTINGS_FIX)
    return None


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

    def __init__(self, name: str, mirror: WikiMirror):
        self.name = name
        self.mirror = mirror
        self.fix = fix_hint(name)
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
        extra: list[Issue] = []
        try:
            issue = settings_issue(root)
            extra = [issue] if issue else []
            schema = root / SCHEMA_FILE
            if not schema.exists() and not schema.is_symlink():
                return CheckResult(head, extra, schema=False)
            return CheckResult(head, [*validate_repo(root), *extra])
        except ValidateError as exc:  # the pages are not checked; the settings finding still counts
            reason = without_root(str(exc), root)
            return CheckResult(head, extra, problem=f"{reason} (only a human may change {SCHEMA_FILE})")
        except Exception as exc:  # a bug must not end in a notice-free wiki or a retry on every call
            log.error("%s: wiki check failed: %s", self.name, type(exc).__name__, exc_info=exc_info(exc))
            return CheckResult(head, problem="unexpected error, see the server log")

    def notices(self, head: str | None) -> list[Notice]:
        """`wiki_issues` for an answer built from `head`, if that HEAD's result has errors or could not run."""
        result = self.result
        if head is None or result is None or result.head != head:
            return []  # no result for this HEAD yet: rather no notice than a stale one
        errors = result.count("error")
        # without valid settings no agent writes, so the write hint would be wrong
        fix = "tell the user" if any(issue.code == "SETTINGS" for issue in result.issues) else self.fix
        if result.problem:
            also = f"; also {errors} errors: list them with {self.name}_check, {fix}" if errors else ""
            return [
                Notice("wiki_issues", f"the wiki check could not run: {result.problem}{also}; not caused by this call")
            ]
        if not errors:
            return []
        return [
            Notice(
                "wiki_issues",
                f"{errors} errors and {result.count('warning')} warnings in this wiki (background check, not caused "
                f"by this call): list them with {self.name}_check; {fix}",
            )
        ]
