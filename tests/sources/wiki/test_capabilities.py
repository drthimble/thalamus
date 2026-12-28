import sys
from contextlib import contextmanager

import httpx2
import pytest

from thalamus.core.access import GRANT, Grant
from thalamus.core.envelope import Trust
from thalamus.core.search_all import SearchAll, SearchAllConfig
from thalamus.core.semantic import SemanticConfig, TeiClient
from thalamus.core.source import SourceError
from thalamus.sources.wiki import WikiSource
from thalamus.sources.wiki.capabilities import WikiTools, list_meta, page_path
from thalamus.sources.wiki.check import WikiCheck
from thalamus.sources.wiki.config import WikiConfig
from thalamus.sources.wiki.index import SectionIndex
from thalamus.sources.wiki.page import parse_page
from thalamus.sources.wiki.pages import load_pages, spine_files
from thalamus.sources.wiki.repo import Git, WikiMirror

WEB = "https://git.example/tc/facts/src/branch/main/"
FORGE = {"type": "forgejo", "api_url": "https://git.example/api/v1/repos/tc/facts"}
BROKEN = "---\nupdated: 2026-10-01\n---\n# Broken\n\nSee [nothing](nope.md).\n"  # LINK error, INDEX warning


def make_tools(remote, tmp_path, semantic=None, **overrides):
    settings = {"purpose": "Facts.", "repo_url": remote.url, "page_url": WEB, "forge": FORGE}
    config = WikiConfig(**settings | overrides)
    mirror = WikiMirror("facts_wiki", remote.url, "main", tmp_path / "mirror", Git(tmp_path / "home"), config.pull_ttl)

    async def refresh():  # what WikiSource.refresh does, minus caching and the background fill
        await mirror.ensure()
        spine = spine_files(mirror.directory)
        index = SectionIndex(load_pages(mirror.directory, config.ignore, spine), spine)
        if semantic is not None:
            semantic.use(index)
            await semantic.fill(index)
        return index

    return WikiTools("facts_wiki", config, mirror, refresh, WikiCheck("facts_wiki", mirror), semantic)


@pytest.fixture
def tools(remote, tmp_path):
    return make_tools(remote, tmp_path)


async def test_search_returns_one_item_per_page(tools):
    env = await tools.search("parmane", 10)
    assert [i.ref for i in env.items] == ["garden/apfelbaum-goldparmäne.md"]
    item = env.items[0]
    assert item.title == "Apfelbaum Goldparmäne"
    assert item.url == WEB + "garden/apfelbaum-goldparm%C3%A4ne.md"
    assert (item.meta["updated"], item.meta["commit"]) == ("2026-06-03", tools.mirror.head[:10])
    assert "author" not in item.meta and "status" not in item.meta  # no author or status in its front matter
    assert (env.source, env.stale, env.warnings) == ("facts_wiki", False, [])
    assert (env.trust, item.trust, item.trust_reason) == (None, Trust.CURATED, None)  # the page says it, not the wiki
    assert env.as_of == tools.mirror.last_sync


async def test_search_snippet_and_section(tools):
    env = await tools.search("Sauerteig", 10)
    item = env.items[0]
    assert item.ref == "kitchen/weizensauerteig.md"
    assert item.content == "Sauerteig ansetzen."
    assert item.meta["section"] == "Zubereitung:"


async def test_search_hits_carry_the_whole_section(tools, remote):
    text = " ".join(["Kompost reift im Schatten."] * 30)
    remote.commit("long section", {"garden/kompost.md": f"# Kompost\n\n## Pflege\n{text}\n"})
    hits = await tools.search_hits("Kompost")
    item = next(i for i in hits.items if i.ref == "garden/kompost.md")
    assert (item.content, item.meta["section"], item.title) == (text, "Pflege", "Kompost")
    assert len((await tools.search("Kompost", 10)).items[0].content) < len(text)  # the tool keeps its snippet
    draft = (await tools.search_hits("Half-finished")).items[0]
    assert (draft.trust, draft.trust_reason) == (Trust.UNVERIFIED, "draft")


async def test_drafts_are_downgraded(tools):
    searched = await tools.search("Half-finished", 10)
    read = await tools.read("drafts/idea.md")
    listed = await tools.list_pages("drafts/")
    for env in (searched, read, listed):
        item = env.to_dict()["items"][0]
        assert item["trust"] == {"level": "unverified", "rank": 4}
        assert item["trust_reason"] == "draft"
    for env in (searched, read):
        assert env.items[0].meta["status"] == "draft"
    assert [i.trust for i in (await tools.list_pages("garden/")).items] == [Trust.CURATED, Trust.CURATED]


async def test_read_v2_page(tools):
    env = await tools.read("garden/lavendel.md")
    item = env.items[0]
    assert item.content.startswith("---\nauthor: tc\nupdated: 2026-06-03\ntags: [garten, staude]\n")  # as written
    assert "\n---\n# Lavendel\n" in item.content
    assert item.meta == {
        "author": "tc",
        "updated": "2026-06-03",
        "owner": "tc",
        "facts": {"Lage": "sonnig", "Boden": "mager"},
        "commit": tools.mirror.head[:10],
    }
    assert item.url == WEB + "garden/lavendel.md"


async def test_page_links_on_gitlab(remote, tmp_path):
    gitlab = "https://gitlab.example/tc/facts/-/blob/main/"  # the page_url prefix of a GitLab connection
    tools = make_tools(remote, tmp_path, page_url=gitlab)
    item = (await tools.read("garden/apfelbaum-goldparmäne.md")).items[0]
    assert item.url == gitlab + "garden/apfelbaum-goldparm%C3%A4ne.md"


