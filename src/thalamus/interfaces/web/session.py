"""The session of one start of the app, as in Spine's spine_app/web/session.py: the start URL that sets the
instance's cookie (GET /start), the health check the launcher asks (GET /health) and quitting (POST /quit). The start
and the health check are the routes a request without the cookie reaches (security.OPEN_PATHS)."""

from __future__ import annotations

from starlette.background import BackgroundTask
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from thalamus.app.instance import HEALTH_NONCE, health_proof
from thalamus.interfaces.web.render import render
from thalamus.interfaces.web.security import cookie_name, matches
from thalamus.interfaces.web.state import web_state

COOKIE_MAX_AGE = 31_536_000  # a year: it outlives a restart of the browser, not of the app
HOME = "/overview"  # where the start and / lead


async def start(request: Request) -> Response:
    # The cookie gets the value of this start of the app (the state's token) when the key is the app's secret.
    state = web_state(request)
    if not matches(request.query_params.get("key"), state.secret):
        return render(request, "forbidden.html", status=403, reason="key")
    # 303 to the first page: the address bar no longer shows the key.
    response = RedirectResponse(HOME, status_code=303)
    response.set_cookie(
        cookie_name(state.instance),
        state.token,
        max_age=COOKIE_MAX_AGE,
        path="/",
        httponly=True,
        samesite="Strict",
    )
    return response


async def health(request: Request) -> JSONResponse:
    # The launcher's challenge: with a nonce the answer carries the proof of the secret (never the secret itself),
    # so the launcher hands the start URL only to this app.
    state = web_state(request)
    answer = {"app": "thalamus", "instance": state.instance.instance_id}
    nonce = request.query_params.get("nonce", "")
    if HEALTH_NONCE.fullmatch(nonce):
        answer["proof"] = health_proof(state.secret, nonce)
    return JSONResponse(answer)


async def quit_app(request: Request) -> Response:
    response = render(request, "bye.html")
    response.background = BackgroundTask(web_state(request).shutdown)  # after the page has gone out, not before
    return response


async def home(request: Request) -> RedirectResponse:
    return RedirectResponse(HOME, status_code=303)


routes = [
    Route("/", home),
    Route("/start", start),
    Route("/health", health),
    Route("/quit", quit_app, methods=["POST"]),
]
