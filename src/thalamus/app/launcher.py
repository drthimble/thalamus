"""The start of the app (`thalamus app`): it opens the instance, hands over to an app of the same instance that already
runs (or waits for its turn while another start of the instance comes up or goes down), or takes the instance's lock,
binds the port of `[server] port` on 127.0.0.1 (or on every address with `[server] host = "0.0.0.0"`, see APP_HOSTS)
and serves the pages and FastMCP's /mcp there with uvicorn, opening the browser on the start URL; the app runs until
its page "Quit" or `thalamus app --quit` (which asks it over HTTP, as the page does) quits it, or until Ctrl-C or
SIGTERM.

Unlike Spine there is no choice of port: the clients know it, so a taken port is a start error (bind_port). uvicorn,
the web layer and the MCP server are imported within run_app: --quit, --url and handing over need none of them."""
# Counterpart: Spine's spine_app/launcher.py.
# The same pattern, adapted to each side: a change to what both share goes to both.

from __future__ import annotations

import asyncio
import errno
import getpass
import hmac
import http.client
import json
import logging
import os
import secrets
import signal
import socket
import sys
import threading
import time
import webbrowser
from collections.abc import Callable, Mapping
from http.cookies import CookieError, SimpleCookie
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.parse import quote

from thalamus.app.instance import (
    LOG_NAME,
    Instance,
    InstanceError,
    InstanceLock,
    health_proof,
    load_or_create_secret,
    locate_instance,
    open_instance,
    read_secret,
    try_lock,
)
from thalamus.core.config import ConfigError, load_config
from thalamus.core.config_edit import add_include
from thalamus.core.registry import SourceBuilder

HOST = "127.0.0.1"  # where the app is asked (health, quit, its URL) and where its pages answer
# `[server] host` values the app may listen on: loopback only, or every address, so that clients on other computers
# and in containers reach /mcp. The pages answer only this computer, under 127.0.0.1 or localhost, either way (WebGuard
# checks it). A single other address is refused: the launcher, Spine and the pages need 127.0.0.1.
APP_HOSTS = {"127.0.0.1": "127.0.0.1", "localhost": "127.0.0.1", "0.0.0.0": "0.0.0.0"}
LOG_MAX_BYTES = 1_000_000
LOG_BACKUPS = 3
START_TIMEOUT = 20.0  # seconds a start waits for another start of the instance to settle
# Seconds --quit waits for the app to stop: it releases its lock once the server has stopped and Live has closed the
# sources, each within its own time limit.
QUIT_TIMEOUT = 15.0
GRACEFUL_SHUTDOWN = 2.0  # seconds uvicorn waits for open connections (an MCP stream) at the end, as FastMCP's run

log = logging.getLogger(__name__)


class PortTaken(OSError):
    """The port of `[server] port` accepts connections or cannot be bound: another program has it."""


class StartError(Exception):
    """The server stopped before it served (its lifespan failed); the log says why."""


def main(
    config: str | None, include: str | None, *, browser: bool = True, quit: bool = False, url: bool = False
) -> int:
    """thalamus app [--config PATH] [--include PATH] [--no-browser | --quit | --url]. Exit code 0 once the app has
    quit, after handing over to a running one, after --quit or once --url has printed the start URL; 1 only for --url
    when no app of the instance runs; 2 when the instance cannot be opened, the own file is in error (`config error:
    …`), the port is taken, another start holds the lock and does not answer within START_TIMEOUT, or --quit does not
    see the app end within QUIT_TIMEOUT. --quit and --url create nothing, not even the instance folder.

    The lock is held from before the secret is created (on the first start; later ones read it) and the port is bound
    until the server has stopped and the sources are closed: two starts at once make one server and one secret, the
    other hands over to it. --include enters its path into the own file before that (add_include), so a running app
    picks it up as well."""
    if quit:
        return _quit(config)
    if url:
        return _url(config)
    try:
        instance = open_instance(config)
        handler = configure_logging(instance)
    except (InstanceError, OSError) as exc:
        return _fail(f"thalamus app: {exc}")
    try:
        return _start(instance, include, browser=browser)
    finally:
        logging.getLogger().removeHandler(handler)
        handler.close()


