"""Wiki fixtures: a real git remote and a fake TEI embed server plus llama.cpp reranker (httpx2.MockTransport)."""

import asyncio
import json
import math
import shutil
import subprocess
import time
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

import httpx2
import pytest

from knowledge_proxy.core.semantic import SemanticConfig, TeiClient
from knowledge_proxy.sources.wiki.index import SectionIndex
from knowledge_proxy.sources.wiki.page import parse_page
from knowledge_proxy.sources.wiki.repo import GIT_BASE_ARGS, git_env
from knowledge_proxy.sources.wiki.semantic import EmbeddingCache, Semantic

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

    def git(self, *args: str, cwd: Path | None = None, when: str | None = None) -> str:
        """`when` (ISO time) becomes the author and committer date of a commit this call makes."""
        env = self._env if when is None else {**self._env, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}
        result = subprocess.run(
            ["git", *GIT_BASE_ARGS, *IDENTITY, *args],
            cwd=cwd or self.work,
            env=env,
            check=True,
            capture_output=True,
        )
        return result.stdout.decode()

    def write(self, files: dict[str, str]) -> None:
        """Write `files` (path -> text) into the work clone, without committing."""
        for path, text in files.items():
            target = self.work / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")

    def commit(
        self, message: str, files: dict[str, str] | None = None, when: str | None = None, delete: Iterable[str] = ()
    ) -> str:
        self.write(files or {})
        for path in delete:
            self.git("rm", "--quiet", "--", path)
        self.git("add", "-A")
        self.git("commit", "--quiet", "-m", message, when=when)
        self.git("push", "--quiet", "origin", "main")
        return self.git("rev-parse", "HEAD").strip()

    def rename(self, old: str, new: str, when: str | None = None, message: str | None = None) -> str:
        (self.work / new).parent.mkdir(parents=True, exist_ok=True)
        self.git("mv", old, new)
        self.git("commit", "--quiet", "-m", message or f"move {old}", when=when)
        self.git("push", "--quiet", "origin", "main")
        return self.git("rev-parse", "HEAD").strip()

    def merge(self, branch: str, message: str, when: str) -> str:
        """A merge commit of `branch` into main (`--no-ff`, like a merged pull request), pushed."""
        self.git("checkout", "--quiet", "main")
        self.git("merge", "--quiet", "--no-ff", branch, "-m", message, when=when)
        self.git("push", "--quiet", "origin", "main")
        return self.git("rev-parse", "HEAD").strip()


def _new_remote(root: Path) -> Remote:
    """An empty bare repo plus a work clone of it, both below root."""
    r = Remote(root)
    r.git("init", "--quiet", "--bare", "-b", "main", str(r.bare), cwd=root)
    r.git("init", "--quiet", "-b", "main", str(r.work), cwd=root)
    r.git("remote", "add", "origin", r.url)
    r.outside.write_text("# Secret\n\n## Data\noutside the repo\n", encoding="utf-8")
    return r


def _copy_remote(template: Path, tmp_path: Path) -> Remote:
    """A private copy of a template, so a test may commit, rename or break it freely."""
    shutil.copytree(template / "remote.git", tmp_path / "remote.git", symlinks=True)
    shutil.copytree(template / "work", tmp_path / "work", symlinks=True)
    shutil.copy2(template / "outside-secret.md", tmp_path / "outside-secret.md")
    r = Remote(tmp_path)
    r.git("remote", "set-url", "origin", r.url)  # the clone still points at the template's bare repo
    return r


def _copy_with_ids(template: Path, tmp_path: Path) -> Remote:
    """`_copy_remote` of a template that keeps its commit ids in `ids.json`, as `ids`."""
    r = _copy_remote(template, tmp_path)
    r.ids = json.loads((template / "ids.json").read_text(encoding="utf-8"))
    return r


@pytest.fixture(scope="module")
def _remote_template(tmp_path_factory) -> Path:
    """Built once per module, two commits: all PAGES plus a symlink leaving the repo,
    then old-name.md -> kitchen/new-name.md."""
    root = tmp_path_factory.mktemp("remote-template")
    r = _new_remote(root)
    (r.work / "escape.md").symlink_to(r.outside)
    r.commit("initial pages", PAGES)
    r.rename("old-name.md", "kitchen/new-name.md")
    return root


