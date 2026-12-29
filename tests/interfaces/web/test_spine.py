"""The sidebar's item "Spine": shown only with an included spine.toml; GET /spine asks `spine-app --url --config
<spine.toml>` and redirects to the running Spine app's start URL, or shows why it cannot (not installed, not
running). A fake spine-app (a script in tmp_path) stands in for Spine."""

import re
import sys
from pathlib import Path

import pytest

from thalamus.interfaces.web import companion, spine

TOML = """\
[server]
port = 8700

[wikis.w]
web_url = "https://g.x/a/w"
forge = "forgejo"

[sources.facts_wiki]
wiki = "w"
purpose = "Facts."
"""
SPINE = '[wikis.team]\nweb_url = "https://g.x/a/team"\nforge = "forgejo"\n'
WITH_SPINE = 'include = ["spine.toml"]\n\n' + TOML
START = "http://127.0.0.1:47117/start?key=k"
LOGO = ('<picture><source srcset="/static/spine-logo.svg" media="(prefers-color-scheme: dark)">'
        '<img class="app-logo" src="/static/spine-day.svg" alt=""></picture>')
# The fake spine-app is a script with a shebang line, which Windows does not run.
fake_program = pytest.mark.skipif(sys.platform == "win32", reason="the fake spine-app needs a shebang line")


def fake_spine_app(tmp_path, monkeypatch, *, prints="", code=0):
    """A spine-app that writes its arguments to args.txt, prints `prints` and ends with `code`; find_spine_app finds
    it. The path of args.txt."""
    args = tmp_path / "args.txt"
    exe = tmp_path / "spine-app"
    exe.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        f"open({str(args)!r}, 'w', encoding='utf-8').write('\\n'.join(sys.argv[1:]))\n"
        f"print({prints!r})\n"
        f"sys.exit({code})\n",
        encoding="utf-8",
    )
    exe.chmod(0o755)
    monkeypatch.setattr(spine, "find_spine_app", lambda: exe)
    return args


async def _spine(make_web, login, **kwargs):
    state, client = await make_web(toml=WITH_SPINE, files={"spine.toml": SPINE})
    await login(client, state)
    return state, await client.get("/spine", **kwargs)


async def test_nav_shows_spine_only_with_spine_include(make_web, login):
    state, client = await make_web(toml=WITH_SPINE, files={"spine.toml": SPINE})
    await login(client, state)
    page = (await client.get("/sources")).text
    assert '<a href="/spine" target="_blank" rel="noreferrer"' in page
    # Spine's logo (copies of its day icon and night logo) instead of a line icon; alt="", the label names it
    link = re.search(r'<a href="/spine"[^>]*>(.*?)</a>', page, re.DOTALL).group(1)
    assert link == f'{LOGO}<span class="label">Spine ↗</span>'

    state, client = await make_web()
    await login(client, state)
    assert 'href="/spine"' not in (await client.get("/sources")).text


async def test_nav_names_spine_in_its_title_when_folded(make_web, login, post):
    state, client = await make_web(toml=WITH_SPINE, files={"spine.toml": SPINE})
    await login(client, state)
    await post(client, "/sidebar", {"folded": "1", "next": "/sources"})
    page = (await client.get("/sources")).text
    assert f'<a href="/spine" target="_blank" rel="noreferrer" title="Spine ↗">{LOGO}' in page


@fake_program
async def test_spine_redirects_to_running_app(make_web, login, tmp_path, monkeypatch):
    args = fake_spine_app(tmp_path, monkeypatch, prints=START)
    _, response = await _spine(make_web, login)
    assert response.status_code == 303
    assert response.headers["location"] == START
    assert args.read_text(encoding="utf-8").splitlines() == ["--url", "--config", str(tmp_path / "spine.toml")]


@fake_program
async def test_spine_not_running_page(make_web, login, tmp_path, monkeypatch):
    fake_spine_app(tmp_path, monkeypatch, code=1)
    _, response = await _spine(make_web, login, headers={"Accept-Language": "de"})
    assert response.status_code == 200
    assert "Spine läuft nicht" in response.text

    _, response = await _spine(make_web, login, headers={"Accept-Language": "en"})
    assert response.status_code == 200
    assert "Spine is not running" in response.text


async def test_spine_not_installed_page(make_web, login, monkeypatch):
    monkeypatch.setattr(spine, "find_spine_app", lambda: None)
    _, response = await _spine(make_web, login, headers={"Accept-Language": "de"})
    assert response.status_code == 200
    assert "Spine ist nicht installiert" in response.text


@fake_program
async def test_spine_refuses_foreign_url(make_web, login, tmp_path, monkeypatch):
    fake_spine_app(tmp_path, monkeypatch, prints="https://example.org/")
    _, response = await _spine(make_web, login, headers={"Accept-Language": "en"})
    assert response.status_code == 200
    assert "location" not in response.headers
    assert "Spine is not running" in response.text
    assert "example.org" not in response.text


@fake_program
async def test_spine_without_include_404(make_web, login, tmp_path, monkeypatch):
    args = fake_spine_app(tmp_path, monkeypatch, prints=START)
    state, client = await make_web()
    await login(client, state)
    assert (await client.get("/spine")).status_code == 404
    assert not args.exists()


