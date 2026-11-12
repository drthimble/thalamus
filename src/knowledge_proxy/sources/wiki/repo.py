"""Git access for a wiki: an isolated git runner and a read-only mirror (clone, fetch, hard reset).

Every git call runs with a clean environment (no system/global config, no prompts, own HOME) and
`-c credential.helper=`, so git never falls back to other credentials. The token travels only as
`http.extraHeader` through GIT_CONFIG_* variables: never in a URL, `.git/config` or the argv, and
never to another host (`http.followRedirects=false`).
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import logging
import os
import shutil
import signal
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from knowledge_proxy.core.source import one_line

log = logging.getLogger(__name__)

FETCH_TIMEOUT = 15.0  # default for every git call except clone


def auth_header(token: str) -> str:
    """HTTP header git sends to the wiki remote. Forgejo accepts the token as Basic password."""
    return "Authorization: Basic " + base64.b64encode(f"kp:{token}".encode()).decode()


def git_env(home: Path, token: str | None = None) -> dict[str, str]:
    """A clean environment for every git call: no system/global config, no prompts, own HOME.

    The token travels only as `http.extraHeader` via GIT_CONFIG_* variables, never in a URL,
    `.git/config` or the argument list. Use together with `-c credential.helper=`.
    """
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(home),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
        "LC_ALL": "C",
    }
    if token:
        env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="http.extraHeader", GIT_CONFIG_VALUE_0=auth_header(token))
    return env


GIT_BASE_ARGS = ("-c", "credential.helper=", "-c", "core.quotePath=false", "-c", "http.followRedirects=false")
RENAME_LOG_ARGS = ("log", "-M", "--diff-filter=R", "--name-status", "-z", "--format=", "HEAD")


def rename_steps(raw: bytes) -> list[tuple[str, str]]:
    """Output of a `log -M --diff-filter=R --name-status -z --format=` -> [(old path, new path)] in output order
    (newest first)."""
    tokens = [t for t in raw.decode("utf-8", errors="replace").split("\0") if t.strip()]
    steps: list[tuple[str, str]] = []
    i = 0
    while i + 2 < len(tokens):
        if tokens[i].strip().startswith("R"):
            steps.append((tokens[i + 1], tokens[i + 2]))
            i += 3
        else:
            i += 1
    return steps


def parse_renames(raw: bytes) -> dict[str, str]:
    """Output of `git <RENAME_LOG_ARGS>` (newest first) -> {old path: new path}; newest wins."""
    renames: dict[str, str] = {}
    for old, new in rename_steps(raw):
        renames.setdefault(old, new)
    return renames


def follow_rename(path: str, renames: dict[str, str], exists: Callable[[str], bool]) -> str | None:
    """Follow old -> new chains; return a path that exists at HEAD, or None."""
    seen = {path}
    current = path
    while current in renames:
        current = renames[current]
        if current in seen:
            return None
        seen.add(current)
        if exists(current):
            return current
    return None


def last_name(path: str, renames: dict[str, str]) -> str | None:
    """The end of the old -> new chain from `path`, whether a page has that name at HEAD or not (a page renamed and
    later deleted); None if `path` was never renamed or the chain runs in a circle."""
    seen = {path}
    current = path
    while current in renames:
        current = renames[current]
        if current in seen:
            return None
        seen.add(current)
    return None if current == path else current


class GitError(Exception):
    """A git command failed. The message is generic; git's stderr goes to the log only."""


class Git:
    """Runs git with the isolated environment (`git_env` plus `GIT_BASE_ARGS`)."""

    def __init__(self, home: Path, token: str | None = None, identity: tuple[str, str] | None = None):
        self.home = home
        self._env = git_env(home, token)
        if identity is not None:  # (name, email): author and committer of the commits this runner makes
            name, email = identity
            self._env |= {
                "GIT_AUTHOR_NAME": name,
                "GIT_AUTHOR_EMAIL": email,
                "GIT_COMMITTER_NAME": name,
                "GIT_COMMITTER_EMAIL": email,
            }

    async def run(
        self, *args: str, cwd: Path | None = None, timeout: float = FETCH_TIMEOUT, env: dict[str, str] | None = None
    ) -> bytes:
        """git `args` in `cwd`; `env` replaces variables of the isolated environment for this call only (a locale)."""
        command = args[0]
        env = {**self._env, **(env or {})}
        if cwd is not None:
            # git walks up from cwd to find a repository: with a damaged mirror it would otherwise act on an
            # enclosing one (e.g. a data dir inside a checkout). The ceiling stops the search at cwd itself.
            env["GIT_CEILING_DIRECTORIES"] = str(Path(cwd).absolute().parent)
        try:
            self.home.mkdir(parents=True, exist_ok=True)
            proc = await asyncio.create_subprocess_exec(
                "git",
                *GIT_BASE_ARGS,
                *args,
                cwd=cwd,
                env=env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True,  # own process group: a kill also reaches git-remote-http
            )
        except OSError as exc:
            log.warning("git %s could not start: %r", command, exc)
            raise GitError(f"git {command} could not start") from None
        try:
            async with asyncio.timeout(timeout):
                out, err = await proc.communicate()
        except TimeoutError:
            log.warning("git %s timed out after %g s", command, timeout)
            raise GitError(f"git {command} timed out") from None
        finally:
            if proc.returncode is None:  # timeout or cancellation: never leave git or its helpers running
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                await proc.wait()
        if proc.returncode != 0:
            detail = one_line(err.decode("utf-8", errors="replace"))
            log.warning("git %s failed (exit %s): %s", command, proc.returncode, detail)
            raise GitError(f"git {command} failed (exit {proc.returncode})")
        return out


