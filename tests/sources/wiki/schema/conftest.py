import subprocess
from pathlib import Path

import pytest

from knowledge_proxy.sources.wiki.repo import git_env

SCHEMA = """
base = 1
ignore = ["skill/**", "_*.md"]
max_age_days = 365

[frontmatter]
type = "object"
required = ["type", "updated"]
additionalProperties = false
[frontmatter.properties]
type = { enum = ["fact", "plant"] }
updated = { type = "string", format = "date" }
status = { enum = ["draft", "stable"] }

[types.fact]
paths = ["**"]

[types.plant]
paths = ["garden/**"]
sections = ["Facts"]
keys = ["Lage"]
"""


def fm(type_="fact", updated="2026-06-03"):
    return f"---\ntype: {type_}\nupdated: {updated}\n---\n"


PAGES = {
    "wiki-schema.toml": SCHEMA,
    "README.md": "# Wiki\n\n- [Ports](homelab/ports.md)\n- [Garden](garden/README.md)\n",
    "garden/README.md": "# Garden\n\n- [Lavendel](lavendel.md)\n",
    "garden/lavendel.md": fm("plant") + "# Lavendel\n\n## Facts\n- **Lage**: sonnig\n",
    "homelab/ports.md": fm() + "# Ports\n\nSee [host](host.md).\n",
    "homelab/host.md": fm() + "# Host\n\nTODO\n",
    "skill/SKILL.md": "no title, [broken](nope.md), [host](../homelab/host.md)\n",
    "_template.md": "# <Title>\n",
}


class Wiki:
    """A wiki working tree in tmp_path with real git (isolated config, fixed identity)."""

    def __init__(self, root: Path, home: Path):
        self.root, self.home = root, home

    def git(self, *args: str) -> str:
        cmd = ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-C", str(self.root), *args]
        return subprocess.run(cmd, env=git_env(self.home), check=True, capture_output=True, text=True).stdout.strip()

    def write(self, files: dict[str, str]) -> None:
        for path, text in files.items():
            file = self.root / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text, encoding="utf-8")

    def commit(self, message: str = "change") -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")


@pytest.fixture
def wiki(tmp_path):
    (tmp_path / "home").mkdir()
    (tmp_path / "wiki").mkdir()
    w = Wiki(tmp_path / "wiki", tmp_path / "home")
    w.git("init", "-q", "-b", "main")
    w.write(PAGES)
    return w
