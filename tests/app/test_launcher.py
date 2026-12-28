"""thalamus.app.launcher: `thalamus app` takes the instance's lock, serves the pages and /mcp on one port of 127.0.0.1,
hands over to an app of the instance that runs already, and stops one (--quit) or names its start URL (--url)."""

import asyncio
import json
import logging
import os
import re
import signal
import socket
import time
import tomllib

import httpx2
import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from mcp.shared.exceptions import MCPError

from fakes import SERVED, FakeSource
from thalamus.app import instance as instance_module
from thalamus.app import launcher, running
from thalamus.app.instance import InstanceLock, load_or_create_secret, open_instance, try_lock
from thalamus.app.launcher import PortTaken, bind_port, main, run_app
from thalamus.app.running import find_running, start_url, stop_running, wait_for_turn
from thalamus.core.privacy import set_log_queries
from thalamus.core.userdb import UserDb

SOURCE = '\n[sources.alpha]\nwiki = "kp_fake"\npurpose = "Alpha."\n'


def config_file(tmp_path, port=8700, extra="", log_queries=False):
    path = tmp_path / "thalamus.toml"
    server = f"[server]\nport = {port}\n" + ("log_queries = true\n" if log_queries else "")
    path.write_text(server + "\n[wikis.kp_fake]\n" + SERVED + SOURCE + extra, encoding="utf-8")
    return path


def fake_builders():
    def build(name, section, app):
        return FakeSource(name, purpose=section.get("purpose", "Fake source."))

    return {"wiki": build}


@pytest.fixture(autouse=True)
def opened(monkeypatch):
    """The URLs the launcher opens in the browser (none really opens)."""
    urls = []
    monkeypatch.setattr(launcher.webbrowser, "open", urls.append)
    return urls


async def wait_until(condition, task, rounds=500):
    for _ in range(rounds):
        if task.done():
            task.result()
            raise AssertionError("run_app ended early")
        if condition():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not met in time")


