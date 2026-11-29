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
import re
import shutil
import signal
import stat
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path

from thalamus.core.privacy import detail
from thalamus.core.source import one_line

log = logging.getLogger(__name__)

IS_WINDOWS = sys.platform == "win32"
FETCH_TIMEOUT = 15.0  # default for every git call except clone
COMMIT_ID = re.compile(r"[0-9a-f]{7,40}")  # a full or short commit id in lower case


def auth_header(token: str) -> str:
    """HTTP header git sends to the wiki remote: the token as Basic password. The forges (Forgejo, GitLab, GitHub)
    take the user from the token and do not check the user name."""
    return "Authorization: Basic " + base64.b64encode(f"thalamus:{token}".encode()).decode()


def git_env(home: Path, token: str | None = None, windows: bool = IS_WINDOWS) -> dict[str, str]:
    """A clean environment for every git call: no system/global config, no prompts, own HOME.

    The token travels only as `http.extraHeader` via GIT_CONFIG_* variables, never in a URL,
    `.git/config` or the argument list. Use together with `-c credential.helper=`.
    On Windows SYSTEMROOT (without it no sockets), TEMP and TMP pass through when set.
    """
    env = {
        "PATH": os.environ.get("PATH", os.defpath),
        "HOME": str(home),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "LC_ALL": "C",
    }
    if windows:
        env.update({name: os.environ[name] for name in ("SYSTEMROOT", "TEMP", "TMP") if name in os.environ})
    if token:
        env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="http.extraHeader", GIT_CONFIG_VALUE_0=auth_header(token))
    return env


GIT_BASE_ARGS = ("-c", "credential.helper=", "-c", "core.quotePath=false", "-c", "http.followRedirects=false")


def git_base_args(windows: bool = IS_WINDOWS) -> tuple[str, ...]:
    """`GIT_BASE_ARGS`, on Windows with long paths: without the system config git there lacks `core.longpaths`."""
    return (*GIT_BASE_ARGS, "-c", "core.longpaths=true") if windows else GIT_BASE_ARGS


def kill_tree(pid: int, windows: bool = IS_WINDOWS) -> None:
    """Kill git and its helpers (git-remote-http); a process that is gone already is fine."""
    if windows:  # taskkill fails on a process that is gone; there is nothing left to do then
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(pid)], stdin=subprocess.DEVNULL, capture_output=True, check=False
        )
    else:  # git runs in its own process group (`start_new_session`)
        with contextlib.suppress(ProcessLookupError):
            os.killpg(pid, signal.SIGKILL)


def remove_tree(path: Path) -> None:
    """Like `shutil.rmtree(path, ignore_errors=True)`, but also removes read-only files: on Windows git's objects
    are read-only and cannot be deleted until that is cleared. What still cannot be removed stays, silently."""

    def writable_again(func: Callable[[str], object], name: str, _exc: BaseException) -> None:
        if func not in (os.unlink, os.rmdir):  # e.g. os.open of a folder without rights: a write bit cannot help
            return
        with contextlib.suppress(OSError):
            mode = os.lstat(name).st_mode
            if not stat.S_ISLNK(mode):  # chmod follows links: a wiki's link may point out of the tree
                os.chmod(name, mode | stat.S_IWRITE)
            func(name)

    shutil.rmtree(path, onexc=writable_again)


RENAME_LOG_ARGS = ("log", "-M", "--diff-filter=R", "--name-status", "-z", "--format=", "HEAD")


def literal(path: str) -> str:
    """`path` as a git pathspec without magic: `[`, `*`, `?` or a leading `:` in a page name stay plain characters."""
    return f":(literal){path}"


def name_status(raw: bytes, commits: bool = False) -> list[tuple[str, str, str, str]]:
    """Output of a diff or log with `--name-status -z` -> [(commit, status letter, old path, new path)] in output
    order; the paths are equal unless renamed or copied. With `commits` the log has `--format=%H` and one change per
    commit, as a `--follow` log has (`<id>\\0\\n<status>\\0<path>[\\0<new path>]\\0`); else the commit is ""."""
    tokens = raw.decode("utf-8", "replace").split("\0")
    head = 1 if commits else 0  # tokens before the status: the commit id
    found, i = [], 0
    while i + head + 1 < len(tokens):
        status = tokens[i + head].strip()[:1]
        paths = 2 if status in ("R", "C") else 1  # R094 old new
        found.append((tokens[i].strip() if commits else "", status, tokens[i + head + 1], tokens[i + head + paths]))
        i += head + 1 + paths
    return found


