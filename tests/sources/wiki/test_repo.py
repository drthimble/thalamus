import asyncio
import base64
import logging
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from knowledge_proxy.sources.wiki.repo import Git, GitError, auth_header, follow_rename, git_env, parse_renames

TOKEN = "SECRET-TOKEN-123"
BASIC = "Basic " + base64.b64encode(f"kp:{TOKEN}".encode()).decode()


# --- isolation ------------------------------------------------------------------------------


def test_auth_header_is_basic_with_kp_user():
    assert auth_header(TOKEN) == f"Authorization: {BASIC}"


def test_git_env_is_built_from_scratch(monkeypatch, tmp_path):
    monkeypatch.setenv("GIT_DIR", "/elsewhere")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/hostile")
    env = git_env(tmp_path)
    assert set(env) == {"PATH", "HOME", "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL", "GIT_TERMINAL_PROMPT", "LC_ALL"}
    assert (env["HOME"], env["GIT_CONFIG_GLOBAL"], env["GIT_TERMINAL_PROMPT"]) == (str(tmp_path), "/dev/null", "0")
    with_token = git_env(tmp_path, TOKEN)
    assert with_token["GIT_CONFIG_COUNT"] == "1"
    assert with_token["GIT_CONFIG_KEY_0"] == "http.extraHeader"
    assert with_token["GIT_CONFIG_VALUE_0"] == f"Authorization: {BASIC}"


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


async def test_token_arrives_as_basic_header_and_no_credential_helper_runs(http_401, tmp_path):
    url, seen = http_401
    marker = tmp_path / "helper-ran"
    git = Git(tmp_path / "git-home", TOKEN)
    repo = tmp_path / "repo"
    repo.mkdir()
    await git.run("init", "--quiet", cwd=repo)
    with (repo / ".git" / "config").open("a") as config:  # repo-local: only `credential.helper=` can neutralize it
        config.write(f"[credential]\n\thelper = !touch {marker}\n")
    with pytest.raises(GitError) as exc:
        await git.run("ls-remote", url, cwd=repo)
    assert str(exc.value) == "git ls-remote failed (exit 128)"
    assert seen[0] == ("/tc/facts.git/info/refs?service=git-upload-pack", BASIC)
    assert not marker.exists()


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
    with pytest.raises(GitError) as exc:
        await Git(tmp_path / "home").run("rev-parse", "--verify", "no-such-ref", cwd=remote.work)
    assert str(exc.value) == "git rev-parse failed (exit 128)"
    assert "no-such-ref" not in str(exc.value)
    assert "fatal" in caplog.text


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
        while conn.recv(4096):  # EOF only once the helper is gone too
            pass
        conn.close()
    finally:
        listener.close()


# --- renames --------------------------------------------------------------------------------


def test_parse_renames_newest_wins():
    raw = b"R100\0b.md\0c.md\0R098\0a.md\0b.md\0\nR090\0a.md\0old.md\0"
    assert parse_renames(raw) == {"b.md": "c.md", "a.md": "b.md"}
    assert parse_renames(b"") == {}


def test_follow_rename_needs_an_existing_target():
    renames = {"a.md": "b.md", "b.md": "c.md", "x.md": "gone.md", "p.md": "q.md", "q.md": "p.md"}
    assert follow_rename("a.md", renames, lambda p: p == "c.md") == "c.md"
    assert follow_rename("a.md", renames, lambda p: p in {"b.md", "c.md"}) == "b.md"
    assert follow_rename("x.md", renames, lambda p: False) is None
    assert follow_rename("p.md", renames, lambda p: False) is None  # cycle
    assert follow_rename("unknown.md", renames, lambda p: True) is None
