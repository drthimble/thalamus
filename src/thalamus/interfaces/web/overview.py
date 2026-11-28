"""The page "Overview" (GET /overview), the start page: Thalamus at a glance, as Spine's overview is Spine's (plan 21).
Tiles: the sources by state and the last switch, the problems of the last 24 hours, the calls today and yesterday
(read as the page Log reads them, log.read_logs and log.tiles) and who is set up (users, groups, tokens); above them
the live state's warnings. The page only reads."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from thalamus.app.instance import LOG_NAME
from thalamus.core.source import source_status
from thalamus.core.stand import rights_warnings
from thalamus.core.userdb import UserDb
from thalamus.interfaces.web.log import read_logs, tiles
from thalamus.interfaces.web.render import render
from thalamus.interfaces.web.state import web_state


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
    state = web_state(request)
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
        warnings=[*stand.warnings, *rights_warnings(live.access, stand.info)],  # as on /sources
        calls_unreadable=logs.calls_unreadable,
        app_unreadable=logs.app_unreadable,
    )


routes = [Route("/overview", page)]
