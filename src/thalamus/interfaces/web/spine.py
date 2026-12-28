"""The sidebar's item "Spine" (GET /spine), the counterpart of Spine's "Thalamus" (spine_app/companions.py and its
route of a companion app in Spine): shown only while the config includes a spine.toml; a click asks the running
Spine app for its start URL and sends the browser there.

The contract is the call of Spine's CLI: `spine-app --url --config <spine.toml>` prints the start URL of the running
app with exit 0, exits 1 without output when none runs, and creates no files. The overview's card "Companion apps"
(overview.py) also starts Spine: `spine-app --config <spine.toml> --no-browser` serves Spine's app and blocks while it
runs; when one runs already, it starts no second one, opens nothing and ends with 0. Thalamus starts it detached (a
session or process group of its own, its output appended to logs/spine.log of Thalamus' instance), so quitting
Thalamus never ends Spine, and never stops it: Spine is the base the wikis and banks come from (plan 21).
Thalamus never reads Spine's secret.
The start URL carries Spine's key: it goes only into the redirect's location, never into a log or a page."""
# Counterparts: Spine's spine_app/companions.py, Colliculus' colliculus_app/web/spine.py.
# The same pattern, adapted to each side: a change to what they share goes to all.

from __future__ import annotations

import asyncio
import logging
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import BinaryIO
from urllib.parse import urlsplit

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from thalamus.core.config import AppConfig
from thalamus.interfaces.web.render import render
from thalamus.interfaces.web.state import app_state

SPINE_TOML = "spine.toml"
URL_TIMEOUT = 3.0  # seconds `spine-app --url` may take
START_TIMEOUT = 20.0  # seconds a start may take until `spine-app --url` answers
POLL = 0.25  # seconds between two `spine-app --url` while starting
TAIL_LINES = 20  # lines of spine.log a failed start shows
LOG_NAME = "spine.log"  # in the logs folder of Thalamus' instance

logger = logging.getLogger(__name__)


def spine_config(config: AppConfig) -> Path | None:
    """The first include named spine.toml: the Spine whose app the item opens; None without one (no item)."""
    return next((path for path in config.include if path.name == SPINE_TOML), None)


def find_spine_app(argv0: str | None = None) -> Path | None:
    """The program `spine-app` (on Windows spine-app.exe): the one in the folder of Thalamus' own program `argv0`
    (default sys.argv[0]), where uv puts both tools, else the one on PATH (the folder is often missing from PATH when
    Thalamus was started from Spine's bundle); None when Spine is not installed. The folder is the one of `argv0` as
    called, not of the file a link points to: uv's folder holds links into the tools' environments."""
    name = "spine-app.exe" if sys.platform == "win32" else "spine-app"
    own = Path(sys.argv[0] if argv0 is None else argv0).absolute().parent / name
    if own.is_file():
        return own
    found = shutil.which("spine-app")
    return None if found is None else Path(found)


def local_url(text: str) -> bool:
    """Whether `text` is the only kind of start URL taken, so the redirect never goes to whatever the program prints:
    http to 127.0.0.1 with a port, no user or password, no whitespace (urlsplit drops a tab or newline silently)."""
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


def running_url(exe: Path, config: Path) -> str | None:
    """The start URL of the Spine app running on `config` (`spine-app --url --config <config>`); None when none runs,
    or when the call fails, prints nothing but a local URL or does not answer within URL_TIMEOUT."""
    try:
        done = subprocess.run(
            [str(exe), "--url", "--config", str(config)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=URL_TIMEOUT,
            check=False,
            **_no_window(),
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    url = done.stdout.strip()
    return url if done.returncode == 0 and local_url(url) else None


def start(exe: Path, config: Path, log_path: Path, timeout: float = START_TIMEOUT) -> str | None:
    """Start Spine's app on `config` detached (`spine-app --config <config> --no-browser`), its output appended to
    `log_path`, and wait until `spine-app --url` answers: None. One that cannot be started, ends without a running app
    or does not answer within `timeout` seconds: the last TAIL_LINES lines this start wrote to the log ("" when it wrote
    none), or why the log or the program failed. Blocks: the overview runs it in a thread."""
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log = log_path.open("ab")
    except OSError as exc:
        return f"cannot write {log_path}: {exc.strerror or type(exc).__name__}"
    with log:
        offset = log.seek(0, 2)  # where this start's output begins
        try:
            proc = _spawn_detached([str(exe), "--config", str(config), "--no-browser"], log)
        except OSError as exc:
            return f"cannot start {exe.name}: {exc.strerror or type(exc).__name__}"
    # A thread waits for it: it collects the exit status at once (no zombie while Spine runs). A daemon: Thalamus quits
    # without waiting for it.
    threading.Thread(target=proc.wait, name="spine-reaper", daemon=True).start()
    deadline = time.monotonic() + timeout
    while True:
        ended = proc.poll() is not None  # asked before --url: a second start ends at once, Spine answering
        if running_url(exe, config) is not None:
            return None
        if ended or time.monotonic() >= deadline:
            return tail(log_path, offset)
        time.sleep(POLL)


def tail(log_path: Path, offset: int) -> str:
    """The last TAIL_LINES lines of the log from byte `offset` on (what one start wrote, not the earlier ones'); empty
    when it cannot be read."""
    try:
        with log_path.open("rb") as log:
            log.seek(offset)
            text = log.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(text.splitlines()[-TAIL_LINES:])


def _spawn_detached(argv: list[str], log: BinaryIO) -> subprocess.Popen:
    """Start `argv` as a child that outlives Thalamus, its output into `log`: a session of its own (POSIX), or a
    process group of its own with a console that has no window (Windows), as Spine starts Thalamus
    (spine_app/companions.py): not DETACHED_PROCESS, since spine-app.exe is uv's console launcher, whose python child
    would get a console window of its own, whose closing ends Spine. On Windows it also breaks away from Thalamus'
    job; a job that allows no breakaway refuses that, and Spine starts within the job, which the log warns about."""
    kwargs: dict = {"stdin": subprocess.DEVNULL, "stdout": log, "stderr": subprocess.STDOUT}
    if sys.platform != "win32":
        return subprocess.Popen(argv, start_new_session=True, **kwargs)
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        return subprocess.Popen(argv, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **kwargs)
    except OSError as exc:
        logger.warning("Spine starts within Thalamus' job (no breakaway: %s); it may end with Thalamus", exc.strerror)
        return subprocess.Popen(argv, creationflags=flags, **kwargs)


def _no_window() -> dict:
    """Popen's arguments for a call of a moment: on Windows without a console window."""
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


async def page(request: Request) -> Response:
    """The running Spine app's start URL, asked once (at most URL_TIMEOUT, in a thread: the loop serves /mcp); a page
    saying Spine is not installed or not running otherwise; 404 without an included spine.toml."""
    config = spine_config(app_state(request).live.current.config)
    if config is None:
        raise HTTPException(404)
    exe = find_spine_app()
    if exe is None:
        return render(request, "spine.html", reason="not_installed")
    url = await asyncio.to_thread(running_url, exe, config)
    if url is None:
        return render(request, "spine.html", reason="not_running")
    return RedirectResponse(url, status_code=303)


routes = [Route("/spine", page)]
