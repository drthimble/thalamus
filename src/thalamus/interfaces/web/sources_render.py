"""The page "Sources" as one renderer of its three tabs (plan 20, §5.2): Connections, Sources, Search & server, each
at an address of its own (TABS). The GET routes (sources_page) and the refused forms (sources_edit, settings_edit)
both render through render_tab, so a refused form comes back on its tab with that form open (OpenForm) and nothing
else open: a page holds at most one form, rendered by the server, so no id stands twice and no script is needed.

Above every tab stands what went wrong (the last error of a reload, the warnings, the notices) and the panel of the
last check; a tab with a source in trouble carries Spine's red chip (attention)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from starlette.requests import Request
from starlette.responses import Response

from thalamus.core import lan
from thalamus.core.stand import rights_warnings
from thalamus.interfaces.web.forms import Form
from thalamus.interfaces.web.render import render
from thalamus.interfaces.web.sources import SourceRow, connection_rows, file_settings, source_rows
from thalamus.interfaces.web.state import web_state

Tab = Literal["connections", "sources", "search"]
TABS: dict[Tab, str] = {"connections": "/sources/connections", "sources": "/sources", "search": "/sources/search"}


@dataclass(frozen=True)
class OpenForm:
    """The one open form of a tab: `at` is its anchor and the place of its message (new-connection,
    connection-<kind>-<name>, new-source, source-<name>, settings-<section>), `page` the data of its fields
    (sources_edit.connection_page, source_page, override_page; settings_edit.settings_page), `form` its values and
    refusal."""

    at: str
    page: dict[str, Any]
    form: Form


def attention(rows: list[SourceRow]) -> dict[Tab, list[tuple[str, list[str]]]]:
    """The tabs that need a look, each with what is wrong and where (Spine's chip names both): Sources while an active
    source has an error or is unreachable, as (state, the names in source order) per state."""
    broken: dict[str, list[str]] = {"error": [], "unreachable": []}
    for row in rows:
        if row.active and row.status is not None and row.status.state in broken:
            broken[row.status.state].append(row.name)
    found = [(state, names) for state, names in broken.items() if names]
    return {"sources": found} if found else {}


async def render_tab(request: Request, tab: Tab, open: OpenForm | None = None, *, status: int = 200) -> Response:
    """The tab `tab` of the page, with `open` as its one open form."""
    state = web_state(request)
    live = state.live
    stand = live.current  # the state source_rows reads too: it takes live.current before its first await
    sources = await source_rows(live)
    return render(
        request,
        "sources.html",
        status=status,
        nav="sources",
        tab=tab,
        tab_urls=TABS,  # "Check" returns to the tab, also from a refused POST shown under its own path
        attention=attention(sources),
        open=open,
        sources=sources,
        connections=connection_rows(stand),
        settings=file_settings(stand.config),
        skipped_clients=stand.config.skipped_clients,  # [clients.*] of the file: only `thalamus serve` reads them
        warnings=[*stand.warnings, *rights_warnings(live.access, stand.info)],  # rights change without a reload
        notices=live.notices[::-1],
        last_error=live.last_error,
        saved=request.query_params.get("saved") == "1",  # back from a form's save: did the reload take it?
        check=state.check,
        interpreter=lan.interpreter(),  # the Local Network hint names it
    )