async def test_read_page_by_absolute_path(tools):
    item = (await tools.read("/garden/apfelbaum-goldparmäne.md")).items[0]
    assert item.ref == "garden/apfelbaum-goldparmäne.md"
    assert item.meta["updated"] == "2026-06-03"
    assert item.meta["facts"] == {"Lage": "sonnig"}
    assert "author" not in item.meta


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
        ".GIT/config.md",  # the same directory on a case-insensitive file system
        "a\nb.md",
        "a‮b.md",  # noqa: PLE2502 -- a bidi override spoofs the name
        "\ud800.md",  # a lone surrogate is no character at all
    ],
)
async def test_read_rejects_unsafe_paths(tools, path):
    with pytest.raises(SourceError) as exc:
        await tools.read(path)
    assert "invalid page path" in str(exc.value)


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need extra rights on Windows")
async def test_symlinks_out_of_the_repo_or_into_git_are_not_served(remote, tmp_path):
    (remote.work / "gitconfig.md").symlink_to(".git/config")
    remote.commit("add a link into .git")
    tools = make_tools(remote, tmp_path)
    for path in ("escape.md", "gitconfig.md"):
        with pytest.raises(SourceError) as exc:
            await tools.read(path)
        assert str(exc.value) == f"page not found: {path}"


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need extra rights on Windows")
async def test_a_md_file_inside_git_is_not_served_through_a_link(remote, tmp_path):
    (remote.work / "gitmd.md").symlink_to(".git/notes.md")  # ends in .md, so only the .git part check stops it
    remote.commit("add a link to a .md file in .git")
    tools = make_tools(remote, tmp_path)
    await tools.refresh()
    (tools.mirror.directory / ".git" / "notes.md").write_text("# Inside git\n", encoding="utf-8")
    with pytest.raises(SourceError) as exc:
        await tools.read("gitmd.md")
    assert str(exc.value) == "page not found: gitmd.md"


@pytest.mark.parametrize(
    "path",
    ["a" * 300 + ".md", "x/" * 3000 + "y.md"],
    ids=["name-too-long", "path-too-long"],
)
async def test_read_unresolvable_paths_are_not_found(tools, path):
    with pytest.raises(SourceError) as exc:  # not an OSError or UnicodeEncodeError out of the filesystem
        await tools.read(path)
    assert str(exc.value).startswith("page not found")


async def test_invalid_path_errors_do_not_echo_the_whole_input(tools):
    with pytest.raises(SourceError) as exc:
        await tools.read("a" * 10_000 + ".txt")
    assert str(exc.value).startswith("invalid page path")
    assert len(str(exc.value)) < 300
    with pytest.raises(SourceError) as exc:
        await tools.read("a" * 10_000 + ".md")
    assert str(exc.value).startswith("page not found")
    assert len(str(exc.value)) < 300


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
        ("garden/apfelbaum-goldparmäne.md", "Apfelbaum Goldparmäne", {"updated": "2026-06-03"}, ""),
        ("garden/lavendel.md", "Lavendel", {"author": "tc", "updated": "2026-06-03"}, ""),
    ]
    drafts = (await tools.list_pages("drafts/")).items
    assert drafts[0].meta == {"author": "tc", "updated": "2026-10-01", "status": "draft"}


AUTHORED = {
    "topics/garten.md": "---\nauthor: spine\nupdated: 2026-11-01\n---\n# Garten\n\n## Beete\nHochbeet Südseite.\n",
    "chats/2026-11-01-beet.md": (
        "---\nauthor: spine:tc\nupdated: 2026-11-01\n---\n# Beet\n\n## Chat\nHochbeet geplant.\n"
    ),
    "agents/notiz.md": "---\nauthor: agent:claude\nupdated: 2026-11-02\n---\n# Notiz\n\n## Note\nHochbeet gemessen.\n",
    "people/spine.md": "---\nauthor: Spine\nupdated: 2026-11-03\n---\n# Spine\n\n## Me\nEin Mensch namens Spine.\n",
}


@pytest.fixture
def authored(remote, tmp_path):
    """The fixture wiki plus a topic page, a chat file and an agent page, and a person called Spine."""
    remote.commit("pages by author", AUTHORED)
    return make_tools(remote, tmp_path)


async def test_list_pages_author_filter(authored):
    async def refs(prefix="", author=""):
        return [i.ref for i in (await authored.list_pages(prefix, author=author)).items]

    # the fixture's README.md has no author: one of Spine's fixed files in a wiki with topic pages
    assert await refs(author="spine") == ["README.md", "topics/garten.md"]
    assert await refs(author=" spine ") == ["README.md", "topics/garten.md"]
    assert await refs(author="spine:") == ["chats/2026-11-01-beet.md"]
    assert await refs(author="spine:tc") == ["chats/2026-11-01-beet.md"]
    assert await refs(author="agent:") == ["agents/notiz.md"]
    assert await refs(author="tc") == ["drafts/idea.md", "garden/lavendel.md"]
    assert await refs("garden/", author="tc") == ["garden/lavendel.md"]
    assert await refs(author="Spine") == ["people/spine.md"]  # exact: a person called Spine is no topic page
    assert await refs(author="spi") == []  # a prefix only with a trailing colon
    listed = {i.ref: i for i in (await authored.list_pages("", author="")).items}
    assert listed["topics/garten.md"].meta["author"] == "spine"


async def test_trust_by_author(authored):
    """A curated wiki: human pages are curated, Spine's and agents' pages are downgraded with a reason."""
    expected = {
        "garden/lavendel.md": (Trust.CURATED, None),
        "people/spine.md": (Trust.CURATED, None),
        "topics/garten.md": (Trust.UNVERIFIED, "topic page by spine"),
        "chats/2026-11-01-beet.md": (Trust.CONVERSATIONAL, "written by spine"),
        "agents/notiz.md": (Trust.UNVERIFIED, "written by an agent"),
    }
    listed = {i.ref: (i.trust, i.trust_reason) for i in (await authored.list_pages("")).items}
    assert {ref: listed[ref] for ref in expected} == expected
    for ref, trust in expected.items():
        assert ((item := (await authored.read(ref)).items[0]).trust, item.trust_reason) == trust
    env = await authored.search("Hochbeet", 10)
    hits = {i.ref: i for i in env.items}
    assert set(hits) == {"topics/garten.md", "chats/2026-11-01-beet.md", "agents/notiz.md"}
    chat = env.to_dict()["items"][[i.ref for i in env.items].index("chats/2026-11-01-beet.md")]
    assert chat["trust"] == {"level": "conversational", "rank": 3} and chat["trust_reason"] == "written by spine"
    assert hits["chats/2026-11-01-beet.md"].meta["author"] == "spine:tc"
    whole = {i.ref: (i.trust, i.trust_reason) for i in (await authored.search_hits("Hochbeet")).items}
    assert whole["topics/garten.md"] == (Trust.UNVERIFIED, "topic page by spine")


