import asyncio
import base64
import contextlib
import logging
import os
import socket
import stat
import subprocess
import sys
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from thalamus.core.privacy import set_log_queries
from thalamus.sources.wiki.repo import (
    GIT_BASE_ARGS,
    Git,
    GitError,
    WikiMirror,
    auth_header,
    follow_rename,
    git_base_args,
    git_env,
    kill_tree,
    last_name,
    name_status,
    parse_renames,
    remove_tree,
    rename_steps,
)

TOKEN = "SECRET-TOKEN-123"
BASIC = "Basic " + base64.b64encode(f"thalamus:{TOKEN}".encode()).decode()


# --- isolation ------------------------------------------------------------------------------


def test_auth_header_is_basic_with_kp_user():
    assert auth_header(TOKEN) == f"Authorization: {BASIC}"


def test_git_env_is_built_from_scratch(monkeypatch, tmp_path):
    monkeypatch.setenv("GIT_DIR", "/elsewhere")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/hostile")
    env = git_env(tmp_path, windows=False)
    assert set(env) == {"PATH", "HOME", "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL", "GIT_TERMINAL_PROMPT", "LC_ALL"}
    assert (env["HOME"], env["GIT_CONFIG_GLOBAL"], env["GIT_TERMINAL_PROMPT"]) == (str(tmp_path), os.devnull, "0")
    with_token = git_env(tmp_path, TOKEN)
    assert with_token["GIT_CONFIG_COUNT"] == "1"
    assert with_token["GIT_CONFIG_KEY_0"] == "http.extraHeader"
    assert with_token["GIT_CONFIG_VALUE_0"] == f"Authorization: {BASIC}"


def test_git_env_global_config_is_devnull(monkeypatch, tmp_path):
    monkeypatch.setattr(os, "devnull", "nul")  # Windows has no /dev/null
    assert git_env(tmp_path)["GIT_CONFIG_GLOBAL"] == "nul"


def test_git_env_without_path_falls_back_to_the_default_path(monkeypatch, tmp_path):
    monkeypatch.delenv("PATH")
    assert git_env(tmp_path)["PATH"] == os.defpath


def test_windows_git_env_passes_systemroot_and_temp(monkeypatch, tmp_path):
    monkeypatch.setenv("SYSTEMROOT", r"C:\Windows")  # without it git cannot open sockets on Windows
    monkeypatch.setenv("TEMP", r"C:\Temp")
    monkeypatch.delenv("TMP", raising=False)  # absent stays absent
    env = git_env(tmp_path, windows=True)
    assert (env["SYSTEMROOT"], env["TEMP"]) == (r"C:\Windows", r"C:\Temp")
    assert "TMP" not in env
    assert "SYSTEMROOT" not in git_env(tmp_path, windows=False)


def test_windows_git_args_allow_long_paths():
    assert git_base_args(windows=True) == (*GIT_BASE_ARGS, "-c", "core.longpaths=true")


def test_posix_git_args_unchanged():
    assert git_base_args(windows=False) == GIT_BASE_ARGS


def test_kill_tree_on_windows_calls_taskkill(monkeypatch):
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 128)  # taskkill fails on a process that is gone: no error

    monkeypatch.setattr(subprocess, "run", run)
    kill_tree(123, windows=True)
    assert calls == [["taskkill", "/T", "/F", "/PID", "123"]]


class Recorder(BaseHTTPRequestHandler):
    seen: list[tuple[str, str | None]] = []

    def do_GET(self):
        self.seen.append((self.path, self.headers.get("Authorization")))
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="forgejo"')
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture
def http_401():
    Recorder.seen = []
    server = HTTPServer(("127.0.0.1", 0), Recorder)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/tc/facts.git", Recorder.seen
    server.shutdown()
    server.server_close()


