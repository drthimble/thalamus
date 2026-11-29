"""The page "Sources" as one renderer of its three tabs (plan 20, §5.2): Connections, Sources, Search & server, each
at an address of its own (TABS). The GET routes (sources_page) and the refused forms (sources_edit, settings_edit)
both render through render_tab. Every entry of a tab has its form folded under it (details.edit, as Spine's sinks),
the forms that add an entry fold under the list; several may be open at once, as the browser keeps them, without a
script and without state on the server. Each form's ids start with its anchor (EntryForm.at), so none stands twice.
A refused form comes back on its tab unfolded (`refused`), with its inputs and its message.

Above every tab stands what went wrong (the last error of a reload, the warnings, the notices) and the panel of the
last check; a tab with a source in trouble carries Spine's red chip (attention). Sources and connections stand in a
card per kind, as Spine's sinks, each with its rows and the form that adds one; a kind with none still has its card.
Every card folds as Spine's do, closed unless it needs a look (`opened`): its source in trouble, its form refused, or
an entry of it named by `?open=` (a save returns there)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from starlette.requests import Request
from starlette.responses import Response

from thalamus.app.launcher import APP_HOSTS
from thalamus.core import lan
from thalamus.core.config import ServerConfig
from thalamus.core.connections import CONNECTION_KINDS, SOURCE_KEY
from thalamus.core.stand import rights_warnings
from thalamus.interfaces.web.forms import Form
from thalamus.interfaces.web.language import current_language
from thalamus.interfaces.web.render import core_text, render
from thalamus.interfaces.web.sources import SourceRow, connection_rows, file_settings, source_rows
from thalamus.interfaces.web.state import WebState, web_state

Tab = Literal["connections", "sources", "search"]
TABS: dict[Tab, str] = {"connections": "/sources/connections", "sources": "/sources", "search": "/sources/search"}


@dataclass(frozen=True)
class EntryForm:
    """A form of a tab: `at` is its anchor, the start of its ids and the place of its message
    (new-connection-<table>, connection-<table>-<name>, new-source-<kind>, source-<name>, settings-<section>),
    `page` the data of its fields (sources_edit.connection_page, source_page, override_page;
    settings_edit.settings_page), `form` its values and refusal."""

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


def card_of(at: str, kinds: dict[str, str]) -> str:
    """The card an entry's anchor `at` stands in (`kinds`: each source's kind by name, "" for an orphan): a source's
    sources-<kind> (sources-orphans), a connection's connections-<table>, a file section's own card."""
    if at.startswith("new-source-"):
        return "sources-" + at.removeprefix("new-source-")
    if at.startswith("source-"):
        return "sources-" + (kinds.get(at.removeprefix("source-")) or "orphans")
    if at.startswith(("connection-", "new-connection-")):
        return "connections-" + at.removeprefix("new-").split("-", 2)[1]
    return at  # settings-<section>: the card is the entry


def opened(rows: list[SourceRow], asked: list[str], refused: str) -> frozenset[str]:
    """The cards the tab shows open: those with an active source in trouble, the one of the refused form, and those
    of the entries `asked` (?open=)."""
    kinds = {row.name: row.kind for row in rows}
    trouble = {card_of("source-" + name, kinds) for _, names in attention(rows).get("sources", []) for name in names}
    return frozenset(trouble | {card_of(at, kinds) for at in [*asked, refused] if at})


def needs_restart(state: WebState, server: ServerConfig) -> bool:
    """Whether the file's [server] host or port is not where the app listens: the next start applies it."""
    return (APP_HOSTS.get(server.host, server.host), server.port) != (state.address, state.port)


async def render_tab(
    request: Request, tab: Tab, forms: dict[str, EntryForm], refused: EntryForm | None = None, *, status: int = 200
) -> Response:
    """The tab `tab` of the page with the forms of its entries by anchor (sources_edit.tab_forms,
    settings_edit.settings_forms); `refused` takes its entry's place, unfolded."""
    if refused is not None:
        forms = {**forms, refused.at: refused}
    state = web_state(request)
    live = state.live
    stand = live.current  # the state source_rows reads too: it takes live.current before its first await
    sources = await source_rows(live)
    server = stand.config.server
    return render(
        request,
        "sources.html",
        status=status,
        nav="sources",
        tab=tab,
        tab_urls=TABS,  # "Check" returns to the tab, also from a refused POST shown under its own path
        attention=attention(sources),
        forms=forms,
        refused=refused.at if refused is not None else "",
        opened=opened(sources, request.query_params.getlist("open"), refused.at if refused is not None else ""),
        sources=sources,
        source_kinds=tuple(SOURCE_KEY.values()),  # a card per kind, in this order
        connections=connection_rows(stand),
        connection_kinds=tuple(CONNECTION_KINDS),
        settings=file_settings(stand.config),
        skipped_clients=stand.config.skipped_clients,  # [clients.*] of the file: only `thalamus serve` reads them
        warnings=[*stand.warnings, *rights_warnings(live.access, stand.info)],  # rights change without a reload
        notices=live.notices[::-1],
        last_error=core_text(current_language(request), live.last_error) if live.last_error else None,
        saved=request.query_params.get("saved") == "1",  # back from a form's save: did the reload take it?
        check=state.check,
        interpreter=lan.interpreter(),  # the Local Network hint names it
        running={"host": state.address, "port": state.port},  # where the app listens now
        restart=needs_restart(state, server),  # the next start applies the file's [server] host or port
    )