def _start(instance: Instance, include: str | None, *, browser: bool) -> int:
    if include is not None:
        try:
            if add_include(instance.config_path, Path(include)):
                log.info("added %s to include of %s", Path(include).expanduser().resolve(), instance.config_path)
        except ConfigError as exc:
            return _fail(f"config error: {exc}", logged=True)
        except OSError as exc:
            return _fail(f"thalamus app: cannot write {instance.config_path}: {exc}", logged=True)

    timeout = START_TIMEOUT  # read now, so that a test can lower it
    try:
        lock, running, secret = wait_for_turn(instance, timeout=timeout)
    except (InstanceError, OSError) as exc:  # a broken secret, an app.lock that cannot be opened
        return _fail(f"thalamus app: {exc}", logged=True)
    if running is not None:
        if browser:
            webbrowser.open(start_url(running, secret))
        print(f"thalamus is already running: http://{HOST}:{running}")
        return 0
    if lock is None:
        return _fail(
            f"thalamus app: another start of this instance holds {instance.app_lock} and does not answer within "
            f"{timeout:g} s",
            logged=True,
        )
    with lock:
        try:
            secret = load_or_create_secret(instance)
        except (InstanceError, OSError) as exc:
            return _fail(f"thalamus app: {exc}", logged=True)
        return _serve_locked(instance, secret, browser=browser)


def _serve_locked(instance: Instance, secret: str, *, browser: bool) -> int:
    """Serve the app of `instance` while this start holds its lock (main says the exit codes)."""
    try:
        server_config = load_config(instance.config_path, clients=False).server
    except ConfigError as exc:
        return _fail(f"config error: {exc}", logged=True)
    port = server_config.port
    host = APP_HOSTS.get(server_config.host)
    if host is None:
        return _fail(
            f"config error: [server] host = {server_config.host!r} in {instance.config_path}: the app listens on "
            '"127.0.0.1" (this computer only) or "0.0.0.0" (/mcp also from other computers and containers)',
            logged=True,
        )
    try:
        sock = bind_port(port, host)
    except PortTaken as exc:
        return _fail(f"thalamus app: {exc}; change [server] port in {instance.config_path}", logged=True)
    except OSError as exc:
        return _fail(f"thalamus app: cannot serve on {host}:{port}: {exc}", logged=True)
    # uvicorn re-raises SIGTERM after its graceful shutdown; as KeyboardInterrupt it unwinds through run_app, so the
    # sources are closed and app.json removed (as cmd_serve). Signal handlers can only be set in the main thread; an
    # ignored SIGTERM stays ignored.
    remap = threading.current_thread() is threading.main_thread()
    remap = remap and signal.getsignal(signal.SIGTERM) is not signal.SIG_IGN
    previous = signal.signal(signal.SIGTERM, signal.default_int_handler) if remap else None
    try:
        with sock:
            asyncio.run(run_app(instance, secret=secret, sock=sock, browser=browser))
    except KeyboardInterrupt:
        pass
    except ConfigError as exc:
        return _fail(f"config error: {exc}", logged=True)
    except OSError as exc:  # app.json or the call log: name the file
        if exc.filename is not None:
            return _fail(f"thalamus app: {exc.filename}: {exc.strerror or exc}", logged=True)
        return _fail(f"thalamus app: cannot serve on {host}:{port}: {exc}", logged=True)
    except StartError as exc:
        return _fail(f"thalamus app: cannot serve on {host}:{port}: {exc}", logged=True)
    finally:
        if remap:
            signal.signal(signal.SIGTERM, signal.SIG_DFL if previous is None else previous)
    log.info("stopped")
    return 0


