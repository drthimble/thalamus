"""Docs guard: no V1 terms in the docs, and the README names every command of the CLI."""

import re
from pathlib import Path

import pytest

from thalamus.cli import main

ROOT = Path(__file__).parents[1]
DOCS = [
    ROOT / "README.md",
    ROOT / "docs" / "extending.md",
    ROOT / "config.example.toml",
    *sorted((ROOT / "src" / "thalamus" / "sources").glob("*/README.md")),
]
V1 = {  # pattern -> what replaced it
    r'\btype\s*=\s*"(wiki|hindsight|lightrag|forgejo)"': "a connection key (wiki/hindsight/lightrag = <name>)",
    # Exempt: "not the token's scope" (README, wiki README) means a Forgejo token's own scope, not a V1 scope.
    r"(?<!token's )\bscopes?\b": "read/write rights",
    r"(?<![\w<])[a-z_<>]+:(read|write)\b": "read/write rights",
    # Only the V1 config forms: the forge's internal field api_url (forge.py) may be described.
    r"\bapi_url\s*=": "web_url + forge",
    r"\bforge\s*=\s*\{": "web_url + forge",
    r"\bkp (serve|app|smoke|token|upstream|validate)\b": "thalamus <command>",
    r"\bKP_[A-Z_]+": "THALAMUS_* or your own variable name",
    r"\bkp-(?!synced\b)[a-z]+": "thalamus-… (volume, smoke dir)",  # .git/kp-synced stays: an interior name
    r"knowledge[-_]proxy(?!-design\.md)": "thalamus",  # the V1 spec's file name stays a valid reference
    r"\brepo_url\s*=": "web_url (cloned as web_url + .git)",  # plan 20: one wiki address
}
GONE = {r"@included": "@all or chosen sources"}  # plan 20, task 7


@pytest.fixture
def commands(capsys) -> list[str]:
    """The subcommands of the thalamus parser, read from its --help (the parser is built inside main)."""
    with pytest.raises(SystemExit):
        main(["--help"])
    group = re.search(r"\{([a-z,_-]+)\}", capsys.readouterr().out)
    assert group, "no {command,...} group in thalamus --help"
    return group.group(1).split(",")


@pytest.mark.parametrize("path", DOCS, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_v1_terms(path):
    text = path.read_text(encoding="utf-8")
    found = [f"{m.group(0)!r} -> {hint}" for pat, hint in V1.items() for m in re.finditer(pat, text, re.MULTILINE)]
    assert not found, "V1 terms in " + str(path.relative_to(ROOT)) + ":\n  " + "\n  ".join(found)


def test_readme_names_every_command(commands):
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert commands  # app, serve, smoke, token, upstream, validate
    missing = [command for command in commands if f"thalamus {command}" not in readme]
    assert not missing, "README.md does not name: " + ", ".join(f"thalamus {c}" for c in missing)


@pytest.mark.xfail(strict=True, reason="plan 20 task 7 removes @included")
def test_no_included_set_in_docs():
    found = [f"{path.relative_to(ROOT)}: {pat} -> {hint}" for path in DOCS for pat, hint in GONE.items()
             if re.search(pat, path.read_text(encoding="utf-8"))]
    assert not found, "\n".join(found)
