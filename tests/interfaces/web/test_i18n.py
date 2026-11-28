"""The catalogs of the pages' texts and the choice of a browser's language."""

import logging
import re
import string
from datetime import UTC, date, datetime
from importlib import resources
from pathlib import Path

import pytest
from markupsafe import Markup

from thalamus.interfaces.web import render as render_module
from thalamus.interfaces.web.i18n import (
    DEFAULT_LANGUAGE,
    LANGUAGE_NAMES,
    LANGUAGES,
    Catalog,
    MissingKey,
    catalog,
    pick_language,
)

WEB_DIR = Path(render_module.__file__).parent
# A t("…") with a literal key, in Python or a template; t(f"…") (a dynamic key) is no match.
T_CALL = re.compile(r"""\bt\(\s*(["'])([^"'{}]+)\1""")
PLURAL = (".one", ".other")
# What a plain text must not hold: a tag's "<" or a character reference, which Jinja would escape.
MARKUP = re.compile(r"<|&(?:#[0-9]+|#[xX][0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]*);")


def _placeholders(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name is not None}


def _base_key(key: str) -> str:
    for form in PLURAL:
        if key.endswith(form):
            return key[: -len(form)]
    return key


def test_catalogs_have_same_keys_and_placeholders():
    assert LANGUAGES == ("en", "de") and DEFAULT_LANGUAGE == "en" and set(LANGUAGE_NAMES) == set(LANGUAGES)
    english, german = catalog("en").texts, catalog("de").texts
    assert english and set(german) == set(english)
    for key, text in english.items():
        names = _placeholders(text)
        assert all(name.isidentifier() for name in names), (key, names)
        assert _placeholders(german[key]) == names, key


def test_only_html_keys_carry_markup():
    for lang in LANGUAGES:
        for key, text in catalog(lang).texts.items():
            if not _base_key(key).endswith("_html"):
                assert not MARKUP.search(text), (lang, key)


def test_used_keys_exist():
    files = [*WEB_DIR.glob("*.py"), *(WEB_DIR / "templates").glob("*.html")]
    used = {match.group(2) for path in files for match in T_CALL.finditer(path.read_text(encoding="utf-8"))}
    assert "base.nav.sources" in used and "locked.heading" in used
    keys = set(catalog("en").texts)
    missing = [key for key in used if key not in keys and not all(key + form in keys for form in PLURAL)]
    assert not missing


def test_catalog_texts_and_plurals():
    book = Catalog("en", {"a": {"b": "Hello {name}"}, "n": {"one": "{count} file", "other": "{count} files"}})
    assert book.t("a.b", name="{x}") == "Hello {x}"
    assert (book.t("n", count=1), book.t("n", count=2)) == ("1 file", "2 files")
    with pytest.raises(MissingKey):
        book.t("a.c")
    with pytest.raises(TypeError):
        Catalog("en", {"a": 1})
    with pytest.raises(ValueError):
        catalog("fr")


def test_catalogs_are_package_data():
    assert resources.files("thalamus.interfaces.web.i18n").joinpath("de.toml").is_file()
    assert resources.files("thalamus.interfaces.web").joinpath("static", "htmx.min.js").is_file()


@pytest.mark.parametrize(
    ("cookie", "header", "lang"),
    [
        ("de", "en", "de"),
        ("fr", "de", "de"),
        (None, "de-AT,en;q=0.5", "de"),
        (None, "en;q=0.4,de;q=0.9", "de"),
        (None, "de;q=0,en", "en"),
        (None, "fr,*", "en"),
        (None, "de;q=x", "en"),
        (None, None, "en"),
    ],
)
def test_pick_language(cookie, header, lang):
    assert pick_language(cookie, header) == lang


def test_missing_text_falls_back_to_english_then_key(monkeypatch, caplog):
    monkeypatch.setattr(render_module, "STRICT", False)
    monkeypatch.setitem(catalog("en").texts, "only.en", "English {x}")
    with caplog.at_level(logging.WARNING, logger=render_module.__name__):
        assert render_module.text("de", "only.en", x=1) == "English 1"
        assert render_module.text("de", "no.such.key") == "no.such.key"
    assert "no de text for only.en" in caplog.text and "no de text for no.such.key" in caplog.text


def test_html_keys_escape_their_parameters(monkeypatch):
    monkeypatch.setitem(catalog("en").texts, "x.file_html", "File: <code>{path}</code>")
    shown = render_module.text("en", "x.file_html", path="<b>")
    assert isinstance(shown, Markup) and shown == "File: <code>&lt;b&gt;</code>"


async def test_page_with_unknown_key_fails_when_strict(web, login, monkeypatch):
    state, client = web
    await login(client, state)
    monkeypatch.delitem(catalog("en").texts, "sources.title")
    with pytest.raises(MissingKey):
        await client.get("/sources")
    monkeypatch.setattr(render_module, "STRICT", False)
    r = await client.get("/sources")
    assert r.status_code == 200 and "<h2>sources.title</h2>" in r.text


def test_since_adds_the_date_when_not_today():
    now = datetime.now().astimezone()
    assert render_module.since(now) == now.strftime("%H:%M")
    assert render_module.since(datetime(2026, 11, 20, 21, 12).astimezone()) == "20 November 2026, 21:12"
    utc = datetime(2026, 11, 20, 20, 12, tzinfo=UTC)
    assert render_module.since(utc) == render_module.local_time(utc.astimezone())  # local time


def test_local_time_in_the_page_language():
    moment = datetime(2026, 3, 4, 9, 5, 7).astimezone()
    assert render_module.local_time(moment) == "4 March 2026, 09:05"
    assert render_module.local_time(moment.isoformat(), seconds=True) == "4 March 2026, 09:05:07"
    assert render_module.local_time("not a time") == "not a time"
    for edge in ("0001-01-01T00:00:00", "9999-12-31T23:59:59"):  # naive edge times: no local time exists for them
        assert render_module.local_time(edge) == edge
    token = render_module._language.set("de")
    try:
        assert render_module.local_time(moment) == "4. März 2026, 09:05"
    finally:
        render_module._language.reset(token)


def test_long_date_in_the_page_language():
    # As Spine's overview names the day: weekday, day and month, no year.
    assert render_module.long_date(date(2026, 11, 28)) == "Saturday, November 28"
    token = render_module._language.set("de")
    try:
        assert render_module.long_date(date(2026, 11, 28)) == "Samstag, 28. November"
    finally:
        render_module._language.reset(token)


def test_catalogs_have_the_same_lists():
    english, german = catalog("en").lists, catalog("de").lists
    assert set(german) == set(english) and len(english["format.months"]) == 12
    assert all(len(german[key]) == len(items) for key, items in english.items())
    assert catalog("en").list("format.months")[0] == "January"
    with pytest.raises(MissingKey):
        catalog("en").list("format.time")  # a text, no list


def test_code_spans_escape_and_mark_code():
    shown = render_module.code_spans("Sent as `model` <b>, `a<b>` and a lone ` tick")
    assert shown == "Sent as <code>model</code> &lt;b&gt;, <code>a&lt;b&gt;</code> and a lone ` tick"
    assert isinstance(shown, Markup)