async def started(tmp_path, extra="", log_queries=False):
    """run_app on a free port as a task, once it serves: (instance, secret, port, task)."""
    instance = open_instance(str(config_file(tmp_path, extra=extra, log_queries=log_queries)))
    secret = load_or_create_secret(instance)
    sock = socket.create_server(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    task = asyncio.create_task(
        run_app(instance, secret=secret, sock=sock, browser=False, builders=fake_builders(), interval=0.05)
    )
    await wait_until(instance.app_json.exists, task)
    return instance, secret, port, task


async def stopped(instance, secret, task):
    assert await asyncio.to_thread(stop_running, instance, secret) == "not running"  # run_app holds no lock
    task.cancel()
    await asyncio.wait({task})


def test_port_taken_is_a_clear_error(tmp_path):
    with socket.create_server(("127.0.0.1", 0)) as busy:
        port = busy.getsockname()[1]
        with pytest.raises(PortTaken) as exc:
            bind_port(port)
    assert str(exc.value) == f"port {port} is taken"


def test_bind_port_listens_on_loopback(tmp_path):
    with socket.create_server(("127.0.0.1", 0)) as probe:
        free = probe.getsockname()[1]
    with bind_port(free) as sock:
        assert sock.getsockname() == ("127.0.0.1", free)
        with socket.create_connection(("127.0.0.1", free), timeout=1):
            pass  # listen() was called: the connection is accepted into the backlog


def test_bind_port_listens_on_every_address(tmp_path):
    with socket.create_server(("127.0.0.1", 0)) as probe:
        free = probe.getsockname()[1]
    with bind_port(free, "0.0.0.0") as sock:
        assert sock.getsockname() == ("0.0.0.0", free)
        with socket.create_connection(("127.0.0.1", free), timeout=1):
            pass  # the launcher, Spine and the pages still reach it on 127.0.0.1


def test_app_refuses_a_single_other_host(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(instance_module, "default_home", lambda: tmp_path / "home")
    path = config_file(tmp_path)
    path.write_text(path.read_text().replace("[server]\n", '[server]\nhost = "192.168.1.5"\n', 1))
    assert main(str(path), None, browser=False) == 2
    err = capsys.readouterr().err
    assert "[server] host = '192.168.1.5'" in err and '"127.0.0.1"' in err and '"0.0.0.0"' in err


def test_url_exit_1_when_not_running(tmp_path, capsys):
    assert main(str(config_file(tmp_path)), None, url=True) == 1
    assert capsys.readouterr().out == ""
    assert sorted(p.name for p in tmp_path.iterdir()) == ["thalamus.toml"]  # nothing created


def test_url_and_quit_of_a_missing_config_exit_2(tmp_path, capsys):
    assert main(str(tmp_path / "nope.toml"), None, url=True) == 2
    assert main(str(tmp_path / "nope.toml"), None, quit=True) == 2
    assert "config file not found" in capsys.readouterr().err


def test_quit_not_running_creates_nothing(tmp_path, monkeypatch, capsys):
    home = tmp_path / "home"
    monkeypatch.setattr(instance_module, "default_home", lambda: home)
    assert main(None, None, quit=True) == 0
    assert "not running" in capsys.readouterr().out
    assert not home.exists()


def test_a_missing_key_is_not_taken_for_an_app_that_does_not_run(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(launcher, "QUIT_TIMEOUT", 0.1)
    config = config_file(tmp_path)
    instance = open_instance(str(config))
    load_or_create_secret(instance)
    with try_lock(instance):  # as a running app holds it
        instance.secret_path.unlink()
        for call in ({"quit": True}, {"url": True}):
            assert main(str(config), None, **call) == 2
            out, err = capsys.readouterr()
            assert out == "" and str(instance.secret_path) in err and err.startswith("thalamus app: ")
    assert main(str(config), None, quit=True) == 0 and main(str(config), None, url=True) == 1
    assert not instance.secret_path.exists()


def test_wait_for_turn_asks_no_app_before_the_holder_made_the_secret(tmp_path, monkeypatch):
    # The start that holds the lock creates the secret; until then no app of the instance can answer, and a waiting
    # start asks none and creates none.
    instance = open_instance(str(config_file(tmp_path)))
    calls = []

    def answers_once_asked(instance, secret):
        calls.append(secret)
        return 4711

    monkeypatch.setattr(running, "find_running", answers_once_asked)
    with try_lock(instance):
        assert wait_for_turn(instance, timeout=0.1, interval=0.01) == (None, None, None)
        assert calls == [] and not instance.secret_path.exists()
        secret = load_or_create_secret(instance)  # the holder's, under its lock
        assert wait_for_turn(instance, timeout=5, interval=0.01) == (None, 4711, secret)


def test_wait_for_turn_takes_the_lock_once_the_holder_ends(tmp_path, monkeypatch):
    instance = open_instance(str(config_file(tmp_path)))
    secret = load_or_create_secret(instance)
    held = try_lock(instance)
    calls = []

    def ends_on_the_second_call(instance, secret):
        calls.append(secret)
        if len(calls) == 2:
            held.release()  # the other start quits: it answers no more and lets go

    monkeypatch.setattr(running, "find_running", ends_on_the_second_call)
    lock, port, read = wait_for_turn(instance, timeout=5, interval=0.01)
    try:
        assert isinstance(lock, InstanceLock) and port is None and read == secret
        assert calls == [secret] * 2
    finally:
        lock.release()


def test_a_start_beside_an_app_whose_secret_is_gone_says_so_soon(tmp_path, monkeypatch, capsys):
    # Spine shows the output of this start and waits no longer for it than the start waits for its turn.
    path = config_file(tmp_path)
    instance = open_instance(str(path))
    monkeypatch.setattr(running, "KEY_GRACE", 0.2)
    with try_lock(instance):
        began = time.monotonic()
        assert main(str(path), None, browser=False) == 2
        assert 0.2 <= time.monotonic() - began < 5
    err = capsys.readouterr().err
    assert err.startswith("thalamus app: an app of ") and f"{instance.secret_path} is missing" in err
    assert not instance.secret_path.exists()


def test_a_database_that_cannot_be_written_is_a_message(tmp_path, capsys):
    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    path = config_file(tmp_path, port=port)
    instance = open_instance(str(path))
    UserDb(instance.db_path).close()
    instance.db_path.chmod(0o400)
    try:
        assert main(str(path), None, browser=False) == 2
    finally:
        instance.db_path.chmod(0o600)
    assert capsys.readouterr().err.startswith(f"thalamus app: {instance.db_path}: ")


def test_main_creates_the_secret_only_with_the_lock(tmp_path, monkeypatch, capsys):
    # The first start of an instance whose lock another start holds creates no secret: the holder does, once.
    path = config_file(tmp_path)
    instance = open_instance(str(path))
    monkeypatch.setattr(launcher, "START_TIMEOUT", 0.2)
    served = []
    monkeypatch.setattr(launcher, "_serve_locked", lambda instance, secret, *, browser: served.append(secret) or 0)
    with try_lock(instance):
        assert main(str(path), None, browser=False) == 2
    assert "another start of this instance holds" in capsys.readouterr().err
    assert served == [] and not instance.secret_path.exists()
    assert main(str(path), None, browser=False) == 0
    assert served == [load_or_create_secret(instance)]


def test_main_refuses_an_empty_secret(tmp_path, capsys):
    path = config_file(tmp_path)
    instance = open_instance(str(path))
    instance.secret_path.write_text("\n", encoding="utf-8")
    assert main(str(path), None, browser=False) == 2
    assert "app.secret is empty" in capsys.readouterr().err


async def test_find_running_rejects_wrong_proof(tmp_path):
    instance = open_instance(str(config_file(tmp_path)))
    secret = load_or_create_secret(instance)

    async def answer(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        body = json.dumps({"app": "thalamus", "instance": instance.instance_id, "proof": "0" * 64}).encode()
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n")
        writer.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(answer, "127.0.0.1", 0)
    async with server:
        port = server.sockets[0].getsockname()[1]
        instance.app_json.write_text(json.dumps({"port": port, "pid": 1, "instance": instance.instance_id}))
        assert await asyncio.to_thread(find_running, instance, secret) is None


async def test_run_app_end_to_end(tmp_path):
    instance, secret, port, task = await started(tmp_path)
    try:
        written = json.loads(instance.app_json.read_text())
        assert written["port"] == port and written["instance"] == instance.instance_id
        assert await asyncio.to_thread(find_running, instance, secret) == port
        async with httpx2.AsyncClient(base_url=f"http://127.0.0.1:{port}") as web:
            assert (await web.get(f"/start?key={secret}")).status_code == 303
            page = await web.get("/sources")
            assert page.status_code == 200 and "Thalamus" in page.text
        db = UserDb(instance.db_path)
        try:
            (user,) = db.users()
            token = db.add_token(user.name, "t", "claude_code", None)
        finally:
            db.close()
        async with Client(f"http://127.0.0.1:{port}/mcp", auth=token) as mcp:
            assert "alpha_echo" in {tool.name for tool in await mcp.list_tools()}
        lock = instance_module.try_lock(instance)  # as main does: the lock is the launcher's, not run_app's
        assert await asyncio.to_thread(stop_running, instance, secret, timeout=0.3) == "timeout"
        await asyncio.wait_for(task, 10)  # the /quit of stop_running ended it
        lock.release()
    finally:
        if not task.done():
            task.cancel()
            await asyncio.wait({task})
    assert not instance.app_json.exists()
    assert await asyncio.to_thread(stop_running, instance, secret) == "not running"


async def test_forwarded_headers_do_not_name_the_client(tmp_path, monkeypatch):
    """The pages look at the connection's address: a header could name another one, with FORWARDED_ALLOW_IPS=* also
    from another computer. A reverse proxy on this computer counts as this computer."""
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "*")
    instance, secret, port, task = await started(tmp_path)
    try:
        async with httpx2.AsyncClient(base_url=f"http://127.0.0.1:{port}") as web:
            r = await web.get("/health", headers={"X-Forwarded-For": "192.168.1.7"})
        assert r.status_code == 200
    finally:
        await stopped(instance, secret, task)


async def test_stop_running_stops_a_locked_app(tmp_path):
    instance, secret, port, task = await started(tmp_path)
    lock = instance_module.try_lock(instance)

    async def release_when_done():
        await asyncio.wait({task})
        lock.release()  # main leaves `with lock:` once run_app has returned

    releaser = asyncio.create_task(release_when_done())
    assert await asyncio.to_thread(stop_running, instance, secret) == "stopped"
    await releaser
    assert not instance.app_json.exists()


async def test_second_start_hands_over(tmp_path, capsys, opened):
    instance, secret, port, task = await started(tmp_path)
    lock = try_lock(instance)  # as main does
    try:
        assert await asyncio.to_thread(main, str(instance.config_path), None, browser=False) == 0
        assert opened == []
        assert await asyncio.to_thread(main, str(instance.config_path), None) == 0
        assert opened == [start_url(port, secret)]
        assert f"thalamus is already running: http://127.0.0.1:{port}" in capsys.readouterr().out
        assert await asyncio.to_thread(main, str(instance.config_path), None, url=True) == 0
        assert capsys.readouterr().out.strip() == start_url(port, secret)
    finally:
        lock.release()
        await stopped(instance, secret, task)


async def test_app_ignores_clients_section(tmp_path):
    instance, secret, port, task = await started(tmp_path, extra="\n[clients.x]\nnonsense = 5\n")
    await stopped(instance, secret, task)
    assert task.cancelled()
    assert not instance.app_json.exists()


def test_include_added_on_start(tmp_path, capsys):
    spine = tmp_path / "spine.toml"
    spine.write_text("[wikis.s]\n" + SERVED, encoding="utf-8")
    with socket.create_server(("127.0.0.1", 0)) as busy:
        port = busy.getsockname()[1]
        config = config_file(tmp_path, port=port)
        assert main(str(config), str(spine), browser=False) == 2
    err = capsys.readouterr().err
    assert err == f"thalamus app: port {port} is taken; change [server] port in {config}\n"
    assert tomllib.loads(config.read_text(encoding="utf-8"))["include"] == [str(spine)]
    assert (tmp_path / "logs" / "thalamus.log").read_text().count("is taken") == 1


def test_a_broken_own_file_is_a_config_error(tmp_path, capsys):
    with socket.create_server(("127.0.0.1", 0)) as busy:  # were the file taken, the start would still fail
        config = config_file(tmp_path, port=busy.getsockname()[1], extra="\n[nonsense]\n")
        assert main(str(config), None, browser=False) == 2
    assert "config error: unknown top-level key(s): nonsense" in capsys.readouterr().err


@pytest.mark.skipif(not hasattr(signal, "SIGHUP"), reason="no SIGHUP on Windows")
async def test_sighup_stops_the_app_cleanly(tmp_path):
    instance, secret, port, task = await started(tmp_path)
    os.kill(os.getpid(), signal.SIGHUP)  # a closed terminal, a logout
    await asyncio.wait_for(task, 10)  # ends without an error, not cancelled
    assert not instance.app_json.exists()
    assert signal.getsignal(signal.SIGHUP) is signal.SIG_DFL  # put back


@pytest.mark.skipif(not hasattr(signal, "SIGHUP"), reason="no SIGHUP on Windows")
async def test_an_ignored_sighup_stays_ignored(tmp_path):
    previous = signal.signal(signal.SIGHUP, signal.SIG_IGN)  # nohup thalamus app &
    try:
        instance, secret, port, task = await started(tmp_path)
        assert signal.getsignal(signal.SIGHUP) is signal.SIG_IGN
        await stopped(instance, secret, task)
        assert signal.getsignal(signal.SIGHUP) is signal.SIG_IGN
    finally:
        signal.signal(signal.SIGHUP, previous)


def test_an_unwritable_app_json_names_the_file(tmp_path, capsys):
    with socket.create_server(("127.0.0.1", 0)) as probe:
        free = probe.getsockname()[1]
    config = config_file(tmp_path, port=free)
    (tmp_path / "app.json").mkdir()  # a folder where app.json should be written
    assert main(str(config), None, browser=False) == 2
    err = capsys.readouterr().err
    assert str(tmp_path / "app.json") in err and "cannot serve" not in err


async def _new_token(web, port, secret):
    """Log in with the start URL and make a Claude Code token for the first user on the page Access."""
    assert (await web.get(f"/start?key={secret}")).status_code == 303
    origin = {"Origin": f"http://127.0.0.1:{port}"}
    created = await web.post("/access/new", data={"kind": "claude_code", "user": "me", "name": "t"}, headers=origin)
    assert created.status_code == 200
    (token,) = re.findall(r'id="token">([A-Za-z0-9_-]+)<', created.text)
    return token, origin


async def test_deleted_token_refused_next_request(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "_os_account", lambda: "me")
    instance, secret, port, task = await started(tmp_path)
    try:
        async with httpx2.AsyncClient(base_url=f"http://127.0.0.1:{port}") as web:
            token, origin = await _new_token(web, port, secret)
            async with Client(f"http://127.0.0.1:{port}/mcp", auth=token) as mcp:
                assert "alpha_echo" in {tool.name for tool in await mcp.list_tools()}
                bearer = {"Authorization": f"Bearer {token}"}
                assert (await web.post("/mcp", json={}, headers=bearer)).status_code != 401
                deleted = await web.post("/access/me/t/delete", headers=origin)
                assert deleted.status_code == 303
                with pytest.raises(MCPError):
                    await mcp.list_tools()  # the same session, no reconnect: the next request is refused
            assert (await web.post("/mcp", json={}, headers=bearer)).status_code == 401
    finally:
        await stopped(instance, secret, task)


async def test_rights_change_applies_to_next_request(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "_os_account", lambda: "me")
    beta = '\n[sources.beta]\nwiki = "kp_fake"\npurpose = "Beta."\n'
    instance, secret, port, task = await started(tmp_path, extra=beta)
    try:
        async with httpx2.AsyncClient(base_url=f"http://127.0.0.1:{port}") as web:
            token, origin = await _new_token(web, port, secret)  # "me" reads @all
            async with Client(f"http://127.0.0.1:{port}/mcp", auth=token) as mcp:
                assert {"alpha_echo", "beta_echo"} <= {tool.name for tool in await mcp.list_tools()}
                saved = await web.post("/users/user", data={"name": "me", "read": ["alpha"]}, headers=origin)
                assert saved.status_code == 303
                tools = {tool.name for tool in await mcp.list_tools()}  # the same session, no reconnect
                assert "alpha_echo" in tools and "beta_echo" not in tools
                with pytest.raises(ToolError):
                    await mcp.call_tool("beta_echo", {"text": "hi"})
                assert (await mcp.call_tool("alpha_echo", {"text": "hi"})).structured_content
    finally:
        await stopped(instance, secret, task)


async def test_first_user_not_named(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(launcher, "_os_account", lambda: "q_secret")
    set_log_queries(True)  # on already when the user is made (Live sets it from the config only after that)
    instance, secret, port, task = await started(tmp_path, log_queries=True)
    await stopped(instance, secret, task)
    assert "created the first user" in caplog.text
    assert "q_secret" not in caplog.text


async def test_token_not_logged(tmp_path, monkeypatch, caplog, capfd):
    """Neither our loggers nor the libraries' (fastmcp logs to stderr itself), nor the call log, hold the token."""
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(launcher, "_os_account", lambda: "me")
    instance, secret, port, task = await started(tmp_path, log_queries=True)  # the call log names the token
    try:
        async with httpx2.AsyncClient(base_url=f"http://127.0.0.1:{port}") as web:
            token, _ = await _new_token(web, port, secret)
            async with Client(f"http://127.0.0.1:{port}/mcp", auth=token) as mcp:
                assert (await mcp.call_tool("alpha_echo", {"text": "hi"})).structured_content
    finally:
        await stopped(instance, secret, task)
    calls = instance.data_dir / "logs" / "calls.jsonl"
    assert calls.exists() and '"t"' in calls.read_text()  # the call is logged by the token's name
    assert caplog.records and not [r for r in caplog.records if token in r.getMessage()]
    out, err = capfd.readouterr()
    assert "thalamus: http://127.0.0.1" in out and token not in out + err
    for path in (instance.data_dir / "logs").iterdir():
        assert token not in path.read_text(errors="replace"), path
