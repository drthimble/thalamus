"""The templates and texts of a page: one Jinja environment over the package's templates/, and render(), which gives
a template what every page needs (Spine's context processors): t(), the request's language (`lang`, for <html
lang>), where the switchers return to (`here`), whether the sidebar is folded (`folded`), the languages by their own
names (`language_names`), whether the sidebar shows "Spine" (`spine_nav`: the config includes a spine.toml)
and Colliculus (`companion_nav`: its switch is on there; `companion` names it), the
page the navigation marks (`nav`, None unless the route names one) and the release the sidebar names
(`version_release`: _release()). The filter `local_time` writes a moment as Spine's does ("26 November 2026, 21:03",
format.time, in the page's language), `since` the start of a state ("not reachable since …", "3× since …"),
`code_spans` a field's help (a catalog text) with its `code` as <code>.

t() is a global of the environment, so imported macros have it without `with context`; it reads the language of the
template being rendered, which render() sets for that call (rendering is synchronous, so no other request's
rendering comes between)."""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from contextvars import ContextVar
from datetime import date, datetime

from jinja2 import Environment, PackageLoader
from markupsafe import Markup, escape
from starlette.requests import Request
from starlette.responses import HTMLResponse

import thalamus
from thalamus.core.messages import messages_of
from thalamus.interfaces.web.companion import switched_on
from thalamus.interfaces.web.i18n import DEFAULT_LANGUAGE, LANGUAGE_NAMES, MissingKey, catalog
from thalamus.interfaces.web.language import current_language
from thalamus.interfaces.web.names import COMPANION
from thalamus.interfaces.web.sidebar import is_folded

log = logging.getLogger(__name__)

_language: ContextVar[str] = ContextVar("language", default=DEFAULT_LANGUAGE)
# A missing text fails (MissingKey) instead of falling back, as Spine's I18N_STRICT: the web tests set it, so a page
# that renders a key without a text fails its test.
STRICT = False


def text(lang: str, key: str, /, count: int | None = None, **params) -> str:
    """The text of `key` in `lang` (Catalog.t). For a key ending in _html it is Markup, its parameters escaped first;
    any other text is plain text, which Jinja escapes. A key without a text in `lang` gives the English text, else
    the key, and logs a warning: a page must not fail over a text. With STRICT (the tests) it raises MissingKey."""
    if key.endswith("_html"):
        params = {name: escape(value) for name, value in params.items()}
    try:
        shown = catalog(lang).t(key, count, **params)
    except MissingKey:
        if STRICT:
            raise
        log.warning("no %s text for %s", lang, key)
        try:
            shown = catalog(DEFAULT_LANGUAGE).t(key, count, **params)
        except MissingKey:
            shown = key
    return Markup(shown) if key.endswith("_html") else shown


def core_text(lang: str, shown: str) -> str:
    """A text of the core as a page shows it: a CodedText (a coded ConfigError's text) in `lang`, its messages'
    catalog texts core.<code>, one line each; any other text as it is (the core's English)."""
    held = messages_of(shown)
    if not held:
        return shown
    return "\n".join(text(lang, f"core.{m.code}", **m.params) for m in held)


def t(key: str, /, count: int | None = None, **params) -> str:
    """The text of `key` in the language of the page being rendered (text())."""
    return text(_language.get(), key, count, **params)


def local_time(moment: datetime | str, seconds: bool = False) -> str:
    """`moment` (a datetime or an ISO timestamp, as the databases and logs hold them) in local time, "26 November 2026,
    21:03" (format.time, the month's name from format.months), in the language of the page being rendered; with
    `seconds` the time to the second. A text that is no ISO timestamp, or a moment with no local time (a naive edge
    time such as 0001-01-01T00:00:00 from a corrupt log line), as it is."""
    try:
        local = (datetime.fromisoformat(moment) if isinstance(moment, str) else moment).astimezone()
    except (ValueError, OverflowError, OSError):  # OSError: how Windows refuses such a time
        return str(moment)
    # The catalog directly, as Spine's filters: t() has no list; the catalog tests guarantee the keys.
    texts = catalog(_language.get())
    month = texts.list("format.months")[local.month - 1]
    hhmm = f"{local:%H:%M:%S}" if seconds else f"{local:%H:%M}"
    return texts.t("format.time", day=local.day, month=month, year=local.year, hhmm=hhmm)


def long_date(day: date) -> str:
    """`day` with its weekday, as Spine's overview names it: "Saturday, November 14" (format.long_date), in the
    language of the page being rendered."""
    texts = catalog(_language.get())
    return texts.t(
        "format.long_date",
        weekday=texts.list("format.weekdays")[day.weekday()],
        day=day.day,
        month=texts.list("format.months")[day.month - 1],
    )


_CODE_SPAN = re.compile(r"`([^`\n]+)`")


def code_spans(text: str) -> Markup:
    """`text` escaped, each `x` in backticks as <code>x</code>: a field's help (fields.* in the catalogs) marks code
    as Markdown does, the pages as <code>."""
    return Markup(_CODE_SPAN.sub(r"<code>\1</code>", str(escape(text))))


def since(moment: datetime) -> str:
    """`moment` in local time for "since …": the time alone today, on another day with the date (local_time)."""
    local = moment.astimezone()
    today = datetime.now().astimezone().date()
    return f"{local:%H:%M}" if local.date() == today else local_time(local)


env = Environment(loader=PackageLoader("thalamus.interfaces.web"), autoescape=True)
env.globals["t"] = t
env.filters["local_time"] = local_time
env.filters["long_date"] = long_date
env.filters["code_spans"] = code_spans
env.filters["since"] = since
env.globals["language_names"] = LANGUAGE_NAMES
env.globals["companion"] = COMPANION


def _here(request: Request) -> str:
    """Where the switchers return to: this page by its path, so a one-shot notice of the query is not shown again;
    the start for a page a POST showed (a GET there would not find it)."""
    return request.url.path if request.method == "GET" else "/"


def _release() -> str | None:
    """The release of Thalamus, read from thalamus.__version__ at each page, without the build of the Dr.Thimble
    package it came from (Spine's card Instance names that); None for a Thalamus that is not installed, so the sidebar
    shows no number it cannot explain."""
    if thalamus.__version__ == thalamus.UNKNOWN_VERSION:
        return None
    return thalamus.split_version(thalamus.__version__)[0]


def render(
    request: Request, template: str, *, status: int = 200, headers: Mapping[str, str] | None = None, **context
) -> HTMLResponse:
    """`template` rendered for `request` with `context`, as an HTML response with `status` and `headers`."""
    from thalamus.interfaces.web.spine import included  # spine renders its page with this module: import late

    lang = current_language(request)
    spine_toml = included(request)
    values = {
        "lang": lang,
        "here": _here(request),
        "folded": is_folded(request),
        "spine_nav": spine_toml is not None,
        "companion_nav": switched_on(spine_toml),
        "nav": None,
        "version_release": _release(),
        **context,
    }
    token = _language.set(lang)
    try:
        page = env.get_template(template).render(values)
    finally:
        _language.reset(token)
    return HTMLResponse(page, status_code=status, headers=headers)