async def test_token_arrives_as_basic_header_and_no_credential_helper_runs(http_401, tmp_path, caplog):
    caplog.set_level(logging.INFO)
    url, seen = http_401
    marker = tmp_path / "helper-ran"
    git = Git(tmp_path / "git-home", TOKEN)
    repo = tmp_path / "repo"
    repo.mkdir()
    await git.run("init", "--quiet", cwd=repo)
    with (repo / ".git" / "config").open("a") as config:  # repo-local: only `credential.helper=` can neutralize it
        config.write(f"[credential]\n\thelper = !touch {marker.as_posix()}\n")
    with pytest.raises(GitError) as exc:
        await git.run("ls-remote", url, cwd=repo)
    assert str(exc.value) == "git ls-remote failed (exit 128)"
    assert seen[0] == ("/tc/facts.git/info/refs?service=git-upload-pack", BASIC)
    assert not marker.exists()
    assert "ls-remote failed" in caplog.text  # git's stderr is logged ...
    assert TOKEN not in caplog.text and BASIC.split()[1] not in caplog.text  # ... never the token or the header


async def test_git_never_searches_above_the_mirror(tmp_path):
    git = Git(tmp_path / "git-home")
    outer = tmp_path / "outer"
    mirror = outer / "data" / "mirror"  # a mirror whose `.git` is gone, inside another repository
    mirror.mkdir(parents=True)
    await git.run("init", "--quiet", cwd=outer)
    with pytest.raises(GitError):
        await git.run("rev-parse", "--git-dir", cwd=mirror)


async def test_git_errors_are_generic_and_stderr_goes_to_the_log(remote, tmp_path, caplog):
    caplog.set_level(logging.WARNING)
    set_log_queries(True)
    with pytest.raises(GitError) as exc:
        await Git(tmp_path / "home").run("rev-parse", "--verify", "no-such-ref", cwd=remote.work)
    assert str(exc.value) == "git rev-parse failed (exit 128)"
    assert "no-such-ref" not in str(exc.value)
    assert "fatal" in caplog.text


@pytest.mark.parametrize("on", [False, True], ids=["off", "on"])
async def test_git_stderr_not_logged_without_switch(remote, tmp_path, caplog, on):
    caplog.set_level(logging.WARNING)
    set_log_queries(on)
    with pytest.raises(GitError):
        await Git(tmp_path / "home").run("show", "q_secret", cwd=remote.work)  # git names the revision on stderr
    assert "git show failed (exit 128)" in caplog.text
    assert ("q_secret" in caplog.text) is on


async def test_timeout_kills_git_and_its_http_helper(tmp_path):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()  # accepts connections, never answers
    listener.settimeout(5)
    try:
        url = f"http://127.0.0.1:{listener.getsockname()[1]}/repo.git"
        with pytest.raises(GitError) as exc:
            async with asyncio.timeout(10):  # a regression fails instead of hanging
                await Git(tmp_path / "home").run("ls-remote", url, timeout=0.5)
        assert str(exc.value) == "git ls-remote timed out"
        conn, _ = listener.accept()  # the connection of git-remote-http
        conn.settimeout(5)
        with conn, contextlib.suppress(ConnectionResetError):  # Windows resets it instead of an EOF
            while conn.recv(4096):  # EOF only once the helper is gone too
                pass
    finally:
        listener.close()


@pytest.fixture
def read_only_blocks_delete(monkeypatch):
    """Windows semantics: a read-only file (git's objects) cannot be deleted until its read-only bit is cleared."""
    unlink = os.unlink

    def guarded(path, *, dir_fd=None):
        if not os.stat(path, dir_fd=dir_fd, follow_symlinks=False).st_mode & stat.S_IWRITE:
            raise PermissionError(13, "Access is denied", path)
        unlink(path, dir_fd=dir_fd)

    monkeypatch.setattr(os, "unlink", guarded)


def test_remove_tree_clears_read_only_files(tmp_path, read_only_blocks_delete):
    tree = tmp_path / "clone"
    (tree / "objects").mkdir(parents=True)
    (tree / "objects" / "pack").write_text("x")
    (tree / "objects" / "pack").chmod(0o444)
    remove_tree(tree)
    assert not tree.exists()
    remove_tree(tree)  # a missing tree is fine


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_remove_tree_stays_silent_where_a_write_bit_cannot_help(tmp_path):
    locked = tmp_path / "clone" / "objects"
    locked.mkdir(parents=True)
    locked.chmod(0)  # rmtree cannot even open it
    try:
        remove_tree(tmp_path / "clone")  # leaves what it cannot remove, as ignore_errors=True did
    finally:
        with contextlib.suppress(FileNotFoundError):  # as root mode 0 does not block: the tree is gone
            locked.chmod(0o755)


