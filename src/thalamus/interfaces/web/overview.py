"""The page "Overview" (GET /overview), the start page: Thalamus at a glance, as Spine's overview is Spine's (plan 21).
Tiles: the sources by state and the last switch, the problems of the last 24 hours, the calls today and yesterday
(read as the page Log reads them, log.read_logs and log.tiles) and who is set up (users, groups, tokens); above them
the live state's warnings. The card Server: where the app listens and who reaches it, "restart needed" as on Sources,
and whether queries are logged; a client gets its address with its token on Access, so the card only leads there. The
page only reads.

The card "Companion apps", only while the config includes a spine.toml (as the sidebar's item "Spine"): its row loads
on its own (GET /overview/companions, htmx), so the page never waits for `spine-app --url`. The row says whether Spine
is installed, running (with "Open ↗", GET /spine), not running (with "Start"), starting (it loads itself again every
second) or did not start (why, and "Start" again). "Start" (POST /overview/spine/start) runs spine.start in a daemon
thread, one at a time; there is no "Stop": Spine is the base (plan 21).
A second row, Colliculus', is the module companion's."""

from __future__ import annotations

import asyncio
import logging
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from thalamus.app.names import LOG_NAME
from thalamus.core.config import ServerConfig
from thalamus.core.live import rights_warnings
from thalamus.core.privacy import exc_info
from thalamus.core.source import source_status
from thalamus.core.userdb import UserDb
from thalamus.interfaces.web import spine
from thalamus.interfaces.web.log import read_logs, tiles
from thalamus.interfaces.web.render import render
from thalamus.interfaces.web.sources_render import needs_restart
from thalamus.interfaces.web.state import AppState, app_state

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Server:
    """The card Server: `listen` where the app listens (host:port), `everywhere` whether clients on other computers
    reach it (it listens on every address), `restart` whether the file's [server] host or port takes effect only at
    the next start, `queries` whether [server] log_queries is on."""

    listen: str
    everywhere: bool
    restart: bool
    queries: bool


def server_card(state: AppState, server: ServerConfig) -> Server:
    """The card Server of the app on `state` with the file's `server`."""
    return Server(
        listen=f"{state.address}:{state.port}",
        everywhere=state.address != "127.0.0.1",  # as tokens.py for the snippets
        restart=needs_restart(state, server),
        queries=server.log_queries,
    )


@dataclass(frozen=True)
class Access:
    """Who is set up: the users, groups and tokens of the instance's database."""

    users: int
    groups: int
    tokens: int


def access(db: UserDb) -> Access:
    """The counts of the tile Access; reads the database (the route calls it in a thread)."""
    return Access(users=len(db.users()), groups=len(db.groups()), tokens=len(db.tokens()))


async def page(request: Request) -> Response:
    state = app_state(request)
    live = state.live
    stand = live.current  # one state for the whole page
    now = datetime.now().astimezone()
    logs = await asyncio.to_thread(
        read_logs, state.call_log, state.instance.logs_dir / LOG_NAME, now, stand.config.server.log_queries
    )
    statuses = await asyncio.gather(*(source_status(source) for source in stand.sources.values()))
    return render(
        request,
        "overview.html",
        nav="overview",
        day=now.date(),
        tiles=tiles(statuses, live.switched_at, logs),
        access=await asyncio.to_thread(access, state.db),
        server=server_card(state, stand.config.server),
        running={"host": state.address, "port": state.port},  # the title of "restart needed"
        companions=spine.spine_config(stand.config) is not None,
        warnings=[*stand.warnings, *rights_warnings(live.access, stand.info)],  # as on /sources
        calls_unreadable=logs.calls_unreadable,
        app_unreadable=logs.app_unreadable,
    )


def _spine_config(request: Request):
    """The included spine.toml of the live config; 404 without one (no card)."""
    config = spine.spine_config(app_state(request).live.current.config)
    if config is None:
        raise HTTPException(404)
    return config


async def companions(request: Request) -> Response:
    """The card's row of Spine (_companions.html), in one of its states (`row`): not_installed, starting, running,
    failed (`reason`: what the last start wrote, "" for nothing) or not_running."""
    config = _spine_config(request)
    task = app_state(request).spine_start
    exe = spine.find_spine_app()
    reason = None
    if exe is None:
        row = "not_installed"
    elif task is not None and not task.done():
        row = "starting"
    elif await asyncio.to_thread(spine.running_url, exe, config) is not None:  # off the loop that serves /mcp
        row = "running"
    elif task is not None and not task.cancelled() and task.result() is not None:
        row, reason = "failed", task.result()
    else:
        row = "not_running"
    return render(request, "_companions.html", row=row, reason=reason)


async def start_spine(request: Request) -> Response:
    """"Start": spine.start in a thread unless a start runs already (a double click, a second tab), then back to the
    overview, whose row says "starting" until it has ended. Without spine-app nothing starts; the row says why."""
    config = _spine_config(request)
    state = app_state(request)
    exe = spine.find_spine_app()
    if exe is not None and (state.spine_start is None or state.spine_start.done()):
        loop = asyncio.get_running_loop()
        state.spine_start = loop.create_future()
        log_path = state.instance.logs_dir / spine.LOG_NAME
        args = (loop, state.spine_start, exe, config, log_path)
        threading.Thread(target=_run_start, args=args, name="spine-start", daemon=True).start()
    return RedirectResponse("/overview", status_code=303)


def _run_start(loop: asyncio.AbstractEventLoop, done: asyncio.Future, exe: Path, config: Path, log_path: Path) -> None:
    """spine.start in a daemon thread of its own, as Spine starts Thalamus: quitting Thalamus never waits for it (the
    loop's default executor would be joined at its end, longer than Thalamus' own quit command waits). Its result goes
    to `done` on the loop; a start that raises is logged and its result says what it raised. A loop that has closed
    meanwhile (Thalamus quit) gets nothing."""
    try:
        result = spine.start(exe, config, log_path)
    except Exception as exc:
        log.error("cannot start Spine: %s", type(exc).__name__, exc_info=exc_info(exc))
        result = f"{type(exc).__name__}: {exc}"
    try:
        loop.call_soon_threadsafe(_settle, done, result)
    except RuntimeError:  # the loop has closed
        pass


def _settle(done: asyncio.Future, result: str | None) -> None:
    if not done.done():
        done.set_result(result)


routes = [
    Route("/overview", page),
    Route("/overview/companions", companions),
    Route("/overview/spine/start", start_spine, methods=["POST"]),
]