def _fail(line: str, *, logged: bool = False) -> int:
    """Exit code 2 with `line` on stderr and, `logged` (once configure_logging has run), in the log as well (no secret
    in it)."""
    print(line, file=sys.stderr)
    if logged:
        log.error("%s", line.removeprefix("thalamus app: "))
    return 2


def _quit(config: str | None) -> int:
    """thalamus app --quit: stop the app of the instance of `config` (stop_running), creating nothing."""
    timeout = QUIT_TIMEOUT  # read now, so that a test can lower it
    try:
        instance = locate_instance(config)
        outcome = "not running"
        secret = read_secret(instance) if _may_run(instance) else None
        if secret is not None:
            outcome = stop_running(instance, secret, timeout=timeout)
    except (InstanceError, OSError) as exc:
        return _fail(f"thalamus app: {exc}")
    if outcome == "timeout":
        return _fail(f"thalamus app: the app of {instance.home} did not stop within {timeout:g} s")
    print("thalamus stopped" if outcome == "stopped" else "thalamus is not running")
    return 0


def _url(config: str | None) -> int:
    """thalamus app --url: print the start URL of the running app of the instance of `config` (it carries the key:
    the Spine card opens it in a tab), creating nothing; exit code 1 when none runs."""
    try:
        instance = locate_instance(config)
        secret = read_secret(instance) if _may_run(instance) else None
        port = find_running(instance, secret) if secret is not None else None
    except (InstanceError, OSError) as exc:
        return _fail(f"thalamus app: {exc}")
    if port is None:
        print("thalamus is not running", file=sys.stderr)
        return 1
    print(start_url(port, secret))
    return 0


def _may_run(instance: Instance) -> bool:
    """Whether an app of `instance` may run: a running app has created both its app.lock and its secret. Without
    either none runs, and try_lock would create the lock (read_secret, which --quit and --url use, creates nothing)."""
    return instance.app_lock.exists() and instance.secret_path.exists()


def wait_for_turn(
    instance: Instance, *, timeout: float = START_TIMEOUT, interval: float = 0.2
) -> tuple[InstanceLock | None, int | None, str | None]:
    """Wait until this start may run the app of `instance`, for up to `timeout` seconds. Each round reads the secret
    (read_secret) and, when there is one, asks find_running, then tries try_lock, then sleeps `interval`: (None, port,
    secret) once an app of the instance answers on port, (lock, None, secret or None) once the lock is this start's
    (the holder creates a missing secret: load_or_create_secret), (None, None, …) when neither happened in time.
    Without a secret no app runs yet: the start that holds the lock has not made it. The order covers both ways
    another start ends its turn: it comes up (it answers) or goes down (it releases the lock). A secret file
    read_secret refuses is an InstanceError, an app.lock that cannot be opened an OSError (try_lock)."""
    deadline = time.monotonic() + timeout
    while True:
        secret = read_secret(instance)
        port = find_running(instance, secret) if secret is not None else None
        if port is not None:
            return None, port, secret
        lock = try_lock(instance)
        if lock is not None:
            return lock, None, secret
        if time.monotonic() >= deadline:
            return None, None, secret
        time.sleep(interval)


def stop_running(instance: Instance, secret: str, *, timeout: float = QUIT_TIMEOUT, interval: float = 0.2) -> str:
    """Stop the app of `instance` and wait until it has stopped, for up to `timeout` seconds: "not running" when the
    instance's lock is free (no app of the instance runs, also one that ended meanwhile), "stopped" once the app has
    released it after it was asked to quit, "timeout" when neither happened in time. Each round tries the lock first;
    while it is held, once find_running proves that the app holds `secret` on the port of app.json, the app there is
    asked to quit (_request_quit), once; then it sleeps `interval`. Without that proof nothing is sent: an app.json
    may be left behind by a crash and name a port where another program listens by now, and a start that holds the
    lock but does not answer yet is waited for. An app.lock that does not exist is "not running" (it is not
    created); one that cannot be opened is an OSError."""
    if not instance.app_lock.exists():
        return "not running"
    deadline = time.monotonic() + timeout
    asked = False
    while True:
        lock = try_lock(instance)
        if lock is not None:
            lock.release()
            return "stopped" if asked else "not running"
        if not asked:
            port = find_running(instance, secret)
            if port is not None:
                _request_quit(port, secret)
                asked = True
        if time.monotonic() >= deadline:
            return "timeout"
        time.sleep(interval)


