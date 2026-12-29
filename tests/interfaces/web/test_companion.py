"""The link to Colliculus (web.companion): only while its switch is on in the included spine.toml;
the row on the overview and the page of the link say whether it runs. A script in tmp_path stands in
for its program."""

import re
import sys
from pathlib import Path

import pytest

from thalamus.interfaces.web import companion

TOML = """\
include = ["spine.toml"]

[server]
port = 8700
"""
SPINE = '[wikis.team]\nweb_url = "https://g.x/a/team"\nforge = "forgejo"\n'
OWN = "colliculus"
TITLE = "Colliculus"
START = "http://127.0.0.1:47118/start?key=k"
ON = "[app]\ncolliculus = true\n"
# The fake program is a script with a shebang line, which Windows does not run.
fake_program = pytest.mark.skipif(sys.platform == "win32", reason="the fake needs a shebang line")


@pytest.fixture
def site(make_web, login):
    """`await site(app)`: a client, logged in, of an app whose spine.toml has the text `app`."""

    async def start(app):
        state, client = await make_web(toml=TOML, files={"spine.toml": SPINE + app})
        await login(client, state)
        return client

    return start


def fake(tmp_path, monkeypatch, *, prints="", code=0):
    """The companion's program: it writes its arguments to args.txt, prints `prints` and ends with
    `code`. The path of args.txt."""
    args, exe = tmp_path / "args.txt", tmp_path / companion.COMPANION.command
    exe.write_text(
        f"#!{sys.executable}\nimport sys\n"
        f"open({str(args)!r}, 'w', encoding='utf-8').write(' '.join(sys.argv[1:]))\n"
        f"print({prints!r})\nsys.exit({code})\n",
        encoding="utf-8",
    )
    exe.chmod(0o755)
    monkeypatch.setattr(companion, "find_program", lambda command: exe)
    return args


@pytest.mark.parametrize(
    "text, on",
    [
        (ON, True),
        (f"[app]\n{OWN} = false\n", False),
        (f'[app]\n{OWN} = "yes"\n', False),
        ("[app]\nport = 47117\n", False),
        ("app = 1\n", False),
        ("", False),
        ("[app\n", False),
    ],
)
def test_the_switch_in_spine_toml(tmp_path, text, on):
    path = tmp_path / "spine.toml"
    path.write_text(text, encoding="utf-8")
    assert companion.switched_on(path) is on


def test_without_a_readable_file_the_switch_is_off(tmp_path):
    assert not companion.switched_on(None)
    assert not companion.switched_on(tmp_path / "missing.toml")
    (tmp_path / "spine.toml").write_bytes(b"\xff")
    assert not companion.switched_on(tmp_path / "spine.toml")


async def test_links_only_while_the_switch_is_on(site, monkeypatch):
    asked = []
    monkeypatch.setattr(companion, "ask_url", asked.append)
    client = await site("")
    text = (await client.get("/overview")).text
    assert f'href="/{OWN}"' not in text and f'"/overview/{OWN}"' not in text
    for path in (f"/{OWN}", f"/overview/{OWN}"):
        assert (await client.get(path)).status_code == 404
    client = await site(ON)
    text = (await client.get("/overview")).text
    group = re.search(r'<div class="apps" role="group"[^>]*>(.*?)</div>', text, re.DOTALL).group(1)
    assert re.findall(r'href="([^"]*)"', group) == ["/spine", f"/{OWN}"]
    assert f'<span class="label">{TITLE} ↗</span>' in group
    assert f'hx-get="/overview/{OWN}" hx-trigger="load" hx-swap="outerHTML"' in text
    assert not asked  # no page waits for the companion
    for name in ("day", "logo"):
        assert (await client.get(f"/static/{OWN}-{name}.svg")).status_code == 200


@fake_program
async def test_the_link_leads_to_the_running_app(site, tmp_path, monkeypatch):
    args = fake(tmp_path, monkeypatch, prints=START)
    response = await (await site(ON)).get(f"/{OWN}")
    assert response.status_code == 303 and response.headers["location"] == START
    assert args.read_text(encoding="utf-8") == "app --url"


@fake_program
@pytest.mark.parametrize("prints, code", [("", 1), ("https://example.org/", 0), (START, 2)])
async def test_the_link_says_that_it_does_not_run(site, tmp_path, monkeypatch, prints, code):
    fake(tmp_path, monkeypatch, prints=prints, code=code)
    client = await site(ON)
    response = await client.get(f"/{OWN}", headers={"Accept-Language": "en"})
    assert response.status_code == 200 and "example.org" not in response.text
    assert f"{TITLE} is not running or does not answer. You start it in Spine." in response.text


async def test_the_row_in_each_state(site, monkeypatch):
    client = await site(ON)

    async def row(lang="de"):
        text = (await client.get(f"/overview/{OWN}", headers={"Accept-Language": lang})).text
        assert "<button" not in text and "key=k" not in text  # Spine starts and stops it
        return re.search(r'data-state="(\w+)"', text).group(1), text

    monkeypatch.setattr(companion, "find_program", lambda command: None)
    state, text = await row()
    assert state == "not_installed" and f"{TITLE} ist nicht installiert." in text
    monkeypatch.setattr(companion, "find_program", lambda command: Path("/bin/x"))
    monkeypatch.setattr(companion, "ask_url", lambda argv: None)
    state, text = await row()
    assert state == "not_running" and "Starten kannst du es in Spine." in text and "<a " not in text
    monkeypatch.setattr(companion, "ask_url", lambda argv: START)
    state, text = await row()
    assert state == "running" and f"{TITLE} läuft." in text
    assert f'href="/{OWN}" target="_blank" rel="noreferrer">Öffnen ↗</a>' in text
