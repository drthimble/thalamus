"""Wiki fixtures: a real git remote (bare repo plus working clone), driven by isolated git."""

import subprocess
from pathlib import Path

import pytest

from knowledge_proxy.sources.wiki.repo import GIT_BASE_ARGS, git_env

IDENTITY = ("-c", "user.name=Test", "-c", "user.email=test@example.invalid")

PAGES = {
    "README.md": "# Facts\n\n> Last updated: 2026-01-01\n\n**Purpose:** Index.\n\n- [Ports](homelab/ports.md)\n",
    "homelab/ports.md": (
        "# Ports used on the Mini\n\n> Last updated: 2026-09-01\n\n**Purpose:** Port registry.\n\n"
        "## Assigned Ports\n- **30008**: TEI embed\n- **30009**: TEI rerank\n"
    ),
    "homelab/network.md": "# Network\n\n## Reverse proxy\nnginx terminates TLS for all services.\n",
    "garden/apfelbaum-goldparmäne.md": (
        "# Apfelbaum Goldparmäne\n\n> Last updated: 2026-06-03\n\n"
        "## Facts\n- **Lage**: sonnig\n\n## Schnitt\nApfelbaum schneiden im späten Winter.\n"
    ),
    "garden/lavendel.md": (
        "---\ntype: plant\nupdated: 2026-06-03\ntags: [garten, staude]\nowner: tc\n---\n# Lavendel\n\n"
        "**Purpose:** Pflege.\n\n## Facts\n- **Lage**: sonnig\n- **Boden**: mager\n"
    ),
    "kitchen/weizensauerteig.md": (
        "# Weizensauerteig\n\n## Zutaten:\n- 100 g Mehl\n\n## Zubereitung:\nSauerteig ansetzen.\n"
    ),
    "drafts/idea.md": (
        "---\ntype: fact\nupdated: 2026-10-01\nstatus: draft\n---\n# Idea\n\n## Notes\nHalf-finished thought.\n"
    ),
    "_template.md": "# Template\n\n## Facts\n- **Key**: Value\n",
    "old-name.md": "# Renamed page\n\n## Body\nThis page moves.\n",
}


class Remote:
    """`url` is a bare repo; `work` is a clone used to change it."""

    def __init__(self, tmp_path: Path):
        self.bare = tmp_path / "remote.git"
        self.work = tmp_path / "work"
        self.url = self.bare.as_uri()
        self.outside = tmp_path / "outside-secret.md"
        self._env = git_env(tmp_path / "test-home")

    def git(self, *args: str, cwd: Path | None = None) -> str:
        result = subprocess.run(
            ["git", *GIT_BASE_ARGS, *IDENTITY, *args],
            cwd=cwd or self.work,
            env=self._env,
            check=True,
            capture_output=True,
        )
        return result.stdout.decode()

    def commit(self, message: str, files: dict[str, str] | None = None) -> str:
        for path, text in (files or {}).items():
            target = self.work / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "--quiet", "-m", message)
        self.git("push", "--quiet", "origin", "main")
        return self.git("rev-parse", "HEAD").strip()

    def rename(self, old: str, new: str) -> str:
        (self.work / new).parent.mkdir(parents=True, exist_ok=True)
        self.git("mv", old, new)
        self.git("commit", "--quiet", "-m", f"move {old}")
        self.git("push", "--quiet", "origin", "main")
        return self.git("rev-parse", "HEAD").strip()


@pytest.fixture
def remote(tmp_path) -> Remote:
    """Two commits: all PAGES plus a symlink leaving the repo, then old-name.md -> kitchen/new-name.md."""
    r = Remote(tmp_path)
    r.git("init", "--quiet", "--bare", "-b", "main", str(r.bare), cwd=tmp_path)
    r.git("init", "--quiet", "-b", "main", str(r.work), cwd=tmp_path)
    r.git("remote", "add", "origin", r.url)
    r.outside.write_text("# Secret\n\n## Data\noutside the repo\n", encoding="utf-8")
    (r.work / "escape.md").symlink_to(r.outside)
    r.commit("initial pages", PAGES)
    r.rename("old-name.md", "kitchen/new-name.md")
    return r
