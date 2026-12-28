"""The language of a request: the browser's cookie (set by the switcher in the sidebar, POST /language), else its
Accept-Language, else English (i18n.pick_language). As in Spine's spine_app/web/language.py; the texts themselves
are render.py's.

The choice lives in a cookie of the browser, not in the config file: the switcher must work just when the file is
broken and the pages show its errors. Like every form, the switch passes the guard (security.WebGuard).

The same file, byte for byte, in Thalamus and Colliculus: a change goes to both (Dr.Thimble's build_zip.py compares
them). What is an app's own stands in names.py beside it."""

from __future__ import annotations

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import RedirectResponse
from starlette.routing import Route

from .names import APP_NAME, LANGUAGES, Instance, pick_language
from .state import app_state

COOKIE_MAX_AGE = 31_536_000  # a year: the choice outlives restarts of the browser and the app


def language_cookie(instance: Instance) -> str:
    """The name of the cookie of the instance's language: per instance, as security.cookie_name, so two instances
    on 127.0.0.1 keep their own."""
    return f"{APP_NAME}_lang_{instance.instance_id}"


def current_language(request: Request) -> str:
    """The language of `request`."""
    cookie = request.cookies.get(language_cookie(app_state(request).instance))
    return pick_language(cookie, request.headers.get("Accept-Language"))


def local_target(target: str) -> str:
    """`target` when it is a path of this app, else "/": no other host (//host, or /\\host and a path with a tab or
    line break, which browsers turn into //host) and no scheme."""
    if (
        not target.startswith("/")
        or target.startswith("//")
        or "\\" in target
        or any(ord(char) < 0x20 or ord(char) == 0x7F for char in target)
    ):
        return "/"
    return target


async def switch(request: Request) -> RedirectResponse:
    # The form of the sidebar: the language and the page it was sent from, where it returns.
    form = await request.form()
    lang = form.get("lang")
    if lang not in LANGUAGES:
        raise HTTPException(400)
    response = RedirectResponse(local_target(str(form.get("next", "/"))), status_code=303)
    response.set_cookie(
        language_cookie(app_state(request).instance),
        lang,
        max_age=COOKIE_MAX_AGE,
        path="/",
        httponly=True,
        samesite="Strict",
    )
    return response


routes = [Route("/language", switch, methods=["POST"])]
