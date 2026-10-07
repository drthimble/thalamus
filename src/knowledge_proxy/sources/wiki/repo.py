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
import signal
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger(__name__)

FETCH_TIMEOUT = 15.0  # default for every git call except clone
MAX_STDERR = 300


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


def parse_renames(raw: bytes) -> dict[str, str]:
    """Output of `git <RENAME_LOG_ARGS>` (newest first) -> {old path: new path}; newest wins."""
    tokens = [t for t in raw.decode("utf-8", errors="replace").split("\0") if t.strip()]
    renames: dict[str, str] = {}
    i = 0
    while i + 2 < len(tokens):
        status, old, new = tokens[i].strip(), tokens[i + 1], tokens[i + 2]
        if status.startswith("R"):
            renames.setdefault(old, new)
            i += 3
        else:
            i += 1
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


class GitError(Exception):
    """A git command failed. The message is generic; git's stderr goes to the log only."""


class Git:
    """Runs git with the isolated environment (`git_env` plus `GIT_BASE_ARGS`)."""

    def __init__(self, home: Path, token: str | None = None):
        self.home = home
        self._env = git_env(home, token)

    async def run(self, *args: str, cwd: Path | None = None, timeout: float = FETCH_TIMEOUT) -> bytes:
        command = args[0]
        # git walks up from cwd to find a repository: with a damaged mirror it would otherwise act on an
        # enclosing one (e.g. a data dir inside a checkout). The ceiling stops the search at cwd itself.
        env = self._env if cwd is None else {**self._env, "GIT_CEILING_DIRECTORIES": str(Path(cwd).absolute().parent)}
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
            detail = " ".join(err.decode("utf-8", errors="replace").split())[:MAX_STDERR]
            log.warning("git %s failed (exit %s): %s", command, proc.returncode, detail)
            raise GitError(f"git {command} failed (exit {proc.returncode})")
        return out