@pytest.fixture
def remote(tmp_path, _remote_template) -> Remote:
    return _copy_remote(_remote_template, tmp_path)


V2_SCHEMA = """
base = 1
ignore = ["skill/**", "**/_*.md", "SCHEMA.md"]

[frontmatter]
type = "object"
required = ["type", "updated"]
additionalProperties = false
[frontmatter.properties]
type = { enum = ["fact"] }
updated = { type = "string", format = "date" }

[types.fact]
paths = ["**"]
"""


def v2_page(title: str, body: str = "") -> str:
    return f"---\ntype: fact\nupdated: 2026-10-01\n---\n# {title}\n\n{body}"


V2_PAGES = {
    "wiki-schema.toml": V2_SCHEMA,
    "SCHEMA.md": "# Schema\n\nHow pages look.\n",
    "README.md": "# Wiki\n\n- [Ports](homelab/ports.md)\n- [Host](homelab/host.md)\n",
    "homelab/ports.md": v2_page("Ports", "## Assigned\n- **30008**: TEI embed\n\nRuns on the [host](host.md).\n"),
    "homelab/host.md": v2_page("Host", "## Facts\n- **CPU**: M4\n"),
    "_template.md": "# <Title>\n",
    "skill/SKILL.md": "# Skill\n",
    ".gitignore": "private/\n",
}


@pytest.fixture(scope="module")
def _v2_template(tmp_path_factory) -> Path:
    """A valid wiki in format v2 with wiki-schema.toml (0 errors, 0 warnings), plus the symlinks `linked` -> `homelab`
    and `escape.md` -> a file outside the repo."""
    root = tmp_path_factory.mktemp("v2-template")
    r = _new_remote(root)
    (r.work / "linked").symlink_to("homelab")
    (r.work / "escape.md").symlink_to(r.outside)
    r.commit("v2 wiki", V2_PAGES)
    return root


@pytest.fixture
def v2_remote(tmp_path, _v2_template) -> Remote:
    return _copy_remote(_v2_template, tmp_path)


def guide(line: str, status: str = "stable", extra: str = "") -> str:
    """A page long enough that git still sees a rename when one line changes with it (more than 50% similar)."""
    steps = "".join(f"- step {i}: keep the config in git\n" for i in range(1, 11))
    return f"---\ntype: fact\nupdated: 2026-11-01\nstatus: {status}\n---\n# Guide\n\n## Setup\n{line}\n{steps}{extra}"


@pytest.fixture(scope="module")
def _history_template(tmp_path_factory) -> Path:
    """A history with dates (UTC), a pull request merged with --no-ff and a rename inside it, a deletion, two commits
    on one day. First-parent line: H1, H2, H3, H6, H7 (merge of H4, H5), H8. The ids go to `ids.json`."""
    root = tmp_path_factory.mktemp("history-template")
    r = _new_remote(root)
    (r.work / "link.md").symlink_to("notes/x.md")
    first = {
        "guide.md": guide("Use nginx for TLS.", status="draft"),
        "notes/x.md": "# Notes\n\n## Body\nnginx notes\n",
        "notes/größe.md": "# Größe\n\n## Body\nSize matters.\n",
        "_template.md": "# T\n\nnginx\n",
    }
    ids = {"H1": r.commit("add guide and notes", first, when="2026-11-01T12:00:00+00:00")}
    tweak = {"guide.md": guide("Use nginx for TLS termination.")}
    ids["H2"] = r.commit("tweak guide", tweak, when="2026-11-02T08:00:00+00:00")
    ids["H3"] = r.commit(
        "drop the nginx line\n\nSummarised from chat 42.\n\nClient: pipeline",
        {"guide.md": guide("Use caddy for TLS.")},
        when="2026-11-02T16:00:00+00:00",
    )
    r.git("checkout", "--quiet", "-b", "pr")
    move = "move guide\n\nClient: desktop"
    ids["H4"] = r.rename("guide.md", "howto/guide.md", when="2026-11-03T12:00:00+00:00", message=move)
    ids["H5"] = r.commit(
        "edit guide",
        {"howto/guide.md": guide("Use caddy for TLS.", extra="- step 11: reload caddy\n")},
        when="2026-11-03T13:00:00+00:00",
    )
    r.git("checkout", "--quiet", "main")
    notes = {
        "notes/x.md": "# Notes\n\n## Body\nnginx notes, updated\n",
        "howto/later.md": "# Later\n\n## Body\nAdded later.\n",
    }
    ids["H6"] = r.commit("notes update", notes, when="2026-11-04T12:00:00+00:00")
    merge = "Merge pull request 'move guide' (#1) from kp/desktop/move-guide into main"
    ids["H7"] = r.merge("pr", merge, when="2026-11-05T12:00:00+00:00")
    ids["H8"] = r.commit("remove notes", delete=["notes/x.md"], when="2026-11-06T12:00:00+00:00")
    (root / "ids.json").write_text(json.dumps(ids), encoding="utf-8")
    return root