CLONE_TIMEOUT = 120.0


def _synced_at(directory: Path) -> datetime | None:
    """Time of the last successful sync, from our own marker. FETCH_HEAD would not do: git rewrites it on
    failed fetches too, and a fresh clone never writes it."""
    try:
        return datetime.fromtimestamp((directory / ".git" / "kp-synced").stat().st_mtime, timezone.utc)
    except OSError:
        return None


class WikiMirror:
    """Read-only mirror of one wiki repo. `ensure()` pulls at most once per `ttl` and never raises."""

    def __init__(self, name: str, repo_url: str, branch: str, directory: Path, git: Git, ttl: float):
        self.name = name
        self.repo_url = repo_url
        self.branch = branch
        self.directory = directory
        self.git = git
        self.ttl = ttl
        self.head: str | None = None  # commit served now; None until the first successful sync
        self.last_sync: datetime | None = None  # last successful sync (UTC), kept across restarts
        self.error: str | None = None  # generic text of the last failed sync, None after a success
        self._lock = asyncio.Lock()
        self._attempt: float | None = None  # monotonic time of the last finished attempt
        self._renames: tuple[str, dict[str, str]] | None = None

    def _due(self) -> bool:
        return self._attempt is None or time.monotonic() - self._attempt >= self.ttl

    async def invalidate(self) -> None:
        """Make the next ensure() sync regardless of the TTL (after a write changed the remote branch).

        Waits for a sync in flight: it may have fetched before the write and would then count as fresh."""
        async with self._lock:
            self._attempt = None

    async def ensure(self) -> None:
        if not self._due():
            return
        # The sync is not the caller's to cancel: a tool timeout or client abort would SIGKILL git midway, leave
        # ref/index lock files that fail every later sync, and a clone slower than the tool timeout would never finish.
        # Only git's own timeouts kill git.
        await asyncio.shield(self._ensure())

    async def _ensure(self) -> None:
        async with self._lock:  # concurrent callers wait for this one pull
            if not self._due():
                return
            try:
                await self._sync()
            except GitError as exc:
                self.error = str(exc)
                log.warning("%s: wiki sync failed: %s", self.name, exc)
            else:
                self.error = None
                self.last_sync = datetime.now(timezone.utc)
                with contextlib.suppress(OSError):  # best effort: without the marker a restart just reports no time
                    marker = self.directory / ".git" / "kp-synced"
                    marker.touch()
                    os.utime(marker, (self.last_sync.timestamp(),) * 2)
            self._attempt = time.monotonic()

    async def _sync(self) -> None:
        if self.head is None and not await self._adopt():
            await self._clone()
        else:
            await self.git.run("fetch", "--quiet", "origin", cwd=self.directory)
            # fully qualified: a tag named `origin/<branch>` would shadow the remote-tracking ref
            await self.git.run("reset", "--quiet", "--hard", f"refs/remotes/origin/{self.branch}", cwd=self.directory)
        self.head = (await self.git.run("rev-parse", "HEAD", cwd=self.directory)).decode().strip()

    async def _adopt(self) -> bool:
        """Reuse a clone left by an earlier run if it is intact and points at `repo_url`."""
        if not (self.directory / ".git").is_dir():
            return False
        try:
            url = await self.git.run("config", "--get", "remote.origin.url", cwd=self.directory)
            head = await self.git.run("rev-parse", "--verify", "HEAD", cwd=self.directory)
            await self.git.run("rev-parse", "--verify", f"refs/remotes/origin/{self.branch}", cwd=self.directory)
        except GitError:
            return False
        if url.decode().strip() != self.repo_url:
            log.info("%s: repo_url changed, cloning again", self.name)
            return False
        self.head = head.decode().strip()
        self.last_sync = _synced_at(self.directory)
        return True

    async def _clone(self) -> None:
        log.info("%s: cloning %s", self.name, self.repo_url)
        # Clone aside and move into place: a clone killed midway must not leave an adoptable half tree.
        scratch = self.directory.with_name(self.directory.name + ".clone")  # source names have no '.', no clash
        shutil.rmtree(scratch, ignore_errors=True)
        try:
            self.directory.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise GitError(f"cannot create {self.directory.parent}") from exc
        await self.git.run(
            "clone", "--quiet", "--branch", self.branch, "--single-branch", "--", self.repo_url, str(scratch),
            timeout=CLONE_TIMEOUT,
        )
        shutil.rmtree(self.directory, ignore_errors=True)  # a broken or foreign mirror is disposable
        try:
            scratch.rename(self.directory)
        except OSError as exc:
            raise GitError("cannot move the new clone into place") from exc

    async def examine[T](self, fn: Callable[[Path, str], T]) -> T | None:
        """fn(directory, head) in a worker thread while no sync can change the working tree; None before the first
        sync. A sync that falls due meanwhile waits for it."""
        async with self._lock:
            if self.head is None:
                return None
            return await asyncio.to_thread(fn, self.directory, self.head)

    async def renames(self) -> dict[str, str]:
        """{old path: new path} from the history of HEAD; computed once per HEAD, {} on failure."""
        head = self.head
        if head is None:
            return {}
        if self._renames is None or self._renames[0] != head:
            try:
                raw = await self.git.run(*RENAME_LOG_ARGS, cwd=self.directory)
            except GitError:
                return {}
            self._renames = (head, parse_renames(raw))
        return self._renames[1]