# --- renames --------------------------------------------------------------------------------


def test_parse_renames_newest_wins():
    raw = b"R100\0b.md\0c.md\0R098\0a.md\0b.md\0\nR090\0a.md\0old.md\0"
    assert parse_renames(raw) == {"b.md": "c.md", "a.md": "b.md"}
    assert parse_renames(b"") == {}


def test_name_status_reads_a_diff_and_a_follow_log():
    diff = b"M\0R.md\0R100\0a.md\0b.md\0C075\0b.md\0copy.md\0"
    assert name_status(diff) == [
        ("", "M", "R.md", "R.md"), ("", "R", "a.md", "b.md"), ("", "C", "b.md", "copy.md"),
    ]
    follow = b"c2\0\nR100\0b.md\0c.md\0c1\0\nA\0b.md\0"  # `--format=%H`: each change after its commit
    assert name_status(follow, commits=True) == [("c2", "R", "b.md", "c.md"), ("c1", "A", "b.md", "b.md")]
    assert name_status(b"") == [] and name_status(b"", commits=True) == []


def test_rename_steps_keep_the_order():
    raw = b"R100\0b.md\0c.md\0R090\0a.md\0b.md\0"
    assert rename_steps(raw) == [("b.md", "c.md"), ("a.md", "b.md")]


def test_follow_rename_needs_an_existing_target():
    renames = {"a.md": "b.md", "b.md": "c.md", "x.md": "gone.md", "p.md": "q.md", "q.md": "p.md"}
    assert follow_rename("a.md", renames, lambda p: p == "c.md") == "c.md"
    assert follow_rename("a.md", renames, lambda p: p in {"b.md", "c.md"}) == "b.md"
    assert follow_rename("x.md", renames, lambda p: False) is None
    assert follow_rename("p.md", renames, lambda p: False) is None  # cycle
    assert follow_rename("unknown.md", renames, lambda p: True) is None


def test_last_name_follows_the_chain_to_its_end():
    renames = {"a.md": "b.md", "b.md": "c.md", "p.md": "q.md", "q.md": "r.md", "r.md": "q.md"}
    assert last_name("a.md", renames) == "c.md"  # whether c.md exists or not
    assert last_name("b.md", renames) == "c.md"
    assert last_name("c.md", renames) is None  # never renamed
    assert last_name("p.md", renames) is None  # the chain runs in a circle: it has no end


# --- mirror ---------------------------------------------------------------------------------


class RecordingGit(Git):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.calls: list[str] = []

    async def run(self, *args, **kwargs):
        self.calls.append(args[0])
        return await super().run(*args, **kwargs)


class HalfCloneGit(RecordingGit):
    """A clone that dies midway: it leaves a partial tree in its target and fails."""

    async def run(self, *args, **kwargs):
        if args[0] != "clone":
            return await super().run(*args, **kwargs)
        self.calls.append("clone")
        target = Path(args[-1])
        (target / ".git").mkdir(parents=True)
        (target / "partial.md").write_text("# Partial\n")
        raise GitError("git clone failed (exit 128)")