async def test_page_trust_never_upgrades(remote, tmp_path):
    """In a wiki configured below curated, a human page gets the wiki's trust and a chat file cannot climb above it."""
    remote.commit("pages by author", AUTHORED)
    tools = make_tools(remote, tmp_path, trust="unverified")
    env = await tools.list_pages("")
    shown = {i.ref: (i.trust, i.trust_reason) for i in env.items}
    assert env.trust is None
    assert shown["garden/lavendel.md"] == (Trust.UNVERIFIED, None)
    assert shown["chats/2026-11-01-beet.md"] == (Trust.UNVERIFIED, None)
    assert shown["topics/garten.md"] == (Trust.UNVERIFIED, "topic page by spine")
    assert shown["agents/notiz.md"] == (Trust.UNVERIFIED, "written by an agent")


async def test_what_the_tool_says_itself_carries_no_trust(authored):
    """A check report and a commit of the history are no page: nothing of the wiki's trust rubs off on them."""
    for env in (await authored.report(), await authored.history("", "Hochbeet", "", "", 10)):
        assert env.trust is None and env.items
        assert [env.effective(item) for item in env.items] == [(None, None)] * len(env.items)


SPINE_FILES = {
    "INDEX.md": "# Index\n\n- [Ports](homelab/ports.md)\n",
    "README.md": "---\nauthor: tcgoellnitz\nupdated: 2026-12-01\n---\n# Facts\n\n- [Ports](homelab/ports.md)\n",
    "kitchen/README.md": "# Kitchen\n\n- [Sauerteig](weizensauerteig.md)\n",
}


@pytest.mark.parametrize("pages", [True, False])
async def test_spine_files_are_spines_in_a_wiki_with_topic_pages(remote, tmp_path, pages):
    """`INDEX.md` without a head is Spine's topic page where `_meta/wiki.toml` says `pages = true`: unverified in every
    tool, and listed by author spine; with `pages = false` it keeps the wiki's trust. A root `README.md` with an author
    is that person's; `kitchen/README.md` is never Spine's."""
    settings = f'maintainer = "tc"\npages = {str(pages).lower()}\n'
    remote.commit("spine files", {**SPINE_FILES, "_meta/wiki.toml": settings})
    tools = make_tools(remote, tmp_path)
    human = (Trust.CURATED, None)
    spines = (Trust.UNVERIFIED, "topic page by spine") if pages else human
    expected = {"INDEX.md": spines, "README.md": human, "kitchen/README.md": human}
    listed = {i.ref: (i.trust, i.trust_reason) for i in (await tools.list_pages("")).items}
    assert {ref: listed[ref] for ref in expected} == expected
    for ref, trust in expected.items():
        assert ((item := (await tools.read(ref)).items[0]).trust, item.trust_reason) == trust
    assert (await tools.read("INDEX.md")).items[0].meta.get("author") == ("spine" if pages else None)  # as list shows
    assert [i.ref for i in (await tools.list_pages("", author="spine")).items] == (["INDEX.md"] if pages else [])
    assert [i.ref for i in (await tools.list_pages("", author="tcgoellnitz")).items] == ["README.md"]
    with max_trust(Trust.CURATED):
        assert ("INDEX.md" in {i.ref for i in (await tools.list_pages("")).items}) is not pages


@contextmanager
def max_trust(trust):
    """Calls as a client that may read facts_wiki up to `trust`."""
    token = GRANT.set(Grant(frozenset(), frozenset(), {"facts_wiki": trust.rank}))
    try:
        yield
    finally:
        GRANT.reset(token)


async def test_a_read_takes_the_spine_rule_of_the_head_it_reads(remote, tmp_path, monkeypatch):
    """Another call pulls while a read awaits (here: following a rename) and the pull turns `pages` true: the fixed
    file is judged by the settings of the HEAD it is read at, so a client capped at curated gets no Spine INDEX.md."""
    index = "# Index\n\n- [Ports](homelab/ports.md)\n"
    remote.commit("no topic pages", {"_meta/wiki.toml": 'maintainer = "tc"\npages = false\n', "old-index.md": index})
    remote.rename("old-index.md", "INDEX.md")
    tools = make_tools(remote, tmp_path, pull_ttl="0s")
    with max_trust(Trust.CURATED):
        assert (await tools.read("old-index.md")).items[0].ref == "INDEX.md"  # a human's page while pages = false
    moved = tools._moved

    async def pulled_meanwhile(rel):
        found = await moved(rel)
        remote.commit("topic pages", {"_meta/wiki.toml": 'maintainer = "tc"\n'})
        await tools.refresh()
        return found

    monkeypatch.setattr(tools, "_moved", pulled_meanwhile)
    with max_trust(Trust.CURATED), pytest.raises(SourceError, match="^old-index.md is not readable at your max_trust"):
        await tools.read("old-index.md")


HUMAN_BED = "---\nauthor: tc\nupdated: 2026-11-04\n---\n# Hochbeet\n\n## Maße\nDas Hochbeet ist 2 m lang.\n"


