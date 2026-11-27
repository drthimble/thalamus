"""The sidebar's item "Spine": shown only with an included spine.toml; GET /spine asks `spine-app --url --config
<spine.toml>` and redirects to the running Spine app's start URL, or shows why it cannot (not installed, not
running). A fake spine-app (a script in tmp_path) stands in for Spine."""

import re
import sys

import pytest

from thalamus.interfaces.web import spine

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
LOGO = '<img class="app-logo" src="/static/spine-favicon.svg" alt="">'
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
    # Spine's logo (the copy of its favicon, day or night itself) instead of a line icon; alt="", the label names it
    link = re.search(r'<a href="/spine"[^>]*>(.*?)</a>', page, re.S).group(1)
    assert link == f'{LOGO}<span class="label">Spine</span>'

    state, client = await make_web()
    await login(client, state)
    assert 'href="/spine"' not in (await client.get("/sources")).text


async def test_nav_names_spine_in_its_title_when_folded(make_web, login, post):
    state, client = await make_web(toml=WITH_SPINE, files={"spine.toml": SPINE})
    await login(client, state)
    await post(client, "/sidebar", {"folded": "1", "next": "/sources"})
    page = (await client.get("/sources")).text
    assert f'<a href="/spine" target="_blank" rel="noreferrer" title="Spine">{LOGO}' in page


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
    assert not spine.local_url(url)


def test_local_url_takes_the_start_url():
    assert spine.local_url(START)


@fake_program
async def test_spine_refuses_userinfo_trick(make_web, login, tmp_path, monkeypatch):
    fake_spine_app(tmp_path, monkeypatch, prints="http://127.0.0.1:@evil.example/")
    _, response = await _spine(make_web, login)
    assert response.status_code == 200 and "location" not in response.headers
