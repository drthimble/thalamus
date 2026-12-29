"""Docs guard: no V1 (or later replaced) terms in the docs, the README names every command of the CLI, and the entry in
the MCP registry (server.json) fits the package."""

import json
import re
import tomllib
from pathlib import Path

import pytest

from thalamus.app.names import MINIMAL_CONFIG
from thalamus.cli import main

ROOT = Path(__file__).parents[1]
DOCS = [
    ROOT / "README.md",
    *sorted((ROOT / "docs").glob("*.md")),  # not docs/superpowers/: specs, plans and reviews are history
    *sorted((ROOT / "docs" / "experimental").glob("*.md")),
    ROOT / "thalamus.toml.example",
    *sorted((ROOT / "src" / "thalamus" / "sources").glob("*/README.md")),
]
V1 = {  # pattern -> what replaced it
    r'\btype\s*=\s*"(wiki|hindsight|lightrag|forgejo)"': "a connection key (wiki/hindsight/lightrag = <name>)",
    # Exempt: "not the token's scope" (README, wiki README) means a Forgejo token's own scope, not a V1 scope;
    # "<scope>" is a part of Spine's fact line (wiki README).
    r"(?<!token's )(?<!<)\bscopes?\b": "read/write rights",
    r"(?<![\w<])[a-z_<>]+:(read|write)\b": "read/write rights",
    # Only the V1 config forms: the forge's internal field api_url (forge.py) may be described.
    r"\bapi_url\s*=": "web_url + forge",
    r"\bforge\s*=\s*\{": "web_url + forge",
    r"\bkp (serve|app|smoke|token|upstream|validate)\b": "thal <command>",
    r"(?<![\w-])thalamus (serve|app|smoke|token|upstream|validate)\b": "thal <command>",  # the older name still runs
    r"\bKP_[A-Z_]+": "THALAMUS_* or your own variable name",
    r"\bkp-[a-z]+": "thalamus-… (volume, smoke dir, sync marker)",
    r"knowledge[-_]proxy(?!-design\.md)": "thalamus",  # the V1 spec's file name stays a valid reference
    r"\brepo_url\s*=": "web_url (cloned as web_url + .git)",  # plan 20: one wiki address
    r"@included": "@all or chosen sources",  # plan 20, task 7
}


@pytest.fixture
def commands(capsys) -> list[str]:
    """The subcommands of the thal parser, read from its --help (the parser is built inside main)."""
    with pytest.raises(SystemExit):
        main(["--help"])
    group = re.search(r"\{([a-z,_-]+)\}", capsys.readouterr().out)
    assert group, "no {command,...} group in thal --help"
    return group.group(1).split(",")


@pytest.mark.parametrize("path", DOCS, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_v1_terms(path):
    text = path.read_text(encoding="utf-8")
    found = [f"{m.group(0)!r} -> {hint}" for pat, hint in V1.items() for m in re.finditer(pat, text, re.MULTILINE)]
    assert not found, "V1 terms in " + str(path.relative_to(ROOT)) + ":\n  " + "\n  ".join(found)


def test_readme_names_every_command(commands):
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert commands  # app, serve, smoke, token, upstream, validate
    missing = [command for command in commands if f"thal {command}" not in readme]
    assert not missing, "README.md does not name: " + ", ".join(f"thal {c}" for c in missing)



def test_registry_entry_fits_the_package(commands):
    """The registry reads the entry only once the release is on PyPI, and the marker from that release's README: a
    mistake would cost another release."""
    entry = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    [package] = entry["packages"]
    assert f"<!-- mcp-name: {entry['name']} -->" in (ROOT / "README.md").read_text(encoding="utf-8")
    assert len(entry["description"]) <= 100  # the registry's limit
    assert package["identifier"] == project["name"]
    versions = {entry["version"], package["version"]}
    assert versions == {project["version"]}, "raise the version in server.json with the one in pyproject.toml"
    assert package["runtimeHint"] == "uvx" and project["name"] in project["scripts"]  # uvx runs the package's name
    [argument] = package["packageArguments"]
    assert argument["value"] in commands
    port = tomllib.loads(MINIMAL_CONFIG)["server"]["port"]
    assert package["transport"]["url"] == f"http://127.0.0.1:{port}/mcp"