@pytest.fixture
def history_remote(tmp_path, _history_template) -> Remote:
    """A copy of the history template; `ids` maps H1 to H8 to the full commit ids."""
    return _copy_with_ids(_history_template, tmp_path)


def _ids_template(tmp_path_factory, name: str, build) -> Path:
    """A template whose history `build(remote)` writes; the commit ids it returns go to `ids.json`."""
    root = tmp_path_factory.mktemp(name)
    (root / "ids.json").write_text(json.dumps(build(_new_remote(root))), encoding="utf-8")
    return root


def _reuse_a_name(r: Remote) -> dict[str, str]:
    edited = {"x.md": "# X\n\n## Body\noriginal text, edited\n"}
    ids = {"add": r.commit("add", {"x.md": "# X\n\n## Body\noriginal text\n"}, when="2026-11-01T12:00:00+00:00")}
    ids["edit"] = r.commit("edit", edited, when="2026-11-02T12:00:00+00:00")
    ids["drop"] = r.commit("pipeline drops x", delete=["x.md"], when="2026-11-03T12:00:00+00:00")
    ids["restore"] = r.commit("restore x", edited, when="2026-11-04T12:00:00+00:00")
    return ids


@pytest.fixture(scope="session")
def _reused_name_template(tmp_path_factory) -> Path:
    return _ids_template(tmp_path_factory, "reused-name-template", _reuse_a_name)


@pytest.fixture
def reused_name_remote(tmp_path, _reused_name_template) -> Remote:
    """x.md added on 11-01, edited on 11-02, deleted on 11-03 and created again with the edited text on 11-04: two
    pages had the name. `ids` names the commits add, edit, drop and restore."""
    return _copy_with_ids(_reused_name_template, tmp_path)


def _move_then_delete(r: Remote) -> dict[str, str]:
    body = "".join(f"- line {i}: keep it\n" for i in range(12))
    ids = {"add": r.commit("add a", {"a.md": f"# A\n\n## Body\n{body}"}, when="2026-11-01T12:00:00+00:00")}
    ids["move"] = r.rename("a.md", "b.md", when="2026-11-02T12:00:00+00:00", message="move a to b")
    ids["edit"] = r.commit("edit b", {"b.md": f"# A\n\n## Body\n{body}- extra\n"}, when="2026-11-03T12:00:00+00:00")
    ids["delete"] = r.commit("delete b", delete=["b.md"], when="2026-11-04T12:00:00+00:00")
    return ids


@pytest.fixture(scope="session")
def _moved_then_deleted_template(tmp_path_factory) -> Path:
    return _ids_template(tmp_path_factory, "moved-then-deleted-template", _move_then_delete)


@pytest.fixture
def moved_then_deleted_remote(tmp_path, _moved_then_deleted_template) -> Remote:
    """a.md, moved to b.md on 11-02, b.md edited on 11-03 and deleted on 11-04: no page has either name today. `ids`
    names the commits add, move, edit and delete."""
    return _copy_with_ids(_moved_then_deleted_template, tmp_path)


@pytest.fixture
def empty_remote(tmp_path) -> Remote:
    """An empty remote: the test writes the whole history."""
    return _new_remote(tmp_path)


