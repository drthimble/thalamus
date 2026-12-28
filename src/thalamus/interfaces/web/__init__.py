"""The web layer of `thalamus app`: Starlette routes and Jinja templates behind the guards of a web app on 127.0.0.1,
in the look and structure of Spine's app (spine_app/web).

Each page has a module with its routes (`routes`, the counterpart of a Spine blueprint): `session` (the start URL,
the health check, quitting), `language` (the switcher), `sidebar` (folding it), `overview` (the start page),
`sources_page` (the tabs of the page Sources; `sources` holds its data, `sources_render` renders it), `tokens`,
`users`, `log`, `spine` (the sidebar's link to Spine's app) and `companion` (the one to Colliculus);
`sources_edit` holds the forms of the page Sources,
`settings_edit` those of its `[semantic]` and `[search_all]`, `check` their "Check" buttons. Their routes are plain
functions that read what the app shares from its AppState (`state`); `render` renders a template with the texts of
the request's language, `security` holds the guard, `fields` the generated fields of a form ("Advanced",
`[semantic]`, `[search_all]`)."""

from __future__ import annotations

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.routing import Mount
from starlette.staticfiles import StaticFiles

from thalamus.interfaces.web import (
    check,
    companion,
    language,
    log,
    overview,
    session,
    settings_edit,
    sidebar,
    sources_edit,
    sources_page,
    spine,
    tokens,
    users,
)
from thalamus.interfaces.web.security import WebGuard
from thalamus.interfaces.web.state import AppState

PAGE_MODULES = (
    session, language, sidebar, overview, sources_page, sources_edit, settings_edit, check, tokens, users, log, spine,
    companion,
)


def create_app(state: AppState, mcp_app: Starlette | None = None) -> Starlette:
    """The app of the pages on `state`, behind WebGuard; with `mcp_app` (FastMCP's http_app(path="/mcp")) mounted
    last, so /mcp reaches it, and its lifespan as the app's. The app logs no request URL, since the start URL
    carries the secret: it adds no logging of its own."""
    routes = [route for module in PAGE_MODULES for route in module.routes]
    routes.append(Mount("/static", StaticFiles(packages=[("thalamus.interfaces.web", "static")]), name="static"))
    if mcp_app is not None:
        routes.append(Mount("/", app=mcp_app))
    app = Starlette(
        routes=routes,
        middleware=[Middleware(WebGuard, state=state)],
        lifespan=mcp_app.lifespan if mcp_app is not None else None,
    )
    app.state.web = state
    return app
