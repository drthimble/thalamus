"""The sidebar's item "Spine" (GET /spine), the counterpart of Spine's "Thalamus" (spine_app/thalamus.py and GET
/thalamus in knowledge-pipeline): shown only while the config includes a spine.toml; a click asks the running Spine
app for its start URL and sends the browser there.

The contract is the call of Spine's CLI: `spine-app --url --config <spine.toml>` prints the start URL of the running
app with exit 0, exits 1 without output when none runs, and creates no files. Thalamus never reads Spine's secret.
The start URL carries Spine's key: it goes only into the redirect's location, never into a log or a page."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from thalamus.core.config import AppConfig
from thalamus.interfaces.web.render import render
from thalamus.interfaces.web.state import web_state

SPINE_TOML = "spine.toml"
URL_TIMEOUT = 3.0  # seconds `spine-app --url` may take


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


def _no_window() -> dict:
    """Popen's arguments for a call of a moment: on Windows without a console window."""
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


async def page(request: Request) -> Response:
    """The running Spine app's start URL, asked once (at most URL_TIMEOUT, in a thread: the loop serves /mcp); a page
    saying Spine is not installed or not running otherwise; 404 without an included spine.toml."""
    config = spine_config(web_state(request).live.current.config)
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
