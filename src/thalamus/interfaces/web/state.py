"""What the routes of one app share (Spine's AppState): its instance, the secret and the cookie value of this start,
its port, the live state, the user database, the call log, how it quits, the lock of every edit and the last check
(check.py). build_app keeps one WebState in `app.state.web`; a route reads it through web_state(request), so the routes
are plain functions of their modules, not closures of a factory."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from starlette.requests import Request

from thalamus.app.instance import Instance
from thalamus.core.stand import Live
from thalamus.core.userdb import UserDb

if TYPE_CHECKING:
    from thalamus.interfaces.web.check import Check


@dataclass
class WebState:
    instance: Instance
    secret: str  # the app's secret: the start URL's key
    token: str  # the cookie's value for this start of the app (secrets.token_urlsafe(32)), never the secret
    port: int  # the guard's allowed hosts; a server started on port 0 sets it once it knows its port
    live: Live
    db: UserDb
    call_log: Path
    shutdown: Callable[[], None]  # runs once the page of POST /quit has gone out
    address: str = "127.0.0.1"  # where the app listens: 127.0.0.1, or 0.0.0.0 for /mcp from other computers too
    edit_lock: asyncio.Lock = field(default_factory=asyncio.Lock)  # one change of the TOML or the database at a time
    check: Check | None = None  # the running check or the last one; None until the first
    # The overview's start of Spine (spine.start in a daemon thread, overview._run_start): running, or the last one with
    # its result (None: Spine answered; a text: why not); None until the first.
    spine_start: asyncio.Future[str | None] | None = None


def web_state(request: Request) -> WebState:
    """The WebState of the app that handles `request`."""
    return request.app.state.web