def _request_quit(port: int, secret: str, *, timeout: float = 5.0) -> None:
    """Ask the app on 127.0.0.1:`port` to quit as its page does: GET /start with the secret as key answers 303 with
    the cookie of this start of the app (the redirect is not followed), then POST /quit with that cookie, from the
    app's own origin. `timeout` holds per connect and read. A request that fails (the app may have ended meanwhile)
    is no error: the caller's rounds of try_lock decide. Neither the secret nor the cookie is logged."""
    conn = http.client.HTTPConnection(HOST, port, timeout=timeout)  # no proxy, unlike urllib
    try:
        conn.request("GET", f"/start?key={quote(secret, safe='')}")
        response = conn.getresponse()
        response.read()
        jar = SimpleCookie()
        for header in response.msg.get_all("Set-Cookie") or []:
            jar.load(header)
        if not jar:
            return
        cookie = "; ".join(f"{morsel.key}={morsel.coded_value}" for morsel in jar.values())
        conn.request(
            "POST",
            "/quit",
            body="",
            headers={
                "Cookie": cookie,
                "Origin": f"http://{HOST}:{port}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        conn.getresponse().read()
    except (OSError, CookieError, http.client.HTTPException):
        pass
    finally:
        conn.close()


def bind_port(port: int, host: str = HOST) -> socket.socket:
    """A socket listening on `host`:`port` (127.0.0.1, or 0.0.0.0 for every address; see
    APP_HOSTS). The connect probe comes first: on macOS a bind with SO_REUSEADDR on 127.0.0.1 succeeds beside a program
    listening on all addresses on the same port. The bind uses SO_REUSEADDR on
    POSIX only (on Windows it would bind over a listening port): a port that only holds closed connections of an app
    that just quit (TIME_WAIT) counts as free, so a quick restart keeps its port. A port that accepts connections or
    is in use is PortTaken; there is no other port to fall back on, the clients know this one."""
    if port and _accepts_connections(port):
        raise PortTaken(f"port {port} is taken")
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if os.name == "posix":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
        sock.listen()
    except OSError as exc:
        sock.close()
        if exc.errno == errno.EADDRINUSE:
            raise PortTaken(f"port {port} is taken") from None
        raise
    return sock


def _accepts_connections(port: int, timeout: float = 1.0) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        return sock.connect_ex((HOST, port)) == 0


def find_running(instance: Instance, secret: str, *, timeout: float = 1.0) -> int | None:
    """The port in the app.json of `instance` when GET /health there answers within `timeout` (per connect and read)
    as the app of this instance (`app` "thalamus", its instance id) and proves that it holds `secret`: the request
    carries a fresh random nonce, and the answer must hold health_proof(secret, nonce). None otherwise, also for a
    missing or broken app.json (one left behind by a crash, or pointing at another program, which may even answer
    with the instance id: that is no secret). Only then may the caller open the start URL there, which carries the
    secret."""
    port = _read_app_json(instance).get("port")
    if not isinstance(port, int):  # a port out of range fails below as an OSError
        return None
    nonce = secrets.token_hex(16)
    conn = http.client.HTTPConnection(HOST, port, timeout=timeout)  # no proxy, unlike urllib
    try:
        conn.request("GET", f"/health?nonce={nonce}")
        response = conn.getresponse()
        answer = json.loads(response.read()) if response.status == 200 else None
    except (OSError, ValueError, OverflowError, http.client.HTTPException):
        return None
    finally:
        conn.close()
    if not (
        isinstance(answer, dict) and answer.get("app") == "thalamus" and answer.get("instance") == instance.instance_id
    ):
        return None
    proof = answer.get("proof")
    # Compared as bytes: hmac.compare_digest refuses a str that is not ASCII.
    if isinstance(proof, str) and hmac.compare_digest(
        proof.encode("utf-8", "replace"), health_proof(secret, nonce).encode("ascii")
    ):
        return port
    return None


def start_url(port: int, secret: str) -> str:
    """The URL that sets the instance's cookie: the browser opens it, nothing logs it."""
    return f"http://{HOST}:{port}/start?key={quote(secret, safe='')}"


def _os_account() -> str:
    """The name of the OS account, for the first user; "me" when there is none."""
    try:
        return getpass.getuser()
    except OSError:
        return "me"


async def run_app(
    instance: Instance,
    *,
    secret: str,
    sock: socket.socket,
    browser: bool,
    builders: Mapping[str, SourceBuilder] | None = None,
    interval: float = 2.0,
    account: str | None = None,
) -> None:
    """Serve the pages and /mcp of `instance` on the listening `sock` in this event loop until POST /quit (the page's
    "Quit", --quit), Ctrl-C or SIGTERM (uvicorn's handlers, in the main thread), or until cancelled. The users come
    from the instance's database (a first user named after `account`, by default the OS account, while it has
    none); `[clients]` of the config file is passed over unread. Once it serves, it writes app.json ({"port", "pid",
    "instance"}), prints the URL without the key and, `browser`, opens the start URL. At the end the server has
    closed its jobs (its lifespan); then the watch of the config ends, the sources are closed, the database too, and
    app.json is removed if it still holds this process's pid. ConfigError: the own file is in error. StartError: the
    server stopped before it served. OSError: the call log has no place or app.json cannot be written."""
    import uvicorn

    from thalamus.core.live import Live
    from thalamus.core.observability import CallLog
    from thalamus.core.userdb import DbAccess, UserDb
    from thalamus.interfaces.mcp.server import build_server
    from thalamus.interfaces.web import create_app
    from thalamus.interfaces.web.state import AppState

    address, port = sock.getsockname()[:2]
    db = UserDb(instance.db_path)
    try:
        first = db.ensure_first_user(account or _os_account())
        if first is not None:
            log.info("created the first user")
        store = DbAccess(db)
        env = {**os.environ, "THALAMUS_DATA_DIR": str(instance.data_dir)}
        live = await Live.start(
            instance.config_path, access=lambda _: store, env=env, builders=builders, interval=interval, clients=False
        )
        watch = asyncio.create_task(live.watch())
        try:
            call_log_path = instance.data_dir / "logs" / "calls.jsonl"
            call_log = CallLog(call_log_path)
            mcp_app = build_server(live, lambda: store, call_log, server=live.current.config.server).http_app(
                path="/mcp"
            )
            server: uvicorn.Server | None = None

            def shutdown() -> None:  # POST /quit, once its page has gone out
                server.should_exit = True

            state = AppState(
                instance=instance,
                secret=secret,
                token=secrets.token_urlsafe(32),
                port=port,
                live=live,
                db=db,
                call_log=call_log_path,
                shutdown=shutdown,
                address=address,
            )
            # No access log: the start URL carries the secret. No websockets: the app has no route for them.
            # No proxy headers: WebGuard needs the connection's own address, not one a header claims.
            config = uvicorn.Config(
                create_app(state, mcp_app),
                log_config=None,
                lifespan="on",
                access_log=False,
                ws="none",
                proxy_headers=False,
                timeout_graceful_shutdown=GRACEFUL_SHUTDOWN,
            )
            server = uvicorn.Server(config)
            hangup = _stop_on_hangup(shutdown)
            serving = asyncio.create_task(server.serve(sockets=[sock]))
            try:
                await _serve(
                    instance, server, serving, port=port, secret=secret, browser=browser, address=address
                )
            finally:
                # Cancelled (Ctrl-C through asyncio.run, a test): let uvicorn shut down as after a quit, its lifespan
                # included, instead of cancelling it midway.
                server.should_exit = True
                await asyncio.wait({serving})
                hangup()
                _remove_own_app_json(instance)
        finally:  # the server has closed its jobs in its lifespan; now the sources
            watch.cancel()
            try:
                await asyncio.wait({watch})  # never raises the watch's own CancelledError
            finally:
                await live.close()
    finally:
        db.close()


async def _serve(
    instance: Instance, server, serving: asyncio.Task, *, port: int, secret: str, browser: bool, address: str = HOST
) -> None:
    """Wait until `server` serves, announce it (app.json, the URL, the browser), then until it has stopped."""
    while not server.started:
        if serving.done():
            serving.result()  # an error of uvicorn rises here
            raise StartError("the server stopped before it served; see the log")
        await asyncio.sleep(0.02)
    instance.app_json.write_text(
        json.dumps({"port": port, "pid": os.getpid(), "instance": instance.instance_id}), encoding="utf-8"
    )
    url = f"http://{HOST}:{port}"
    print(f"thalamus: {url}", flush=True)  # without the key: the start URL holds it
    log.info("serving on %s", url)
    if address != HOST:
        print(f"thalamus: /mcp on {address}:{port} as well (the pages only on {HOST})", flush=True)
        log.info("/mcp listens on %s:%d as well; the pages answer only on %s", address, port, HOST)
    if browser:
        await asyncio.to_thread(webbrowser.open, start_url(port, secret))
    await asyncio.wait({serving})
    serving.result()


def _stop_on_hangup(stop: Callable[[], None]) -> Callable[[], None]:
    """Have SIGHUP (POSIX) call `stop`, as Spine does: a closed terminal or a logout stops the app as a quit does,
    with its cleanup, instead of ending the process (uvicorn handles SIGINT and SIGTERM only). Only in the main thread
    (only there can Python set handlers), and a SIGHUP that is ignored stays ignored: under `nohup thalamus app &`
    closing the terminal must not stop the app. Returns the function that puts the previous handler back. `stop` only
    sets a flag uvicorn polls, so it may run in the handler."""
    signum = getattr(signal, "SIGHUP", None)
    if (
        signum is None
        or threading.current_thread() is not threading.main_thread()
        or signal.getsignal(signum) is signal.SIG_IGN
    ):
        return lambda: None
    previous = signal.signal(signum, lambda *_: stop())
    return lambda: signal.signal(signum, signal.SIG_DFL if previous is None else previous)


def _remove_own_app_json(instance: Instance) -> None:
    if _read_app_json(instance).get("pid") == os.getpid():
        instance.app_json.unlink(missing_ok=True)


def _read_app_json(instance: Instance) -> dict:
    """The app.json of `instance` as written ({"port", "pid", "instance"}); {} when it is missing, cannot be read, or
    holds no JSON object (a crash may leave a broken one behind)."""
    try:
        data = json.loads(instance.app_json.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def configure_logging(instance: Instance) -> logging.Handler:
    """Log into logs/thalamus.log of `instance` as well, rotated at LOG_MAX_BYTES with LOG_BACKUPS old files: a
    handler on the root logger beside the CLI's own on stderr (its level, INFO, holds for both), which the caller
    removes again. The file is opened here, so a log that cannot be written is an OSError of this call. No record
    holds a secret: only the root URL http://127.0.0.1:<port> is logged, never the start URL with its key, and
    requests are not logged (run_app turns uvicorn's access log off)."""
    handler = RotatingFileHandler(
        instance.logs_dir / LOG_NAME, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.getLogger().addHandler(handler)
    return handler