class HeldGit(RecordingGit):
    """Every fetch waits for `release` and sets `inside` first."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.inside, self.release = asyncio.Event(), asyncio.Event()

    async def run(self, *args, **kwargs):
        if args[0] == "fetch":
            self.inside.set()
            await self.release.wait()
        return await super().run(*args, **kwargs)


def mirror(tmp_path, url, ttl=60.0, token=None, directory="mirror", branch="main"):
    git = RecordingGit(tmp_path / "git-home", token)
    return WikiMirror("facts_wiki", url, branch, tmp_path / directory, git, ttl)


async def test_token_is_neither_in_argv_nor_in_git_config(remote, tmp_path, monkeypatch):
    calls = []
    original = asyncio.create_subprocess_exec

    async def spy(*args, **kwargs):
        calls.append((args, kwargs["env"]))
        return await original(*args, **kwargs)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spy)
    m = mirror(tmp_path, remote.url, token=TOKEN)
    await m.ensure()
    assert m.head is not None
    encoded = BASIC.split()[1]
    for args, env in calls:
        assert not any(TOKEN in a or encoded in a for a in args)
        assert "http.followRedirects=false" in args  # the header never follows a redirect to another host
        assert env["GIT_CONFIG_VALUE_0"] == f"Authorization: {BASIC}"
    config = (m.directory / ".git" / "config").read_text()
    assert TOKEN not in config and encoded not in config


async def test_first_ensure_clones(remote, tmp_path):
    m = mirror(tmp_path, remote.url)
    await m.ensure()
    assert m.head == remote.git("rev-parse", "HEAD").strip()
    assert (m.error, m.git.calls) == (None, ["clone", "rev-parse"])
    assert m.last_sync is not None
    assert (m.directory / "garden" / "apfelbaum-goldparmäne.md").is_file()


async def test_ttl_gates_fetches(remote, tmp_path):
    m = mirror(tmp_path, remote.url, ttl=60)
    await m.ensure()
    await m.ensure()
    assert m.git.calls.count("fetch") == 0
    m.ttl = 0
    await m.ensure()
    assert m.git.calls.count("fetch") == 1


async def test_parallel_callers_wait_for_one_fetch(remote, tmp_path):
    await mirror(tmp_path, remote.url).ensure()
    m = mirror(tmp_path, remote.url)  # a restarted process: reuses the clone, then fetches
    await asyncio.gather(*(m.ensure() for _ in range(5)))
    assert m.git.calls.count("fetch") == 1
    assert m.git.calls.count("clone") == 0


async def test_a_cancelled_caller_does_not_kill_the_sync(remote, tmp_path):
    # A tool timeout or client abort cancels the caller; a git killed midway leaves ref/index locks behind.
    m = mirror(tmp_path, remote.url)
    caller = asyncio.create_task(m.ensure())
    await asyncio.sleep(0)  # the clone is under way
    caller.cancel()
    with pytest.raises(asyncio.CancelledError):
        await caller
    async with asyncio.timeout(30):
        await m.ensure()  # waits for the sync that goes on
    assert m.head == remote.git("rev-parse", "HEAD").strip()
    assert (m.error, m.git.calls) == (None, ["clone", "rev-parse"])  # one clone: the first was not interrupted
    assert not list((m.directory / ".git").rglob("*.lock"))


async def test_invalidate_outlasts_a_running_sync(remote, tmp_path):
    m = WikiMirror("facts_wiki", remote.url, "main", tmp_path / "mirror", HeldGit(tmp_path / "git-home"), 60.0)
    await m.ensure()  # the clone
    await m.invalidate()
    sync = asyncio.create_task(m.ensure())
    await m.git.inside.wait()  # this sync fetched before a write pushed ...
    invalidated = asyncio.create_task(m.invalidate())  # ... and the write ends now
    m.git.release.set()
    await asyncio.gather(sync, invalidated)
    await m.ensure()
    assert m.git.calls.count("fetch") == 2  # the sync in flight did not count as fresh


async def test_new_commits_arrive(remote, tmp_path):
    m = mirror(tmp_path, remote.url, ttl=0)
    await m.ensure()
    head = remote.commit("add a page", {"homelab/new.md": "# New\n"})
    await m.ensure()
    assert m.head == head
    assert (m.directory / "homelab" / "new.md").is_file()


async def test_dead_remote_keeps_the_last_good_state(remote, tmp_path):
    m = mirror(tmp_path, remote.url, ttl=0)
    await m.ensure()
    await m.ensure()  # a successful fetch after the clone
    head, synced = m.head, m.last_sync
    remote.bare.rename(remote.bare.with_name("gone.git"))
    await m.ensure()
    assert (m.head, m.last_sync, m.error) == (head, synced, "git fetch failed (exit 128)")
    restarted = mirror(tmp_path, remote.url)
    await restarted.ensure()
    assert restarted.head == head
    assert restarted.error == "git fetch failed (exit 128)"
    assert restarted.last_sync is not None  # time of the last successful sync, from our marker


async def test_adopted_clone_reports_the_last_good_sync_not_the_last_fetch_attempt(remote, tmp_path):
    m = mirror(tmp_path, remote.url, ttl=0)
    await m.ensure()
    backdated = datetime(2020, 9, 13, 12, 26, 40, tzinfo=UTC)
    os.utime(m.directory / ".git" / "thalamus-synced", (backdated.timestamp(),) * 2)
    remote.bare.rename(remote.bare.with_name("gone.git"))
    await m.ensure()  # fails, and git rewrites FETCH_HEAD even so
    restarted = mirror(tmp_path, remote.url)
    await restarted.ensure()
    assert restarted.last_sync == backdated


async def test_defective_clone_is_replaced(remote, tmp_path):
    await mirror(tmp_path, remote.url).ensure()
    (tmp_path / "mirror" / ".git" / "HEAD").write_text("garbage\n")
    m = mirror(tmp_path, remote.url)
    await m.ensure()
    assert "clone" in m.git.calls
    assert (m.head, m.error) == (remote.git("rev-parse", "HEAD").strip(), None)


async def test_a_clone_with_read_only_objects_is_replaced(remote, tmp_path, read_only_blocks_delete):
    await mirror(tmp_path, remote.url).ensure()
    (tmp_path / "mirror" / ".git" / "HEAD").write_text("garbage\n")  # the objects git wrote stay read-only
    m = mirror(tmp_path, remote.url)
    await m.ensure()
    assert "clone" in m.git.calls
    assert (m.head, m.error) == (remote.git("rev-parse", "HEAD").strip(), None)


async def test_killed_clone_is_never_adopted(remote, tmp_path):
    m = mirror(tmp_path, remote.url)
    m.git = HalfCloneGit(tmp_path / "git-home")
    await m.ensure()
    assert (m.head, m.error) == (None, "git clone failed (exit 128)")
    assert not m.directory.exists()  # the partial tree stays in a scratch directory, nothing to adopt
    restarted = mirror(tmp_path, remote.url)
    await restarted.ensure()  # the scratch directory of the dead clone is still there
    assert restarted.git.calls == ["clone", "rev-parse"]
    assert (restarted.head, restarted.error) == (remote.git("rev-parse", "HEAD").strip(), None)
    assert not (restarted.directory / "partial.md").exists()


async def test_changed_branch_clones_again(remote, tmp_path):
    remote.git("switch", "--quiet", "-c", "dev")
    (remote.work / "dev.md").write_text("# Dev\n")
    remote.git("add", "-A")
    remote.git("commit", "--quiet", "-m", "on dev")
    remote.git("push", "--quiet", "origin", "dev")
    dev_head = remote.git("rev-parse", "HEAD").strip()
    await mirror(tmp_path, remote.url).ensure()
    m = mirror(tmp_path, remote.url, branch="dev")
    await m.ensure()
    assert "clone" in m.git.calls
    assert (m.head, m.error) == (dev_head, None)
    assert (m.directory / "dev.md").is_file()


async def test_a_tag_named_like_the_remote_branch_does_not_pin_the_mirror(remote, tmp_path):
    remote.git("tag", "origin/main")
    remote.git("push", "--quiet", "origin", "refs/tags/origin/main")
    m = mirror(tmp_path, remote.url, ttl=0)
    await m.ensure()
    head = remote.commit("move on", {"homelab/new.md": "# New\n"})
    await m.ensure()
    assert (m.head, m.error) == (head, None)


async def test_changed_repo_url_clones_again(remote, tmp_path):
    await mirror(tmp_path, remote.url).ensure()
    other = tmp_path / "other.git"
    remote.git("clone", "--quiet", "--bare", str(remote.bare), str(other), cwd=tmp_path)
    m = mirror(tmp_path, other.as_uri())
    await m.ensure()
    assert "clone" in m.git.calls
    assert remote.git("config", "--get", "remote.origin.url", cwd=m.directory).strip() == other.as_uri()


async def test_failed_clone_is_retried_after_the_ttl(tmp_path):
    m = mirror(tmp_path, (tmp_path / "missing.git").as_uri(), ttl=60)
    await m.ensure()
    assert (m.head, m.error) == (None, "git clone failed (exit 128)")
    await m.ensure()
    assert m.git.calls == ["clone"]
    m.ttl = 0
    await m.ensure()
    assert m.git.calls == ["clone", "clone"]


async def test_renames_come_from_history_once_per_head(remote, tmp_path):
    m = mirror(tmp_path, remote.url)
    assert await m.renames() == {}  # no clone yet
    await m.ensure()
    assert await m.renames() == {"old-name.md": "kitchen/new-name.md"}
    await m.renames()
    assert m.git.calls.count("log") == 1