def rename_steps(raw: bytes) -> list[tuple[str, str]]:
    """Output of a `log -M --diff-filter=R --name-status -z --format=` -> [(old path, new path)] in output order
    (newest first)."""
    return [(old, new) for _, status, old, new in name_status(raw) if status == "R"]


def parse_renames(raw: bytes) -> dict[str, str]:
    """Output of `git <RENAME_LOG_ARGS>` (newest first) -> {old path: new path}; newest wins."""
    renames: dict[str, str] = {}
    for old, new in rename_steps(raw):
        renames.setdefault(old, new)
    return renames


def _later_names(path: str, renames: dict[str, str]) -> Iterator[str]:
    """The names along the old -> new chain from `path`, in order, up to a name seen before (a circle)."""
    seen = {path}
    while path in renames and renames[path] not in seen:
        path = renames[path]
        seen.add(path)
        yield path


def follow_rename(path: str, renames: dict[str, str], exists: Callable[[str], bool]) -> str | None:
    """Follow old -> new chains; return a path that exists at HEAD, or None."""
    return next((name for name in _later_names(path, renames) if exists(name)), None)


def last_name(path: str, renames: dict[str, str]) -> str | None:
    """The end of the old -> new chain from `path`, whether a page has that name at HEAD or not (a page renamed and
    later deleted); None if `path` was never renamed or the chain runs in a circle."""
    chain = list(_later_names(path, renames))
    return chain[-1] if chain and chain[-1] not in renames else None  # a chain that goes on from its end is a circle


class GitError(Exception):
    """A git command failed. The message is generic; git's stderr goes to the log only."""


class Git:
    """Runs git with the isolated environment (`git_env` plus `git_base_args()`)."""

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

    async def run(self, *args: str, cwd: Path | None = None, timeout: float = FETCH_TIMEOUT) -> bytes:
        command = args[0]
        env = dict(self._env)
        if cwd is not None:
            # git walks up from cwd to find a repository: with a damaged mirror it would otherwise act on an
            # enclosing one (e.g. a data dir inside a checkout). The ceiling stops the search at cwd itself.
            env["GIT_CEILING_DIRECTORIES"] = str(Path(cwd).absolute().parent)
        try:
            self.home.mkdir(parents=True, exist_ok=True)
            proc = await asyncio.create_subprocess_exec(
                "git",
                *git_base_args(),
                *args,
                cwd=cwd,
                env=env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True,  # own process group: a kill also reaches git-remote-http (Windows: ignored)
            )
        except OSError as exc:
            log.warning("git %s could not start: %s: %s", command, type(exc).__name__, detail(exc))
            raise GitError(f"git {command} could not start") from None
        try:
            async with asyncio.timeout(timeout):
                out, err = await proc.communicate()
        except TimeoutError:
            log.warning("git %s timed out after %g s", command, timeout)
            raise GitError(f"git {command} timed out") from None
        finally:
            if proc.returncode is None:  # timeout or cancellation: never leave git or its helpers running
                kill_tree(proc.pid)
                await proc.wait()
        if proc.returncode != 0:
            stderr = one_line(err.decode("utf-8", errors="replace"))
            log.warning("git %s failed (exit %s): %s", command, proc.returncode, detail(stderr))
            raise GitError(f"git {command} failed (exit {proc.returncode})")
        return out


CLONE_TIMEOUT = 120.0


def _synced_at(directory: Path) -> datetime | None:
    """Time of the last successful sync, from our own marker. FETCH_HEAD would not do: git rewrites it on
    failed fetches too, and a fresh clone never writes it."""
    try:
        return datetime.fromtimestamp((directory / ".git" / "thalamus-synced").stat().st_mtime, UTC)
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

    async def idle(self) -> None:
        """Return once no sync runs: one in flight ends first, also one whose caller gave up (see ensure). Bounded
        by git's own timeouts."""
        async with self._lock:
            pass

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
                self.last_sync = datetime.now(UTC)
                with contextlib.suppress(OSError):  # best effort: without the marker a restart just reports no time
                    marker = self.directory / ".git" / "thalamus-synced"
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
        remove_tree(scratch)
        try:
            self.directory.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise GitError(f"cannot create {self.directory.parent}") from exc
        await self.git.run(
            "clone", "--quiet", "--branch", self.branch, "--single-branch", "--", self.repo_url, str(scratch),
            timeout=CLONE_TIMEOUT,
        )
        remove_tree(self.directory)  # a broken or foreign mirror is disposable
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