async def test_max_trust_filters_pages(authored, remote):
    """A client limited to curated sees a curated wiki's human pages only: not Spine's, agents' or draft pages, in no
    tool; a direct read says why. Internal calls (no GRANT) see every page."""
    first = remote.commit("pages by author, again", {"topics/garten.md": AUTHORED["topics/garten.md"] + "Mehr.\n"})
    remote.commit("a human page", {"garden/hochbeet.md": HUMAN_BED})
    hidden = ["agents/notiz.md", "chats/2026-11-01-beet.md", "drafts/idea.md", "topics/garten.md", "README.md"]
    everything = {i.ref for i in (await authored.list_pages("")).items}
    with max_trust(Trust.CURATED):
        listed = {i.ref for i in (await authored.list_pages("")).items}
        assert listed == everything - set(hidden) and "garden/hochbeet.md" in listed
        assert [i.ref for i in (await authored.search("Hochbeet", 1)).items] == ["garden/hochbeet.md"]
        assert [i.ref for i in (await authored.search_hits("Hochbeet")).items] == ["garden/hochbeet.md"]
        assert (await authored.read("garden/hochbeet.md")).items[0].ref == "garden/hochbeet.md"
        for path in hidden:
            with pytest.raises(SourceError) as exc:
                await authored.read(path)
            assert str(exc.value) == f"{path} is not readable at your max_trust"
        with pytest.raises(SourceError) as exc:
            await authored.read("topics/garten.md", at=first[:10])  # an older version: judged as it was then
        assert str(exc.value) == "topics/garten.md is not readable at your max_trust"
    with max_trust(Trust.CONVERSATIONAL):  # the chat files, but not what Spine made of them
        assert {i.ref for i in (await authored.list_pages("")).items} == everything - set(hidden) | {hidden[1]}
        with pytest.raises(SourceError, match="topics/garten.md is not readable at your max_trust"):
            await authored.read("topics/garten.md")
    with max_trust(Trust.UNVERIFIED):
        assert (await authored.read("topics/garten.md")).items[0].trust == Trust.UNVERIFIED
        assert {i.ref for i in (await authored.list_pages("")).items} == everything
    assert {i.ref for i in (await authored.search("Hochbeet", 10)).items} >= {"topics/garten.md", "garden/hochbeet.md"}
    assert (await authored.read("chats/2026-11-01-beet.md")).items[0].trust == Trust.CONVERSATIONAL


async def test_max_trust_filters_the_history(authored, remote):
    """History entries that show a hidden page are left out: a page that exists is judged as it is now, a deleted
    one as it was in the entry; the history of a hidden page is refused like a read."""
    human = remote.commit("a human page", {"garden/hochbeet.md": HUMAN_BED})
    remote.commit("drop the chat file", delete=["chats/2026-11-01-beet.md"])
    everything = [i.title for i in (await authored.history("", "Hochbeet", "", "", 10)).items]
    assert everything == ["drop the chat file", "a human page", "pages by author"]
    with max_trust(Trust.CURATED):
        env = await authored.history("", "Hochbeet", "", "", 10)
        assert [(i.ref, i.title) for i in env.items] == [(human[:10], "a human page")]
        assert (await authored.history("chats/2026-11-01-beet.md", "", "", "", 10)).items == []
        assert [i.title for i in (await authored.history("garden/hochbeet.md", "", "", "", 10)).items] == [
            "a human page"
        ]
        with pytest.raises(SourceError) as exc:
            await authored.history("topics/garten.md", "", "", "", 10)
        assert str(exc.value) == "topics/garten.md is not readable at your max_trust"


async def test_history_of_a_limited_client_reaches_the_root_commit(authored, remote):
    """An entry of the first commit has no parent to judge: its own version decides (a human page here)."""
    root = remote.git("rev-list", "--max-parents=0", "HEAD").strip()
    with max_trust(Trust.CURATED):
        env = await authored.history("", "mager", "", "", 10)  # only garden/lavendel.md, by tc, says so
    assert [i.ref for i in env.items] == [root[:10]]


async def test_history_hides_a_version_that_is_not_utf8(authored, remote):
    """A version that is no UTF-8 text has no known author: a limited client gets no entry that shows it."""
    (remote.work / "notes").mkdir(exist_ok=True)
    (remote.work / "notes" / "latin.md").write_bytes("# Kohlrabi\n\nKohlrabi gro\xdf.\n".encode("latin-1"))
    latin = remote.commit("a latin-1 page")
    assert [i.ref for i in (await authored.history("", "Kohlrabi", "", "", 10)).items] == [latin[:10]]
    with max_trust(Trust.CURATED):
        assert (await authored.history("", "Kohlrabi", "", "", 10)).items == []


CHATS = 12  # more than a wiki's hits in memory_search_all (SEARCH_ALL_LIMIT)


@pytest.mark.parametrize(
    ("query", "chat", "human"),
    [
        # lexical: the chat files repeat the word, the human page has it once in a long section
        ("Hochbeet", "Hochbeet Hochbeet Hochbeet.", "Hochbeet. " + "Erde und Kompost, Mulch darauf. " * 20),
        # semantic: no lexical match; every chat file is nearer to the query vector than the human page
        ("bread", "Teig kneten.", "Teig kneten hinter dem nginx."),
    ],
    ids=["lexical", "semantic"],
)
async def test_search_all_max_trust_reaches_the_wiki_before_its_cut(
    remote, tmp_path, make_semantic, fake_tei, query, chat, human
):
    """memory_search_all(max_trust=curated): the call's limit leaves out Spine's pages before the wiki cuts to its
    hits, so a human page behind more than SEARCH_ALL_LIMIT chat hits is still found."""
    chats = {f"chats/2026-11-{k + 1:02d}-c.md": by("spine:tc", chat) for k in range(CHATS)}
    remote.commit("chats and a human page", {**chats, "garden/hochbeet.md": by("tc", human)})
    tools = make_tools(remote, tmp_path, semantic=make_semantic())
    source = WikiSource(tools.name, tools.config, tools.mirror, tools.semantic)
    await source.semantic.fill(await source.refresh())  # a started source fills in the background
    unlimited = [i.ref for i in (await source.search_hits(query)).items]
    assert "garden/hochbeet.md" not in unlimited  # crowded out without the limit
    urls = {"embed_url": "http://tei/v1/embeddings", "rerank_url": "http://rerank/v1/rerank"}
    tei = TeiClient(SemanticConfig(**urls), transport=httpx2.MockTransport(fake_tei.handler))
    search_all = SearchAll(SearchAllConfig(purpose="All."), [source], tei)
    token = GRANT.set(Grant(frozenset(), frozenset(), {"facts_wiki": len(Trust)}))
    try:
        result = await search_all.search(query, max_trust=Trust.CURATED.rank)
    finally:
        GRANT.reset(token)
        await tei.close()
    refs = [i.ref for i in result.items]
    assert "garden/hochbeet.md" in refs and not any(ref.startswith("chats/") for ref in refs)


