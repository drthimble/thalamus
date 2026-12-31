"""The start of the app (`thal app`): it opens the instance, hands over to an app of the same instance that already
runs (or waits for its turn while another start of the instance comes up or goes down), or takes the instance's lock,
binds the port of `[server] port` on 127.0.0.1 (or on every address with `[server] host = "0.0.0.0"`, see APP_HOSTS)
and serves the pages and FastMCP's /mcp there with uvicorn, opening the browser on the start URL; the app runs until
its page "Quit" or `thal app --quit` (which asks it over HTTP, as the page does) quits it, or until Ctrl-C or
SIGTERM.

Unlike Spine there is no choice of port: the clients know it, so a taken port is a start error (bind_port). uvicorn,
the web layer and the MCP server are imported within run_app: --quit, --url, --backup-list and handing over need none
of them."""
# Counterparts: Colliculus' colliculus_app/launcher.py, close to this one, and Spine's spine_app/launcher.py. Finding,
# waiting for and quitting a running app is the same file in all three (running.py).

from __future__ import annotations

import asyncio
import errno
import getpass
import json
import logging
import os
import secrets
import signal
import socket
import sqlite3
import threading
import webbrowser
from collections.abc import Callable, Mapping
from logging.handlers import RotatingFileHandler
from pathlib import Path

from thalamus.app.backup_list import print_backup_list
from thalamus.app.instance import Instance, InstanceError, load_or_create_secret, open_instance
from thalamus.app.names import LOG_NAME
from thalamus.app.running import (
    HOST,
    START_TIMEOUT,
    accepts_connections,
    fail,
    print_url,
    quit_running,
    remove_own_app_json,
    start_url,
    wait_for_turn,
)
from thalamus.core.config import ConfigError, load_config
from thalamus.core.config_edit import add_include
from thalamus.core.registry import SourceBuilder

# `[server] host` values the app may listen on: loopback only, or every address, so that clients on other computers
# and in containers reach /mcp. The pages answer only this computer, under 127.0.0.1 or localhost, either way (WebGuard
# checks it). A single other address is refused: the launcher, Spine and the pages need 127.0.0.1.
APP_HOSTS = {"127.0.0.1": "127.0.0.1", "localhost": "127.0.0.1", "0.0.0.0": "0.0.0.0"}
LOG_MAX_BYTES = 1_000_000
LOG_BACKUPS = 3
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
    config: str | None,
    include: str | None,
    *,
    browser: bool = True,
    quit: bool = False,
    url: bool = False,
    backup_list: bool = False,
) -> int:
    """thal app [--config PATH] [--include PATH] [--no-browser | --quit | --url | --backup-list]. Exit code 0 once the
    app has quit, after handing over to a running one, after --quit, once --url has printed the start URL or
    --backup-list its list; 1 only for --url when no app of the instance runs; 2 when the instance cannot be opened,
    the own file is in error (`config error: …`), the port is taken, another start holds the lock and does not answer
    within START_TIMEOUT, or --quit does not see the app end within QUIT_TIMEOUT. --quit, --url and --backup-list
    (print_backup_list) create nothing, not even the instance folder.

    The lock is held from before the secret is created (on the first start; later ones read it) and the port is bound
    until the server has stopped and the sources are closed: two starts at once make one server and one secret, the
    other hands over to it. --include enters its path into the own file before that (add_include), so a running app
    picks it up as well."""
    if quit:
        return quit_running(config, timeout=QUIT_TIMEOUT)
    if url:
        return print_url(config)
    if backup_list:
        return print_backup_list(config)
    try:
        instance = open_instance(config)
        handler = configure_logging(instance)
    except (InstanceError, OSError) as exc:
        return fail(f"thal app: {exc}")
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
            return fail(f"config error: {exc}", logged=True)
        except OSError as exc:
            return fail(f"thal app: cannot write {instance.config_path}: {exc}", logged=True)

    timeout = START_TIMEOUT  # read now, so that a test can lower it
    try:
        lock, running, secret = wait_for_turn(instance, timeout=timeout)
    except (InstanceError, OSError) as exc:  # a broken secret, an app.lock that cannot be opened
        return fail(f"thal app: {exc}", logged=True)
    if running is not None:
        if browser:
            webbrowser.open(start_url(running, secret))
        print(f"thalamus is already running: http://{HOST}:{running}")
        return 0
    if lock is None:
        return fail(
            f"thal app: another start of this instance holds {instance.app_lock} and does not answer within "
            f"{timeout:g} s",
            logged=True,
        )
    with lock:
        try:
            secret = load_or_create_secret(instance)
        except (InstanceError, OSError) as exc:
            return fail(f"thal app: {exc}", logged=True)
        return _serve_locked(instance, secret, browser=browser)


def _serve_locked(instance: Instance, secret: str, *, browser: bool) -> int:
    """Serve the app of `instance` while this start holds its lock (main says the exit codes)."""
    try:
        server_config = load_config(instance.config_path, clients=False).server
    except ConfigError as exc:
        return fail(f"config error: {exc}", logged=True)
    port = server_config.port
    host = APP_HOSTS.get(server_config.host)
    if host is None:
        return fail(
            f"config error: [server] host = {server_config.host!r} in {instance.config_path}: the app listens on "
            '"127.0.0.1" (this computer only) or "0.0.0.0" (/mcp also from other computers and containers)',
            logged=True,
        )
    try:
        sock = bind_port(port, host)
    except PortTaken as exc:
        return fail(f"thal app: {exc}; change [server] port in {instance.config_path}", logged=True)
    except OSError as exc:
        return fail(f"thal app: cannot serve on {host}:{port}: {exc}", logged=True)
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
        return fail(f"config error: {exc}", logged=True)
    except OSError as exc:  # app.json or the call log: name the file
        if exc.filename is not None:
            return fail(f"thal app: {exc.filename}: {exc.strerror or exc}", logged=True)
        return fail(f"thal app: cannot serve on {host}:{port}: {exc}", logged=True)
    except sqlite3.Error as exc:  # its text names no file; such as a folder without write permission
        return fail(f"thal app: {instance.db_path}: {exc}", logged=True)
    except StartError as exc:
        return fail(f"thal app: cannot serve on {host}:{port}: {exc}", logged=True)
    finally:
        if remap:
            signal.signal(signal.SIGTERM, signal.SIG_DFL if previous is None else previous)
    log.info("stopped")
    return 0


def bind_port(port: int, host: str = HOST) -> socket.socket:
    """A socket listening on `host`:`port` (127.0.0.1, or 0.0.0.0 for every address; see
    APP_HOSTS). The connect probe comes first: on macOS a bind with SO_REUSEADDR on 127.0.0.1 succeeds beside a program
    listening on all addresses on the same port. The bind uses SO_REUSEADDR on
    POSIX only (on Windows it would bind over a listening port): a port that only holds closed connections of an app
    that just quit (TIME_WAIT) counts as free, so a quick restart keeps its port. A port that accepts connections or
    is in use is PortTaken; there is no other port to fall back on, the clients know this one."""
    if port and accepts_connections(port):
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
                remove_own_app_json(instance)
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
    (only there can Python set handlers), and a SIGHUP that is ignored stays ignored: under `nohup thal app &`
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
