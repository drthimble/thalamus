"""The templates and texts of a page: one Jinja environment over the package's templates/, and render(), which gives
a template what every page needs (Spine's context processors): t(), the request's language (`lang`, for <html
lang>), where the switchers return to (`here`), whether the sidebar is folded (`folded`), the languages by their own
names (`language_names`), the page the navigation marks (`nav`, None unless the route names one) and the version
the sidebar names (`version_release`, `version_build`: _version()).

t() is a global of the environment, so imported macros have it without `with context`; it reads the language of the
template being rendered, which render() sets for that call (rendering is synchronous, so no other request's
rendering comes between)."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from contextvars import ContextVar

from jinja2 import Environment, PackageLoader
from markupsafe import Markup, escape
from starlette.requests import Request
from starlette.responses import HTMLResponse

import thalamus
from thalamus.interfaces.web.i18n import DEFAULT_LANGUAGE, LANGUAGE_NAMES, MissingKey, catalog
from thalamus.interfaces.web.language import current_language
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


def t(key: str, /, count: int | None = None, **params) -> str:
    """The text of `key` in the language of the page being rendered (text())."""
    return text(_language.get(), key, count, **params)


env = Environment(loader=PackageLoader("thalamus.interfaces.web"), autoescape=True)
env.globals["t"] = t
env.globals["language_names"] = LANGUAGE_NAMES


def _here(request: Request) -> str:
    """Where the switchers return to: this page by its path, so a one-shot notice of the query is not shown again;
    the start for a page a POST showed (a GET there would not find it)."""
    return request.url.path if request.method == "GET" else "/"


def _version() -> tuple[str | None, str | None]:
    """The release of Thalamus and the build of the Dr.Thimble package it came from (None when started from the
    source code), read from thalamus.__version__ at each page; both None for a Thalamus that is not installed, so the
    sidebar shows no number it cannot explain."""
    if thalamus.__version__ == thalamus.UNKNOWN_VERSION:
        return None, None
    return thalamus.split_version(thalamus.__version__)


def render(
    request: Request, template: str, *, status: int = 200, headers: Mapping[str, str] | None = None, **context
) -> HTMLResponse:
    """`template` rendered for `request` with `context`, as an HTML response with `status` and `headers`."""
    lang = current_language(request)
    release, build = _version()
    values = {
        "lang": lang,
        "here": _here(request),
        "folded": is_folded(request),
        "nav": None,
        "version_release": release,
        "version_build": build,
        **context,
    }
    token = _language.set(lang)
    try:
        page = env.get_template(template).render(values)
    finally:
        _language.reset(token)
    return HTMLResponse(page, status_code=status, headers=headers)