async def test_history_of_a_limited_client_looks_up_each_blob_once(authored, remote, monkeypatch):
    """`_readable_then` reads the text of the blob it found, without a second `git ls-tree` per version."""
    human = remote.commit("a human page", {"garden/hochbeet.md": HUMAN_BED})
    index = await authored.refresh()
    reader = authored.history_reader
    looked_up = []
    blob_id = reader.blob_id

    async def counted(commit, path):
        looked_up.append(commit)
        return await blob_id(commit, path)

    monkeypatch.setattr(reader, "blob_id", counted)
    with max_trust(Trust.CURATED):
        assert await authored._readable_then(human, "garden/hochbeet.md", index.spine)
    assert looked_up == [human, f"{human}^"]  # the page in the commit, none in its parent


def by(author, text):
    return f"---\nauthor: {author}\nupdated: 2026-11-05\n---\n# P\n\n## Text\n{text}\n"


async def test_history_judges_each_version_by_its_own_author(authored, remote):
    """A human adopts a Spine page: the entries that show Spine's text (also as removed lines) stay hidden, like
    `read` of those versions; the human's own later edit is shown."""
    remote.commit("spine writes", {"notes/p.md": by("spine", "Geheimtext eins")})
    spine = remote.commit("spine edits", {"notes/p.md": by("spine", "Geheimtext zwei")})
    remote.commit("adopted", {"notes/p.md": by("tc", "Menschentext eins")})
    remote.commit("human edits", {"notes/p.md": by("tc", "Menschentext zwei")})
    titles = ["human edits", "adopted", "spine edits", "spine writes"]
    assert [i.title for i in (await authored.history("notes/p.md", "", "", "", 10)).items] == titles
    with max_trust(Trust.CURATED):
        assert [i.title for i in (await authored.history("notes/p.md", "", "", "", 10)).items] == ["human edits"]
        assert (await authored.history("", "Geheimtext", "", "", 10)).items == []
        with pytest.raises(SourceError):
            await authored.read("notes/p.md", at=spine[:10])


async def test_history_of_an_earlier_page_with_the_same_path(authored, remote):
    """A hidden page deleted, then a human page under its path: following `earlier_page` shows nothing of the old
    page to a limited client."""
    remote.commit("spine writes", {"notes/q.md": by("spine", "Altgeheimnis")})
    remote.commit("spine page gone", delete=["notes/q.md"])
    again = remote.commit("human page", {"notes/q.md": by("tc", "Neuer Text")})
    earlier = await authored.history("notes/q.md", "", "", again[:10], 10)
    assert [i.title for i in earlier.items] == ["spine page gone", "spine writes"]
    with max_trust(Trust.CURATED):
        env = await authored.history("notes/q.md", "", "", "", 10)
        assert [i.title for i in env.items] == ["human page"]
        assert [w.code for w in env.warnings] == ["earlier_page"]
        assert (await authored.history("notes/q.md", "", "", again[:10], 10)).items == []
        assert (await authored.history("", "Altgeheimnis", "", "", 10)).items == []


def test_list_meta_strings_and_truncation():
    head = f"author: spine\nupdated: 2026-11-19\nstatus: active\nsources: 28\ndescription: {'x ' * 150}\n"
    meta = list_meta(parse_page("a.md", f"---\n{head}---\n# A\n"))
    assert meta["author"] == "spine" and meta["updated"] == "2026-11-19"
    assert meta["status"] == "active" and meta["sources"] == "28"
    assert len(meta["description"]) == 200 and meta["description"].endswith("…")
    assert list(meta) == ["author", "updated", "status", "sources", "description"]


def test_list_meta_shows_only_text_numbers_and_dates():
    head = "status: [a, b]\nsources: {n: 1}\ndescription: true\n"
    assert list_meta(parse_page("c.md", f"---\n{head}---\n# C\n")) == {}


def test_list_meta_leaves_out_missing_and_empty():
    assert list_meta(parse_page("b.md", "---\nstatus: ''\n---\n# B\n")) == {}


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
    await tools.refresh()  # fill the vectors first, so only the query embedding meets the delay
    fake_tei.delay = 1.0
    env = await tools.search("sonnig", 10)
    assert [w.code for w in env.warnings] == ["semantic_unavailable"]
    assert env.items


async def test_check_lists_every_issue_errors_first(v2_remote, tmp_path):
    old = "---\nupdated: 1900-01-01\n---\n# Old\n"  # FRESH hint (older than the fixture's 100 years), INDEX warning
    v2_remote.commit("findings", {"broken.md": BROKEN, "homelab/old.md": old})
    tools = make_tools(v2_remote, tmp_path)
    env = await tools.report()
    [item] = env.items
    head = tools.mirror.head[:10]
    headline, *lines = item.content.splitlines()
    assert headline == f"Wiki check at {head}: 1 errors, 2 warnings, 1 hints."
    assert [line.split()[1:4] for line in lines] == [
        ["error", "LINK", "broken.md:6:"],
        ["warning", "INDEX", "broken.md:1:"],
        ["warning", "INDEX", "homelab/old.md:1:"],
        ["info", "FRESH", "homelab/old.md:1:"],
    ]
    assert "not in your change" not in item.content
    assert item.meta == {"commit": head, "errors": 1, "warnings": 2, "hints": 1}
    assert env.warnings == []  # the check's own answer carries no wiki_issues notice