@pytest.fixture
def utc_tz():
    """The process runs in UTC, as in the container: the dates of `history_remote` are local dates."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("TZ", "UTC")
        time.tzset()
        yield
    time.tzset()


@pytest.fixture
def index() -> SectionIndex:
    """SectionIndex over PAGES (without the template), no git involved."""
    return SectionIndex({p: parse_page(p, t) for p, t in PAGES.items() if not p.startswith("_")})


# Words of one "concept" share a vector, so "apple tree pruning" and "Apfelbaum schneiden" match.
CONCEPTS = {"apple": 0, "apfel": 0, "pruning": 0, "schneiden": 0, "proxy": 1, "nginx": 1, "teig": 2, "bread": 2}


def concept_vector(text: str) -> list[float]:
    vector = [0.0] * 4
    for word, dim in CONCEPTS.items():
        if word in text.lower():
            vector[dim] = 1.0
    if not any(vector):
        vector[3] = 1.0
    norm = math.sqrt(sum(x * x for x in vector))
    return [x / norm for x in vector]


ENDPOINTS = {"/v1/embeddings": "embed", "/v1/rerank": "rerank"}  # any other path answers 404


class FakeTei:
    """TEI 1.9's OpenAI route /v1/embeddings (batch limit 32 -> HTTP 422) plus llama.cpp's /v1/rerank, recording
    every request."""

    def __init__(self):
        self.requests: list[tuple[str, int]] = []  # (endpoint, number of texts)
        self.bodies: list[dict] = []  # the JSON body of every embed/rerank request
        self.auth: defaultdict[str, list[str | None]] = defaultdict(list)  # endpoint -> Authorization headers
        self.api_keys: dict[str, str] = {}  # endpoint -> key: it answers 401 unless the request carries `Bearer <key>`
        self.active = self.max_active = 0
        self.delay = 0.0
        self.down: set[str] = set()  # endpoints answering 503
        self.reply = None  # if set: the JSON body of every embed/rerank answer (malformed on purpose)
        self.score = lambda query, text: math.sumprod(concept_vector(query), concept_vector(text))

    async def handler(self, request: httpx2.Request) -> httpx2.Response:
        endpoint = ENDPOINTS.get(request.url.path)
        if endpoint is None:
            return httpx2.Response(404)
        self.auth[endpoint].append(request.headers.get("authorization"))
        body = json.loads(request.content)
        self.bodies.append(body)
        texts = body["input"] if endpoint == "embed" else body["documents"]
        self.requests.append((endpoint, len(texts)))
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            await asyncio.sleep(self.delay)
        finally:
            self.active -= 1
        if endpoint in self.down:
            return httpx2.Response(503)
        key = self.api_keys.get(endpoint)
        if key and self.auth[endpoint][-1] != f"Bearer {key}":
            return httpx2.Response(401, json={"error": {"message": "Invalid API Key", "type": "authentication_error"}})
        if self.reply is not None:
            return httpx2.Response(200, json=self.reply)
        if endpoint == "embed":
            if len(texts) > 32:
                error = f"batch size {len(texts)} > maximum allowed batch size 32"
                return httpx2.Response(422, json={"error": error, "error_type": "Validation"})
            data = [{"object": "embedding", "embedding": concept_vector(t), "index": i} for i, t in enumerate(texts)]
            return httpx2.Response(200, json={"object": "list", "data": data, "model": "fake/bge-m3"})
        scores = [self.score(body["query"], t) for t in texts]
        order = sorted(range(len(texts)), key=lambda i: -scores[i])
        return httpx2.Response(200, json={"results": [{"index": i, "relevance_score": scores[i]} for i in order]})

    def count(self, endpoint: str) -> int:
        return sum(1 for e, _ in self.requests if e == endpoint)


@pytest.fixture
def fake_tei() -> FakeTei:
    return FakeTei()


@pytest.fixture
def make_semantic(tmp_path, fake_tei):
    """Factory: `make_semantic(embed_token=None, rerank_token=None, **overrides)` -> Semantic on `fake_tei`, cache in
    tmp_path."""
    made = []

    def make(cache=None, embed_token=None, rerank_token=None, **overrides):
        urls = {"embed_url": "http://tei:30008/v1/embeddings", "rerank_url": "http://tei:30009/v1/rerank"}
        cfg = SemanticConfig(**{**urls, **overrides})
        transport = httpx2.MockTransport(fake_tei.handler)
        client = TeiClient(cfg, transport=transport, embed_token=embed_token, rerank_token=rerank_token)
        semantic = Semantic(client, EmbeddingCache(cache or tmp_path / "embeddings.sqlite"))
        made.append(semantic)
        return semantic

    yield make
    for semantic in made:
        semantic.cache.close()
