"""The snippets that connect a client with a new token: Claude Code's command (PowerShell on Windows), Claude Desktop's
block for claude_desktop_config.json (through mcp-remote), and the address and header for any other client."""

import json

import pytest

from thalamus.interfaces.web.i18n import catalog
from thalamus.interfaces.web.snippets import DEFAULT_WAIT, KINDS, hermes_env_name, snippets


def test_claude_code_snippet_posix():
    (s,) = snippets("claude_code", name="thalamus", port=8700, token="T", platform="darwin")
    assert s.text == (
        'claude mcp add-json thalamus \'{"type":"http","url":"http://127.0.0.1:8700/mcp",'
        '"headers":{"Authorization":"Bearer T"},"timeout":600000}\''
    )


def test_claude_code_snippet_quotes_an_odd_server_name():
    (s,) = snippets("claude_code", name="my proxy", port=8700, token="T", platform="linux")
    assert s.text.startswith("claude mcp add-json 'my proxy' '{")


def test_claude_code_snippet_windows():
    (s,) = snippets("claude_code", name="thalamus", port=8700, token="T", platform="win32")
    assert s.text == (
        'claude mcp add --transport http thalamus http://127.0.0.1:8700/mcp --header "Authorization: Bearer T"'
    )
    assert "tokens.notes.default_timeout" in s.notes


def test_desktop_snippet():
    (s,) = snippets("claude_desktop", name="thalamus", port=8700, token="T", platform="darwin")
    assert s.text.startswith('{\n  "mcpServers": {')  # indented by two spaces
    server = json.loads(s.text)["mcpServers"]["thalamus"]
    assert server["command"] == "npx"
    assert server["args"] == [
        "-y",  # npx must not ask: Claude Desktop has no terminal
        "mcp-remote",
        "http://127.0.0.1:8700/mcp",
        "--allow-http",
        "--header",
        "Authorization:${THALAMUS_AUTH}",
    ]
    assert server["env"] == {"THALAMUS_AUTH": "Bearer T"}
    assert s.notes[0] == "tokens.notes.desktop_path_macos"
    assert {"tokens.notes.desktop_quit", "tokens.notes.desktop_node"} <= set(s.notes)


@pytest.mark.parametrize(
    ("platform", "note"),
    [("darwin", "macos"), ("win32", "windows"), ("linux", "other")],
)
def test_desktop_path_per_system(platform, note):
    (s,) = snippets("claude_desktop", name="thalamus", port=8700, token="T", platform=platform)
    assert s.notes[0] == f"tokens.notes.desktop_path_{note}"


def test_other_snippet():
    (s,) = snippets("other", name="thalamus", port=9000, token="T")
    assert s.text == "URL: http://127.0.0.1:9000/mcp\nAuthorization: Bearer T"


def test_unknown_kind():
    with pytest.raises(ValueError):
        snippets("nope", name="thalamus", port=8700, token="T")


def test_defaults_and_texts():
    assert DEFAULT_WAIT == {"claude_code": None, "claude_desktop": 40.0, "hermes": None, "other": None}
    assert set(KINDS) == set(DEFAULT_WAIT)
    texts = catalog("en").texts
    for kind in KINDS:
        for platform in ("darwin", "win32", "linux"):
            for s in snippets(kind, name="thalamus", port=8700, token="T", platform=platform):
                assert s.label in texts and all(note in texts for note in s.notes)


def test_hermes_snippet_block_and_env():
    config, env = snippets("hermes", name="thalamus", port=8700, token="tok")
    assert config.text == (
        "mcp_servers:\n  thalamus:\n    url: http://127.0.0.1:8700/mcp\n    headers:\n"
        "      Authorization: Bearer ${MCP_THALAMUS_API_KEY}\n    timeout: 300\n"
        "    connect_timeout: 30\n    enabled: true"
    )
    assert env.text == "MCP_THALAMUS_API_KEY=tok" and "tok" not in config.text
    assert config.notes == ("tokens.notes.hermes_config", "tokens.notes.hermes_reload", "tokens.notes.hermes_container")
    assert env.notes == ("tokens.notes.hermes_env",)


def test_hermes_snippet_quotes_an_odd_server_name():
    config, _ = snippets("hermes", name="my proxy", port=8700, token="tok")
    assert '  "my proxy":\n' in config.text and "${MCP_MY_PROXY_API_KEY}" in config.text


@pytest.mark.parametrize("name", ["true", "No", "null", "on", "123", "1e3", "-1"])
def test_hermes_snippet_quotes_a_name_yaml_reads_as_no_string(name):
    config, _ = snippets("hermes", name=name, port=8700, token="tok")
    assert f'  "{name}":\n' in config.text


def test_hermes_env_name():
    assert hermes_env_name("thalamus") == "MCP_THALAMUS_API_KEY"
    assert hermes_env_name("my-memory") == "MCP_MY_MEMORY_API_KEY"


def test_kinds_and_default_waits():
    assert KINDS == ("claude_code", "claude_desktop", "hermes", "other")
    assert DEFAULT_WAIT["hermes"] is None


@pytest.mark.parametrize("kind", KINDS)
def test_everywhere_adds_the_note_on_another_computer(kind):
    first, *_ = snippets(kind, name="thalamus", port=8700, token="T", platform="darwin", everywhere=True)
    assert first.notes[-1] == "tokens.notes.other_computer"
    assert "http://127.0.0.1:8700/mcp" in first.text
    plain, *_ = snippets(kind, name="thalamus", port=8700, token="T", platform="darwin")
    assert "tokens.notes.other_computer" not in plain.notes


@pytest.mark.parametrize("kind", KINDS)
def test_public_host_takes_the_place_of_127_0_0_1_and_drops_the_note(kind):
    shown = snippets(kind, name="thalamus", port=8700, token="T", platform="darwin", everywhere=True, host="myhost.local")
    assert "http://myhost.local:8700/mcp" in shown[0].text and "127.0.0.1" not in shown[0].text
    assert "tokens.notes.other_computer" not in shown[0].notes
