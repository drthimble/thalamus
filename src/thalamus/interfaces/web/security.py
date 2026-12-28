"""The guards of a web app on 127.0.0.1, as in Spine's spine_app/web/security.py. Any web page in the same browser
can send requests to it, and on a machine with several users anyone can reach 127.0.0.1. So every request must name
the app's own host (against DNS rebinding) and come from this computer (with `[server] host = "0.0.0.0"` others reach
the port), every changing request must come from the app's own pages (against forms of foreign pages), and every
request but the start, the health check and the static files must carry the instance's cookie with the value of this
start of the app, which only the start URL with the app's secret sets (against other users and forged requests outside
a browser). And no answer may be shown in a frame: a page on another port of 127.0.0.1 is the same site for the
browser (SameSite ignores ports) and could otherwise frame the app and trick clicks into it.

/mcp is none of this: its clients are no browsers, they send a bearer token, which FastMCP checks. Nor is any other
path in PASSED (names.py): its route checks a token of its own.

The same file, byte for byte, in Thalamus and Colliculus: a change goes to both (Dr.Thimble's build_zip.py compares
them). What is an app's own stands in names.py beside it."""

from __future__ import annotations

import hmac
from ipaddress import ip_address

from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response
from starlette.status import WS_1008_POLICY_VIOLATION
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .names import APP_NAME, PASSED, Instance
from .render import render
from .state import AppState

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})  # they never change anything
OPEN_PATHS = frozenset({"/start", "/health"})  # and everything below /static/
NO_FRAMING = {"X-Frame-Options": "DENY", "Content-Security-Policy": "frame-ancestors 'none'"}
MCP_PATH = "/mcp"


def cookie_name(instance: Instance) -> str:
    """The name of the instance's cookie. A browser keeps cookies apart by host, not by port, so two instances on
    127.0.0.1 need two names to neither overwrite nor accept each other's."""
    return f"{APP_NAME}_{instance.instance_id}"


def allowed_hosts(port: int) -> frozenset[str]:
    """The Host values the app answers to on `port`."""
    return frozenset({f"127.0.0.1:{port}", f"localhost:{port}"})


def matches(value: str | None, secret: str) -> bool:
    """Whether `value` is `secret` (the app's secret or a start's cookie value), compared in constant time. Compared
    as bytes, since hmac.compare_digest refuses a str that is not ASCII, and such a value must be refused, not
    fail."""
    return value is not None and hmac.compare_digest(value.encode("utf-8", "replace"), secret.encode("utf-8"))


class WebGuard:
    """Check every request of the pages before its route, in this order:

    1. Its Host is one of allowed_hosts(state.port) and its client's address a loopback one, else 403. The port is
       read per request: a server started on port 0 learns its port only after the app exists and then sets
       state.port.
    2. A method other than GET, HEAD and OPTIONS comes from the app's own pages, else 403: its Origin is the app's
       origin, or, without an Origin, its Referer lies below it.
    3. Outside the start, the health check and the static files the instance's cookie holds state.token, the value
       of this start of the app (never the app's secret), else 401 with the page that asks to open the app through its
       command. A request of htmx (HX-Request: a tab of an earlier start) gets HX-Refresh as well: htmx swaps no 401,
       so the tab loads anew and shows that page.

    A 403 says why ("host", "remote" or "origin") on the page forbidden.html. Every response, a refusal as well, carries
    NO_FRAMING: no page may show the app in a frame.

    /mcp and everything below it pass untouched, and so do PASSED and the lifespan; any other scope that is no HTTP
    request is refused (a websocket closed with 1008). The guard is plain ASGI, not BaseHTTPMiddleware, which would
    buffer the streams of /mcp."""

    def __init__(self, app: ASGIApp, *, state: AppState) -> None:
        self.app = app
        self.state = state

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] == "lifespan" or path == MCP_PATH or path in PASSED or path.startswith(MCP_PATH + "/"):
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":  # a websocket (the pages have none) or a scope the guard does not know
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": WS_1008_POLICY_VIOLATION})
            return
        started = False

        async def send_unframed(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                headers = MutableHeaders(scope=message)
                for name, value in NO_FRAMING.items():
                    headers[name] = value
            await send(message)

        # A failing route gets its 500 here, with NO_FRAMING: Starlette's ServerErrorMiddleware sits outside the
        # guard and would answer without it. The error rises on, for the server's log.
        try:
            refusal = self._refusal(Request(scope))
            if refusal is not None:
                await refusal(scope, receive, send_unframed)
            else:
                await self.app(scope, receive, send_unframed)
        except Exception:
            if not started:
                await PlainTextResponse("Internal Server Error", status_code=500)(scope, receive, send_unframed)
            raise

    def _refusal(self, request: Request) -> Response | None:
        host = request.headers.get("host", "")
        if host not in allowed_hosts(self.state.port):
            return render(request, "forbidden.html", status=403, reason="host")
        if not _from_this_computer(request):
            return render(request, "forbidden.html", status=403, reason="remote")
        if request.method not in SAFE_METHODS and not _from_own_page(request, host):
            return render(request, "forbidden.html", status=403, reason="origin")
        path = request.url.path
        is_open = path in OPEN_PATHS or path.startswith("/static/")
        if not is_open and not matches(request.cookies.get(cookie_name(self.state.instance)), self.state.token):
            headers = {"HX-Refresh": "true"} if "HX-Request" in request.headers else None
            return render(request, "locked.html", status=401, headers=headers)
        return None


def _from_this_computer(request: Request) -> bool:
    try:
        return request.client is not None and ip_address(request.client.host).is_loopback
    except ValueError:  # no IP address
        return False


def _from_own_page(request: Request, host: str) -> bool:
    own = f"http://{host}"
    origin = request.headers.get("Origin")
    if origin is not None:
        return origin == own
    return request.headers.get("Referer", "").startswith(own + "/")