async def test_check_without_a_usable_schema(v2_remote, tmp_path):
    v2_remote.commit("break the schema", {"wiki-schema.toml": "base = 3\n"})
    with pytest.raises(SourceError) as exc:
        await make_tools(v2_remote, tmp_path / "broken").report()
    assert str(exc.value).startswith("the wiki check could not run: wiki-schema.toml: ")
    (v2_remote.work / "wiki-schema.toml").unlink()
    v2_remote.commit("drop the schema")
    item = (await make_tools(v2_remote, tmp_path / "none").report()).items[0]
    assert "nothing to check" in item.content


async def test_check_with_an_invalid_schema_still_reports_missing_settings(v2_remote, tmp_path):
    v2_remote.commit("break both", {"wiki-schema.toml": "base = 3\n"}, delete=["_meta/wiki.toml"])
    with pytest.raises(SourceError) as exc:
        await make_tools(v2_remote, tmp_path).report()
    lines = str(exc.value).splitlines()  # the schema's reason may take several lines
    assert lines[0].startswith("the wiki check could not run: wiki-schema.toml: ")
    assert lines[-1].startswith("- error SETTINGS _meta/wiki.toml:1: _meta/wiki.toml: missing")


async def test_check_without_schema_still_reports_missing_settings(v2_remote, tmp_path):
    v2_remote.commit("bare", delete=["wiki-schema.toml", "_meta/wiki.toml"])
    item = (await make_tools(v2_remote, tmp_path).report()).items[0]
    assert "1 errors" in item.content and "SETTINGS" in item.content and "_meta/wiki.toml" in item.content
    assert item.meta["errors"] == 1


def test_page_path_normalizes():
    assert page_path("/garden//lavendel.md") == "garden/lavendel.md"
    assert page_path("./README.md") == "README.md"
    assert page_path("garden/a b c.md") == "garden/a b c.md"  # other spaces are ordinary text


@pytest.mark.parametrize(
    "path", [".git./x.md", "a/.git /x.md", ".Git. ./x.md", "GIT~1/x.md", ".git::$INDEX_ALLOCATION/x.md"]
)
def test_page_path_refuses_what_is_the_git_folder_on_windows(path):
    """Windows drops dots and spaces at the end, knows a short name and streams: refused on every system."""
    with pytest.raises(SourceError, match="invalid page path"):
        page_path(path)


@pytest.mark.parametrize("path", [".github/x.md", "git/x.md", "Dr. No./x.md", "legit~1/x.md", ".git.md", "git~1.md"])
def test_page_path_takes_names_like_the_git_folder(path):
    assert page_path(path) == path


@pytest.mark.parametrize("path", ["..\\..\\x.md", "garden\\x.md", "C:/Users/x/a.md", "garden/D:/a.md", "c:a.md"])
def test_page_path_refuses_what_leaves_the_wiki_on_windows(path):
    """Windows takes a backslash as a separator and a drive as another root: refused on every system."""
    with pytest.raises(SourceError, match="invalid page path"):
        page_path(path)


def test_capabilities(remote, tmp_path, make_semantic):
    plain = {c.name: c for c in make_tools(remote, tmp_path).capabilities()}
    assert list(plain) == [
        "facts_wiki_search", "facts_wiki_read", "facts_wiki_list", "facts_wiki_check", "facts_wiki_history",
    ]
    assert {c.scope for c in plain.values()} == {"facts_wiki:read"}
    assert [c.timeout for c in plain.values()] == [20, 35, 20, 45, 60]
    hybrid = make_tools(remote, tmp_path, make_semantic()).capabilities()
    assert hybrid[0].timeout == 15 + 2 * 10 + 5
    assert "semantic" in hybrid[0].description and "semantic" not in plain["facts_wiki_search"].description


def test_search_and_list_name_the_entry_pages(remote, tmp_path):
    texts = {c.name: c.description for c in make_tools(remote, tmp_path).capabilities()}
    hint = "Overview first: read the wiki's INDEX.md or README.md with facts_wiki_read, if it has one. "
    assert texts["facts_wiki_search"].startswith(hint) and texts["facts_wiki_list"].startswith(hint)
    assert not any(hint in texts[n] for n in ("facts_wiki_read", "facts_wiki_check", "facts_wiki_history"))


@pytest.fixture
def htools(history_remote, tmp_path, utc_tz):
    return make_tools(history_remote, tmp_path)


async def test_read_at_a_date_follows_the_old_name(htools, history_remote):
    ids = history_remote.ids
    env = await htools.read("howto/guide.md", at="2026-11-02")
    item = env.items[0]
    assert item.ref == "guide.md" and "Use caddy for TLS." in item.content and item.url is None
    assert (item.meta["commit"], item.meta["version_date"]) == (ids["H3"][:10], "2026-11-02 16:00")
    assert [(w.code, w.message) for w in env.warnings] == [
        ("moved", f"howto/guide.md → guide.md (at {ids['H3'][:10]})"),
        (
            "historical",
            f"version of 2026-11-02 16:00 (commit {ids['H3'][:10]}), not the current page; the current page differs",
        ),
    ]


async def test_read_at_a_commit_and_a_deleted_page(htools, history_remote):
    ids = history_remote.ids
    env = await htools.read("notes/x.md", at=ids["H1"][:10])
    assert env.items[0].content.endswith("nginx notes\n")
    assert env.warnings[-1].message.endswith("the page no longer exists at this path")
    same = await htools.read("notes/größe.md", at="2026-11-01")
    assert same.warnings[-1].message.endswith("the current page is the same")


