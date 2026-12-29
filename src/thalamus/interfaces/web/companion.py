"""The link to the other companion app of Spine: Colliculus in Thalamus, Thalamus in Colliculus
(names.COMPANION). It shows only while the switch of that app is on in the spine.toml this app
includes (`[app] thalamus`, `[app] colliculus`: Spine starts it with itself), in the sidebar and as
a row of the overview's card "Companion apps". The switch is a read of the file; whether the app
runs is asked only by the row, which loads on its own (GET /overview/<key>), and by a click on the
link (GET /<key>), so no page waits for it. The contract is the call of its CLI, as Spine calls it:
`<command> app --url` prints the start URL of the running app with exit 0. Only Spine starts and
stops it. The start URL carries the app's key: it goes only into the redirect's location, never into
a log or a page.

Also what the link to Spine (spine.py) needs in the same way: finding a program and asking it for
its start URL.

The same file, byte for byte, in Thalamus and Colliculus: a change goes to both (Dr.Thimble's
build_zip.py compares them). What is an app's own stands in names.py beside it."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from .names import COMPANION

URL_TIMEOUT = 3.0  # seconds a program may take to print its start URL


def switched_on(spine_toml: Path | None) -> bool:
    """Whether Spine starts the companion with itself, by `[app] <key>` of its spine.toml. False
    without a file, or while it cannot be read: then there is no link."""
    if spine_toml is None:
        return False
    try:
        app = tomllib.loads(spine_toml.read_text(encoding="utf-8")).get("app")
    except (OSError, ValueError):  # ValueError: no UTF-8 or no TOML
        return False
    return isinstance(app, dict) and app.get(COMPANION.key) is True


def find_program(command: str, argv0: str | None = None) -> Path | None:
    """The program `command` (on Windows with .exe): the one in the folder of this app's own program
    `argv0` (default sys.argv[0]), where uv puts all tools, else the one on PATH (the folder is often
    missing from PATH when the app was started from Spine's bundle); None when it is not installed.
    The folder is the one of `argv0` as called, not of the file a link points to: uv's folder holds
    links into the tools' environments."""
    name = f"{command}.exe" if sys.platform == "win32" else command
    own = Path(sys.argv[0] if argv0 is None else argv0).absolute().parent / name
    if own.is_file():
        return own
    found = shutil.which(command)
    return None if found is None else Path(found)


def local_url(text: str) -> bool:
    """Whether `text` is the only kind of start URL taken, so the redirect never goes to whatever
    the program prints: http to 127.0.0.1 with a port, no user or password, no whitespace (urlsplit
    drops a tab or newline silently)."""
    if any(char.isspace() for char in text):
        return False
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:  # a port that is no number or out of range
        return False
    return (
        parts.scheme == "http"
        and parts.hostname == "127.0.0.1"
        and port is not None
        and parts.username is None
        and parts.password is None
    )


def ask_url(argv: list[str]) -> str | None:
    """The start URL the call `argv` prints; None when it fails (no app runs), prints anything but a
    local URL or does not answer within URL_TIMEOUT. Blocks: the pages call it in a thread."""
    # On Windows without a console window.
    quiet = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    try:
        done = subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=URL_TIMEOUT,
            check=False,
            **quiet,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    url = done.stdout.strip()
    return url if done.returncode == 0 and local_url(url) else None


async def _state(request: Request) -> tuple[str, str | None]:
    """How the companion is (not_installed, running or not_running) and, running, its start URL; 404
    while its switch is off."""
    from .spine import included  # not on top: spine takes find_program and ask_url from here

    if not switched_on(included(request)):
        raise HTTPException(404)
    exe = find_program(COMPANION.command)
    if exe is None:
        return "not_installed", None
    url = await asyncio.to_thread(ask_url, [str(exe), "app", "--url"])  # off the loop of /mcp
    return ("not_running", None) if url is None else ("running", url)


async def page(request: Request) -> Response:
    """The sidebar's link: on to the running companion, else a page that says why not."""
    from .render import render  # not on top: render asks switched_on

    state, url = await _state(request)
    if url is None:
        return render(request, "companion.html", state=state)
    return RedirectResponse(url, status_code=303)


async def row(request: Request) -> Response:
    """The companion's row in the overview's card "Companion apps"."""
    from .render import render

    state, _ = await _state(request)
    return render(request, "_companion.html", state=state)


routes = [Route(f"/{COMPANION.key}", page), Route(f"/overview/{COMPANION.key}", row)]
