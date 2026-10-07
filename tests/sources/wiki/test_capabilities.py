import pytest

from knowledge_proxy.core.envelope import Trust
from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.wiki.capabilities import WikiTools, page_path
from knowledge_proxy.sources.wiki.config import WikiConfig
from knowledge_proxy.sources.wiki.index import SectionIndex
from knowledge_proxy.sources.wiki.pages import load_pages
from knowledge_proxy.sources.wiki.repo import Git, WikiMirror

WEB = "https://git.example/tc/facts/src/branch/main/"


def make_tools(remote, tmp_path, semantic=None, **overrides):
    config = WikiConfig(type="wiki", purpose="Facts.", repo_url=remote.url, web_url=WEB, **overrides)
    mirror = WikiMirror("facts_wiki", remote.url, "main", tmp_path / "mirror", Git(tmp_path / "home"), config.pull_ttl)

    async def refresh():  # what WikiSource.refresh does, minus caching and the background fill
        await mirror.ensure()
        index = SectionIndex(load_pages(mirror.directory, config.ignore))
        if semantic is not None:
            semantic.use(index)
            await semantic.fill(index)
        return index

    return WikiTools("facts_wiki", config, mirror, refresh, semantic)


@pytest.fixture
def tools(remote, tmp_path):
    return make_tools(remote, tmp_path)


async def test_search_returns_one_item_per_page(tools):
    env = await tools.search("parmane", 10)
    item = env.items[0]
    assert item.ref == "garden/apfelbaum-goldparmäne.md"
    assert item.title == "Apfelbaum Goldparmäne"
    assert item.url == WEB + "garden/apfelbaum-goldparm%C3%A4ne.md"
    assert (item.meta["updated"], item.meta["commit"]) == ("2026-06-03", tools.mirror.head[:10])
    assert "type" not in item.meta and "status" not in item.meta  # v1 page: no front matter
    assert (env.source, env.trust, env.stale, env.warnings) == ("facts_wiki", Trust.CURATED, False, [])
    assert env.as_of == tools.mirror.last_sync


async def test_search_snippet_and_section(tools):
    env = await tools.search("Sauerteig", 10)
    item = env.items[0]
    assert item.ref == "kitchen/weizensauerteig.md"
    assert item.content == "Sauerteig ansetzen."
    assert item.meta["section"] == "Zubereitung:"


async def test_drafts_are_downgraded(tools):
    for env in (await tools.search("Half-finished", 10), await tools.read("drafts/idea.md")):
        item = env.to_dict()["items"][0]
        assert item["trust"] == {"level": "unverified", "rank": 4}
        assert item["trust_reason"] == "draft"
        assert item["meta"]["status"] == "draft"


async def test_read_v2_page(tools):
    env = await tools.read("garden/lavendel.md")
    item = env.items[0]
    assert item.content.startswith("# Lavendel")
    assert "type: plant" not in item.content
    assert item.meta == {
        "type": "plant",
        "updated": "2026-06-03",
        "owner": "tc",
        "facts": {"Lage": "sonnig", "Boden": "mager"},
        "commit": tools.mirror.head[:10],
    }
    assert item.url == WEB + "garden/lavendel.md"


async def test_read_v1_page_and_absolute_path(tools):
    item = (await tools.read("/garden/apfelbaum-goldparmäne.md")).items[0]
    assert item.ref == "garden/apfelbaum-goldparmäne.md"
    assert item.meta["updated"] == "2026-06-03"
    assert item.meta["facts"] == {"Lage": "sonnig"}
    assert "type" not in item.meta


async def test_ignored_pages_can_still_be_read(tools):
    assert (await tools.read("_template.md")).items[0].title == "Template"


@pytest.mark.parametrize(
    "path",
    [
        "../outside-secret.md",
        "/../../etc/passwd",
        ".git/config",
        "kitchen/../../x.md",
        "notes.txt",
        "",
        "a\0.md",
        "x/.git/y.md",
    ],
)
async def test_read_rejects_unsafe_paths(tools, path):
    with pytest.raises(SourceError) as exc:
        await tools.read(path)
    assert "invalid page path" in str(exc.value)


async def test_symlinks_out_of_the_repo_or_into_git_are_not_served(remote, tmp_path):
    (remote.work / "gitconfig.md").symlink_to(".git/config")
    remote.commit("add a link into .git")
    tools = make_tools(remote, tmp_path)
    for path in ("escape.md", "gitconfig.md"):
        with pytest.raises(SourceError) as exc:
            await tools.read(path)
        assert str(exc.value) == f"page not found: {path}"


async def test_read_follows_renames(tools):
    env = await tools.read("old-name.md")
    assert env.items[0].ref == "kitchen/new-name.md"
    assert [(w.code, w.message) for w in env.warnings] == [("moved", "old-name.md → kitchen/new-name.md")]


async def test_read_missing_page(tools):
    with pytest.raises(SourceError) as exc:
        await tools.read("nope.md")
    assert str(exc.value) == "page not found: nope.md"


async def test_list_pages(tools):
    env = await tools.list_pages("")
    assert [i.ref for i in env.items] == [
        "README.md",
        "drafts/idea.md",
        "garden/apfelbaum-goldparmäne.md",
        "garden/lavendel.md",
        "homelab/network.md",
        "homelab/ports.md",
        "kitchen/new-name.md",
        "kitchen/weizensauerteig.md",
    ]
    garden = (await tools.list_pages("/garden/")).items
    assert [(i.ref, i.title, i.meta, i.content) for i in garden] == [
        ("garden/apfelbaum-goldparmäne.md", "Apfelbaum Goldparmäne", {}, ""),
        ("garden/lavendel.md", "Lavendel", {"type": "plant"}, ""),
    ]


async def test_failed_sync_serves_the_last_good_state(remote, tmp_path):
    tools = make_tools(remote, tmp_path, pull_ttl="0s")
    first = await tools.search("sonnig", 10)
    remote.bare.rename(remote.bare.with_name("gone.git"))
    env = await tools.search("sonnig", 10)
    assert env.stale
    assert [w.code for w in env.warnings] == ["sync_failed"]
    assert [i.ref for i in env.items] == [i.ref for i in first.items]
    assert env.as_of == first.as_of


async def test_semantic_notice_only_with_tei(remote, tmp_path, make_semantic, fake_tei):
    assert (await make_tools(remote, tmp_path).search("sonnig", 10)).warnings == []
    semantic = make_semantic(query_timeout="200ms")
    tools = make_tools(remote, tmp_path / "t", semantic)
    fake_tei.delay = 1.0
    env = await tools.search("sonnig", 10)
    assert [w.code for w in env.warnings] == ["semantic_unavailable"]
    assert env.items


def test_page_path_normalizes():
    assert page_path("/garden//lavendel.md") == "garden/lavendel.md"
    assert page_path("./README.md") == "README.md"


def test_capabilities(remote, tmp_path, make_semantic):
    plain = {c.name: c for c in make_tools(remote, tmp_path).capabilities()}
    assert list(plain) == ["facts_wiki_search", "facts_wiki_read", "facts_wiki_list"]
    assert {c.scope for c in plain.values()} == {"facts_wiki:read"}
    assert [c.timeout for c in plain.values()] == [20, 35, 20]
    hybrid = make_tools(remote, tmp_path, make_semantic()).capabilities()
    assert hybrid[0].timeout == 15 + 2 * 10 + 5
    assert "semantic" in hybrid[0].description and "semantic" not in plain["facts_wiki_search"].description