async def test_read_at_keeps_the_old_draft_status(htools):
    item = (await htools.read("guide.md", at="2026-11-01")).items[0]
    assert (item.trust, item.trust_reason) == (Trust.UNVERIFIED, "draft")


async def test_read_at_today_is_a_normal_read(htools):
    env = await htools.read("howto/guide.md", at="2030-01-01")
    assert env.items[0].url is not None and all(w.code != "historical" for w in env.warnings)


@pytest.mark.parametrize(
    ("path", "at", "message"),
    [
        (
            "howto/guide.md",
            "2026-10-31",
            "no version on or before 2026-10-31: the wiki's first commit is of 2026-11-01",
        ),
        ("howto/guide.md", "yesterday", "at must be a date (YYYY-MM-DD) or a commit id (7 to 40 hex characters)"),
        ("howto/never.md", "2026-11-01", "page did not exist at 2026-11-01 12:00 ({H1}): howto/never.md"),
        (
            "howto/later.md",
            "2026-11-01",
            "page did not exist at 2026-11-01 12:00 ({H1}): howto/later.md; its first version is of 2026-11-04 12:00",
        ),
        ("link.md", "2026-11-01", "page did not exist at 2026-11-01 12:00 ({H1}): link.md"),
    ],
)
async def test_read_at_errors(htools, history_remote, path, at, message):
    with pytest.raises(SourceError) as exc:
        await htools.read(path, at=at)
    assert str(exc.value) == message.format(H1=history_remote.ids["H1"][:10])


async def test_read_at_with_an_outdated_path_follows_later_renames(htools, history_remote):
    h7 = history_remote.ids["H7"][:10]
    env = await htools.read("guide.md", at="2026-11-05")
    assert env.items[0].ref == "howto/guide.md"
    assert [(w.code, w.message) for w in env.warnings] == [
        ("moved", f"guide.md → howto/guide.md (at {h7})"),
        (
            "historical",
            f"version of 2026-11-05 12:00 (commit {h7}), not the current page; "
            "the current page is at howto/guide.md and is the same",
        ),
    ]


async def test_read_at_names_where_the_current_page_lives(htools):
    env = await htools.read("guide.md", at="2026-11-02")
    assert env.items[0].ref == "guide.md"
    assert [w.code for w in env.warnings] == ["historical"]
    assert env.warnings[0].message.endswith("the current page is at howto/guide.md and differs")


async def test_read_at_a_reused_name_names_no_other_page(empty_remote, tmp_path, utc_tz):
    r = empty_remote
    r.commit("add x", {"x.md": "# X\n\n## Body\nfirst page\n"}, when="2026-11-01T12:00:00+00:00")
    r.rename("x.md", "y.md", when="2026-11-02T12:00:00+00:00", message="move x to y")
    new = r.commit("new x", {"x.md": "# Another X\n\nsecond page\n"}, when="2026-11-03T12:00:00+00:00")
    r.commit("drop x", delete=["x.md"], when="2026-11-04T12:00:00+00:00")
    tools = make_tools(r, tmp_path / "tools")
    second = await tools.read("x.md", at="2026-11-03")  # y.md is the first page, not this one
    assert second.items[0].content.endswith("second page\n")
    assert [(w.code, w.message) for w in second.warnings] == [
        (
            "historical",
            f"version of 2026-11-03 12:00 (commit {new[:10]}), not the current page; the page no longer exists at "
            "this path",
        ),
    ]
    first = await tools.read("x.md", at="2026-11-01")
    assert first.warnings[-1].message.endswith("the current page is at y.md and is the same")


@pytest.fixture
def moved_then_deleted(moved_then_deleted_remote, tmp_path, utc_tz):
    """Tools over `moved_then_deleted_remote`."""
    return make_tools(moved_then_deleted_remote, tmp_path / "tools")


async def test_read_at_follows_a_deleted_page_to_its_last_name(moved_then_deleted, moved_then_deleted_remote):
    edit = moved_then_deleted_remote.ids["edit"][:10]
    env = await moved_then_deleted.read("a.md", at="2026-11-03")
    assert env.items[0].ref == "b.md" and env.items[0].content.endswith("- extra\n")
    assert [(w.code, w.message) for w in env.warnings] == [
        ("moved", f"a.md → b.md (at {edit})"),
        (
            "historical",
            f"version of 2026-11-03 12:00 (commit {edit}), not the current page; the page no longer exists (last at "
            "b.md)",
        ),
    ]
    before = await moved_then_deleted.read("a.md", at="2026-11-01")
    assert before.items[0].ref == "a.md"
    assert before.warnings[-1].message.endswith("the page no longer exists (last at b.md)")


async def test_history_of_a_page_moved_and_then_deleted(moved_then_deleted, moved_then_deleted_remote):
    ids = {name: commit[:10] for name, commit in moved_then_deleted_remote.ids.items()}
    env = await moved_then_deleted.history("a.md", "", "", "", 10)
    assert [(i.ref, i.meta["pages"]) for i in env.items] == [
        (ids["delete"], "b.md (deleted)"),
        (ids["edit"], "b.md (modified)"),
        (ids["move"], "b.md (renamed from a.md)"),
        (ids["add"], "a.md (created)"),
    ]
    assert [(w.code, w.message) for w in env.warnings] == [("moved", "a.md → b.md")]
    text = await moved_then_deleted.history("a.md", "extra", "", "", 10)
    assert [(i.ref, i.meta["pages"]) for i in text.items] == [
        (ids["delete"], "b.md (text removed)"),
        (ids["edit"], "b.md (text added)"),
    ]
    assert [(w.code, w.message) for w in text.warnings] == [("moved", "a.md → b.md")]