def test_find_spine_app_prefers_own_folder(tmp_path, monkeypatch):
    name = "spine-app.exe" if sys.platform == "win32" else "spine-app"
    (tmp_path / name).write_text("", encoding="utf-8")
    monkeypatch.setenv("PATH", "")
    assert spine.find_spine_app(str(tmp_path / "thalamus")) == tmp_path / name
    assert spine.find_spine_app(str(tmp_path / "elsewhere" / "thalamus")) is None


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:@evil.example/",
        "http://127.0.0.1:47117@evil.example/",
        "http://user:pw@127.0.0.1:47117/",
        "https://127.0.0.1:47117/",
        "http://127.0.0.1/start",
        "http://127.0.0.1:99999/",
        "http://127.0.0.1:47117/start\nhttp://evil.example/",
        "http://127.0.0.1:47117/st art",
        "http://localhost:47117/",
    ],
)
def test_local_url_refuses(url):
    assert not companion.local_url(url)


def test_local_url_takes_the_start_url():
    assert companion.local_url(START)


@fake_program
async def test_spine_refuses_userinfo_trick(make_web, login, tmp_path, monkeypatch):
    fake_spine_app(tmp_path, monkeypatch, prints="http://127.0.0.1:@evil.example/")
    _, response = await _spine(make_web, login)
    assert response.status_code == 200 and "location" not in response.headers


def starting_spine_app(tmp_path, *, output="", answers=True, code=0, sleep=0.0):
    """A spine-app for spine.start: each call appends its arguments to calls.txt; `--url` prints START (exit 0) once a
    start has answered, else ends with 1; a start prints `output`, then, with `answers`, lets `--url` answer, sleeps
    `sleep` seconds and ends with `code`. The program and calls.txt."""
    calls = tmp_path / "calls.txt"
    marker = tmp_path / "answers"
    exe = tmp_path / "spine-app"
    exe.write_text(
        f"#!{sys.executable}\n"
        "import pathlib, sys, time\n"
        f"calls, marker = pathlib.Path({str(calls)!r}), pathlib.Path({str(marker)!r})\n"
        "with calls.open('a', encoding='utf-8') as handle:\n"
        "    handle.write(' '.join(sys.argv[1:]) + '\\n')\n"
        "if '--url' in sys.argv:\n"
        f"    print({START!r}) if marker.exists() else None\n"
        "    sys.exit(0 if marker.exists() else 1)\n"
        f"print({output!r}) if {output!r} else None\n"
        "sys.stdout.flush()\n"
        f"marker.write_text('x') if {answers!r} else None\n"
        f"time.sleep({sleep!r})\n"
        f"sys.exit({code!r})\n",
        encoding="utf-8",
    )
    exe.chmod(0o755)
    return exe, calls


@fake_program
def test_start_waits_until_spine_answers(tmp_path):
    exe, calls = starting_spine_app(tmp_path)
    config = tmp_path / "spine.toml"
    log = tmp_path / "logs" / spine.LOG_NAME
    assert spine.start(exe, config, log) is None
    # the start once; the --url calls of the wait may come before or after its line
    assert calls.read_text(encoding="utf-8").splitlines().count(f"--config {config} --no-browser") == 1
    assert "--quit" not in calls.read_text(encoding="utf-8")


@fake_program
def test_start_gives_up_with_log_tail(tmp_path):
    exe, _ = starting_spine_app(tmp_path, output="boom", answers=False, code=1)
    log = tmp_path / "logs" / spine.LOG_NAME
    assert spine.start(exe, tmp_path / "spine.toml", log) == "boom"  # it ended without answering: at once
    exe, _ = starting_spine_app(tmp_path, answers=False, sleep=3.0)
    log.write_text("", encoding="utf-8")
    assert spine.start(exe, tmp_path / "spine.toml", log, timeout=0.5) == ""  # silent and no answer within the time


@fake_program
def test_start_appends_to_spine_log(tmp_path):
    log = tmp_path / "logs" / spine.LOG_NAME
    exe, _ = starting_spine_app(tmp_path, output="first", answers=False, code=1)
    assert spine.start(exe, tmp_path / "spine.toml", log) == "first"
    exe, _ = starting_spine_app(tmp_path, output="second", answers=False, code=1)
    assert spine.start(exe, tmp_path / "spine.toml", log) == "second"  # this start's lines only
    assert log.read_text(encoding="utf-8").splitlines() == ["first", "second"]


def test_start_tail_is_at_most_tail_lines(tmp_path):
    log = tmp_path / spine.LOG_NAME
    log.write_text("old\n", encoding="utf-8")
    offset = log.stat().st_size
    log.write_text("old\n" + "".join(f"line {n}\n" for n in range(30)), encoding="utf-8")
    assert spine.tail(log, offset).splitlines() == [f"line {n}" for n in range(30 - spine.TAIL_LINES, 30)]


def test_start_that_cannot_run_says_why(tmp_path):
    missing = tmp_path / "nowhere" / "spine-app"
    reason = spine.start(missing, tmp_path / "spine.toml", tmp_path / "logs" / spine.LOG_NAME)
    assert reason and reason.startswith("cannot start spine-app")


def test_no_quit_anywhere():
    # Thalamus opens and starts Spine, never stops it: Spine is the base (plan 21).
    from thalamus.interfaces.web import overview

    for module in (spine, overview):
        assert "--quit" not in Path(module.__file__).read_text(encoding="utf-8")
