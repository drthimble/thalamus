"""Whether the sidebar is folded to a rail of icons: the browser's cookie, set by the button in the sidebar (POST
/sidebar), as the language (language.py); as in Spine's spine_app/web/sidebar.py. The page is rendered folded or
not, so it does not jump while it loads; a window too narrow for the sidebar shows it as a bar on top either way
(base.css). Like every form, the button passes the guard (security.WebGuard)."""

from __future__ import annotations

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import RedirectResponse
from starlette.routing import Route

from thalamus.app.instance import Instance
from thalamus.interfaces.web.language import COOKIE_MAX_AGE, local_target
from thalamus.interfaces.web.state import web_state

FOLDED = "1"


def sidebar_cookie(instance: Instance) -> str:
    """The name of the cookie of the instance's sidebar: per instance, as the language's."""
    return f"thalamus_side_{instance.instance_id}"


def is_folded(request: Request) -> bool:
    """Whether the sidebar of `request`'s page is folded."""
    return request.cookies.get(sidebar_cookie(web_state(request).instance)) == FOLDED


async def fold(request: Request) -> RedirectResponse:
    # The button of the sidebar: folded "1" or "0", and the page it was sent from.
    form = await request.form()
    folded = form.get("folded")
    if folded not in (FOLDED, "0"):
        raise HTTPException(400)
    response = RedirectResponse(local_target(str(form.get("next", "/"))), status_code=303)
    response.set_cookie(
        sidebar_cookie(web_state(request).instance),
        folded,
        max_age=COOKIE_MAX_AGE,
        path="/",
        httponly=True,
        samesite="Strict",
    )
    return response


routes = [Route("/sidebar", fold, methods=["POST"])]