async def test_history_tool_items(htools, history_remote):
    ids = history_remote.ids
    env = await htools.history("howto/guide.md", "", "", "", 2)
    assert [i.ref for i in env.items] == [ids["H7"][:10], ids["H3"][:10]]
    drop = env.items[1]
    assert drop.title == "drop the nginx line" and drop.url is None
    assert drop.meta == {
        "date": "2026-11-02 16:00", "author": "Test", "client": "pipeline", "pages": "guide.md (modified)",
    }
    assert drop.content.startswith("Summarised from chat 42.\n\n=== guide.md (modified)")
    assert "merged:\n- " in env.items[0].content
    assert [(w.code, w.message) for w in env.warnings] == [
        ("more", f"more entries: call again with until={ids['H3'][:10]}")
    ]


async def test_history_tool_old_name_and_text(htools, history_remote):
    env = await htools.history("guide.md", "", "", "", 10)
    assert env.warnings[0].message == "guide.md → howto/guide.md" and len(env.items) == 4
    env = await htools.history("", "caddy", "2026-11-06", "", 10)
    assert env.items == [] and env.warnings[-1].message == "no commit added or removed 'caddy' since 2026-11-06"


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (("howto/guide.md", "", "2026-11-06", "", 10), "no change of howto/guide.md since 2026-11-06"),
        (
            ("howto/guide.md", "postgres", "2026-11-02", "2026-11-04", 10),
            "no commit added or removed 'postgres' in howto/guide.md since 2026-11-02 until 2026-11-04",
        ),
    ],
    ids=["path", "text-and-path"],
)
async def test_history_tool_says_what_it_did_not_find(htools, args, message):
    env = await htools.history(*args)
    assert env.items == []
    assert [(w.code, w.message) for w in env.warnings] == [("nothing_found", message)]


async def test_read_at_a_version_that_is_no_utf8_text_is_an_error(empty_remote, tmp_path, utc_tz):
    r = empty_remote
    (r.work / "x.md").write_bytes("# Größe\n".encode("latin-1"))
    latin = r.commit("latin-1 page", when="2026-11-01T12:00:00+00:00")
    r.commit("the page as UTF-8", {"x.md": "# Größe\n"}, when="2026-11-02T12:00:00+00:00")
    with pytest.raises(SourceError) as exc:
        await make_tools(r, tmp_path / "tools").read("x.md", at=latin[:10])
    assert str(exc.value) == "page not readable: x.md"


async def test_history_tool_pages_with_until_commit_and_budget(htools, history_remote, monkeypatch):
    ids = history_remote.ids
    env = await htools.history("howto/guide.md", "", "", ids["H7"][:10], 10)
    assert ids["H7"][:10] not in [i.ref for i in env.items] and env.items
    with pytest.raises(SourceError, match="commit not found"):
        await htools.history("howto/guide.md", "", "", "0" * 12, 10)
    monkeypatch.setattr("thalamus.sources.wiki.history.ANSWER_LINES", 1)
    for path, text, label in [("howto/guide.md", "", "guide.md (modified)"), ("", "nginx", "guide.md (text removed)")]:
        newer, entry = (await htools.history(path, text, "", "", 10)).items[:2]  # the newest entry keeps its diff
        assert "diff left out" not in newer.content and entry.content.endswith(
            "(diff left out: the answer is full. For this entry with its diff, call facts_wiki_history again with the "
            f"same arguments but until={newer.ref} and limit=1; for a whole page as it was then, facts_wiki_read with "
            f"at={entry.ref})"
        )
        alone = await htools.history(path, text, "", newer.ref, 1)
        assert [i.ref for i in alone.items] == [entry.ref] and f"=== {label}" in alone.items[0].content


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (("", "", "", "", 10), "give path, text or both"),
        (("", "ng", "", "", 10), "text must be one line of 3 to 200 characters"),
        (("", "a\nb", "", "", 10), "text must be one line of 3 to 200 characters"),
        (("", "a\rbc", "", "", 10), "text must be one line of 3 to 200 characters"),
        (("", "ab\u200bc", "", "", 10), "text must be one line of 3 to 200 characters"),  # a format character
        (("", "x" * 201, "", "", 10), "text must be one line of 3 to 200 characters"),
        (("howto/guide.md", "", "abcdef1", "", 10), "since must be a date (YYYY-MM-DD)"),
        (
            ("howto/guide.md", "", "", "soon", 10),
            "until must be a date (YYYY-MM-DD) or a commit id (7 to 40 hex characters)",
        ),
        (("../x.md", "", "", "", 10), "invalid page path: '../x.md' (expected a .md path inside the wiki)"),
    ],
)
async def test_history_tool_rejects_bad_input(htools, args, message):
    with pytest.raises(SourceError) as exc:
        await htools.history(*args)
    assert str(exc.value) == message


async def test_history_tool_names_an_earlier_page_of_the_same_name(reused_name_remote, tmp_path, utc_tz):
    add, edit, drop, restore = (reused_name_remote.ids[k][:10] for k in ("add", "edit", "drop", "restore"))
    tools = make_tools(reused_name_remote, tmp_path / "tools")
    notice = (
        "earlier_page",
        f"x.md was created again in {restore} (2026-11-04 12:00); an earlier page had this name: call again with "
        f"until={restore}",
    )
    env = await tools.history("x.md", "", "", "", 10)
    assert [(i.ref, i.meta["pages"]) for i in env.items] == [(restore, "x.md (created)")]
    assert [(w.code, w.message) for w in env.warnings] == [notice]
    text = await tools.history("x.md", "edited", "", "", 10)
    assert [(i.ref, i.meta["pages"]) for i in text.items] == [(restore, "x.md (text added)")]
    assert [(w.code, w.message) for w in text.warnings] == [notice]
    earlier = await tools.history("x.md", "", "", restore, 10)
    assert [(i.ref, i.meta["pages"]) for i in earlier.items] == [
        (drop, "x.md (deleted)"),
        (edit, "x.md (modified)"),
        (add, "x.md (created)"),
    ]
    assert earlier.warnings == []
