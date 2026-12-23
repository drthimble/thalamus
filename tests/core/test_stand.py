import asyncio
import logging
import os
from datetime import UTC
from pathlib import Path

import pytest

from fakes import WhoAmISource
from thalamus.core import stand as stand_module
from thalamus.core.access import GRANT, Grant, TomlClients, hash_token
from thalamus.core.capability import Capability
from thalamus.core.config import ConfigError
from thalamus.core.envelope import Envelope, Item, Trust
from thalamus.core.privacy import log_queries
from thalamus.core.routing import Route
from thalamus.core.source import SourceError, cancel
from thalamus.core.stand import Live, Notice, rights_warnings

HERMES = hash_token("tok-hermes")
LAPTOP = hash_token("tok-laptop")
REPO = 'web_url = "https://g.x/a/{n}"\nforge = "forgejo"\n'


def wiki_block(name, **extra):
    lines = "".join(f'{key} = "{value}"\n' for key, value in extra.items())
    return f"[wikis.{name}]\n" + REPO.format(n=name) + lines


def own_file(*, include=True, hermes=("team", "alpha"), extra=""):
    read = ", ".join(f'"{name}"' for name in hermes)
    return (
        ('include = ["spine.toml"]\n\n' if include else "")
        + wiki_block("facts")
        + '\n[sources.alpha]\nwiki = "facts"\npurpose = "Alpha."\n'
        + f'\n[clients.hermes]\ntoken_sha256 = "{HERMES}"\nread = [{read}]\n'
        + f'\n[clients.laptop]\ntoken_sha256 = "{LAPTOP}"\nread = ["@all"]\n'
        + extra
    )


class Instance(WhoAmISource):
    """A built source: `<name>_whoami` plus one `<name>_<verb>` per extra verb; records start and stop."""

    def __init__(self, name, purpose, events, verbs):
        super().__init__(name)
        self.purpose, self.events, self.verbs = purpose, events, verbs

    def capabilities(self):
        caps = super().capabilities()
        handler = caps[0].handler
        return caps + [Capability(f"{self.name}_{v}", "Verb.", f"{self.name}:read", handler, 1.0) for v in self.verbs]

    async def search_hits(self, query: str) -> Envelope:
        if f"hold {self.name}" in query:
            self.entered.set()
            await self.release.wait()
        self.events.append(("searched", self))
        return Envelope(self.name, self.trust, items=[Item(ref="hit", content=query)])

    async def start(self):
        self.events.append(("start", self))
        await super().start()

    async def stop(self):
        self.events.append(("stop", self))
        await super().stop()


class Builders:
    """The `builders` for Live: wiki sources offer `<name>_read`, Hindsight sources `<name>_pages_read`."""

    def __init__(self):
        self.built: list[str] = []
        self.events: list[tuple[str, Instance]] = []
        self.instances: dict[str, list[Instance]] = {}
        self.fail: set[str] = set()
        self.tokens: dict[str, list[str | None]] = {}  # the token each build read, per source

    def builders(self):
        return {
            "wiki": lambda name, section, app: self.build(name, section, ("read",)),
            "hindsight": lambda name, section, app: self.build(name, section, ("pages_read",)),
        }

    def build(self, name, section, verbs):
        self.built.append(name)
        if name in self.fail:
            raise ConfigError(f"source {name!r}: broken")
        token = None
        if file := section.get("token_file"):  # read at build time, as the real builders do
            token = Path(file).read_text(encoding="utf-8").strip() if Path(file).is_file() else ""
            if not token:
                raise ConfigError(f"source {name!r}: token missing")
        self.tokens.setdefault(name, []).append(token)
        instance = Instance(name, section["purpose"], self.events, verbs)
        self.instances.setdefault(name, []).append(instance)
        return instance


@pytest.fixture
def fake():
    return Builders()


@pytest.fixture
def files(tmp_path):
    """(own, spine): the own file with alpha and two clients, Spine's file with the wiki `team`."""
    own, spine = tmp_path / "kp.toml", tmp_path / "spine.toml"
    own.write_text(own_file(), encoding="utf-8")
    spine.write_text(wiki_block("team"), encoding="utf-8")
    return own, spine.resolve()


@pytest.fixture
async def started(fake):
    """Factory: `await started(path, **kwargs)` -> a started Live on the fake builders; closed after the test."""
    lives, watchers = [], []

    async def start(path, watch=False, **kwargs):
        live = await Live.start(
            path, access=lambda s: TomlClients(s.config.clients), env={}, builders=fake.builders(), **kwargs
        )
        lives.append(live)
        if watch:
            watchers.append(asyncio.create_task(live.watch()))
        return live

    yield start
    for task in watchers:
        await cancel(task)
    for live in lives:
        await live.close()


async def until(predicate, timeout=1.0):
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.005)


async def test_start_builds_and_starts(files, fake, started):
    live = await started(files[0])
    stand = live.current
    assert list(stand.sources) == ["alpha", "team"]  # own first
    assert [event for event, _ in fake.events] == ["start", "start"]
    assert stand.specs["team"].origin is not None and stand.specs["alpha"].origin is None
    assert not stand.info["alpha"].writable
    assert stand.purposes({"alpha"}) == [("alpha", Trust.CURATED, "Alpha.", "wiki")]
    assert stand.routes({"alpha"}, {}) == [Route("alpha", Trust.CURATED, "wiki", ("alpha_whoami", "alpha_read"))]
    fake.instances["alpha"][0].entry_page = "INDEX.md"  # read through the guard
    assert stand.routes({"alpha"}, {})[0].entry == "INDEX.md"
    fake.instances["alpha"][0].entry_trust = Trust.SELECTED  # e.g. Spine's INDEX.md
    assert stand.routes({"alpha"}, {"alpha": Trust.SELECTED.rank})[0].entry == "INDEX.md"
    assert stand.routes({"alpha"}, {"alpha": Trust.CURATED.rank})[0].entry is None  # max_trust cannot read it
    assert stand.specs["team"].origin == files[1] and stand.included[files[1]].path == files[1]
    assert stand.warnings == () and live.notices == []
    assert live.access.verify("tok-hermes").user == "hermes"


async def test_switched_at_moves_on_reload(files, started):
    live = await started(files[0])
    first = live.switched_at
    assert first.tzinfo is UTC
    files[0].write_text(own_file(hermes=("alpha",)), encoding="utf-8")
    assert await live.reload() is True
    assert live.switched_at > first


async def test_unchanged_source_is_reused(files, fake, started):
    live = await started(files[0])
    before = live.current
    files[0].write_text(own_file(hermes=("alpha",)), encoding="utf-8")  # only the rights change
    assert await live.reload() is True
    assert live.current is not before
    assert live.current.sources["alpha"] is before.sources["alpha"]
    assert live.current.sources["team"] is before.sources["team"]
    assert fake.built == ["alpha", "team"]
    assert [event for event, _ in fake.events] == ["start", "start"]  # not restarted, not stopped


async def test_new_include_source_appears(files, fake, started):
    live = await started(files[0])
    files[1].write_text(wiki_block("team") + wiki_block("x"), encoding="utf-8")
    assert await live.reload() is True
    assert "x" in live.current.sources and live.current.sources["x"].started
    assert live.current.specs["x"].origin is not None and fake.built == ["alpha", "team", "x"]


async def test_removed_source_is_stopped_and_noticed(files, fake, started, caplog):
    live = await started(files[0])
    team, = fake.instances["team"]
    files[1].write_text("", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        assert await live.reload() is True
    assert "team" not in live.current.sources and team.stopped
    notice = Notice("team", files[1], ("hermes",))  # laptop reads it only through @all
    assert live.notices == [notice]
    assert f"team removed ({files[1]}), granted to hermes" in caplog.text
    assert live.current.warnings == ()  # rights warnings are not part of a Stand: the app changes rights without one
    assert any("hermes" in w and "team" in w for w in rights_warnings(live.access, live.current.info))
    assert "rights of 'hermes' name sources that are missing or not writable: team" in caplog.text


def test_notice_reads_in_english():
    file = Path("/x/spine.toml")
    assert str(Notice("team", file, ("a", "b"))) == f"team removed ({file}), granted to a, b"
    assert str(Notice("alpha", None, ())) == "alpha removed (own file)"


async def test_removed_own_source_is_noticed(files, started):
    live = await started(files[0])
    files[0].write_text(own_file().replace('[sources.alpha]\nwiki = "facts"', '[sources.beta]\nwiki = "facts"'))
    assert await live.reload() is True
    assert live.notices == [Notice("alpha", None, ("hermes",))]


async def test_changed_source_drains_first(files, fake, started):
    live = await started(files[0])
    old = live.current.sources["team"]
    old_instance, = fake.instances["team"]
    whoami = old.capabilities()[0].handler
    call = asyncio.create_task(whoami("x", hold=True))
    await asyncio.sleep(0)
    files[1].write_text(wiki_block("team", branch="dev"), encoding="utf-8")  # a new fingerprint
    reloading = asyncio.create_task(live.reload())
    async with asyncio.timeout(1):  # new calls go through until reload() starts draining `team`
        while True:
            try:
                await whoami("y")
            except SourceError as exc:
                assert str(exc) == "team is being reconfigured; try again in a moment"
                break
            await asyncio.sleep(0.005)
    assert not reloading.done() and live.current.sources["team"] is old  # the old state stays current meanwhile
    assert len(fake.instances["team"]) == 2 and not fake.instances["team"][1].started
    alpha = live.current.sources["alpha"].capabilities()[0].handler
    assert (await alpha("z")).items[0].ref == "who"  # the other sources work normally
    old_instance.release.set()
    assert await reloading is True
    assert (await call).items[0].ref == "who"  # the running call ended normally
    new_instance = fake.instances["team"][1]
    events = fake.events
    assert events.index(("stop", old_instance)) < events.index(("start", new_instance))
    assert live.current.sources["team"] is not old and live.current.sources["team"].started


async def test_removed_client_is_refused_while_a_source_drains(files, fake, started):
    live = await started(files[0])
    old_instance, = fake.instances["team"]
    call = asyncio.create_task(live.current.sources["team"].capabilities()[0].handler("x", hold=True))
    await asyncio.sleep(0)
    laptop = f'\n[clients.laptop]\ntoken_sha256 = "{LAPTOP}"\nread = ["@all"]\n'
    files[0].write_text(own_file().replace(laptop, ""), encoding="utf-8")
    files[1].write_text(wiki_block("team", branch="dev"), encoding="utf-8")  # `team` drains behind its call
    reloading = asyncio.create_task(live.reload())
    await until(lambda: live.access.verify("tok-laptop") is None)
    assert not reloading.done() and live.access.verify("tok-hermes").user == "hermes"
    old_instance.release.set()
    assert await reloading is True
    await call


async def test_broken_include_keeps_last_good(files, fake, started):
    live = await started(files[0])
    before = live.current
    files[1].write_text('[wikis.team]\nweb_url = "https://g.x/a/te', encoding="utf-8")  # halfway written
    assert await live.reload() is True
    assert live.current.sources == before.sources and fake.built == ["alpha", "team"]
    warning, = live.current.warnings
    assert str(files[1]) in warning and "keeping its last good read" in warning
    assert live.notices == []


async def test_broken_own_file_keeps_last_good(files, started, caplog):
    live = await started(files[0])
    before = live.current
    files[0].write_text("[sources.alpha\n", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        assert await live.reload() is False
    assert live.current is before and live.access is not None
    assert "keeping the last good state" in caplog.text


async def test_last_error_set_and_cleared(files, started):
    live = await started(files[0])
    assert live.last_error is None
    files[0].write_text("[sources.alpha\n", encoding="utf-8")
    assert await live.reload() is False
    assert live.last_error is not None and live.last_error.startswith(f"invalid TOML in {files[0].resolve()}: ")
    files[0].write_text(own_file(), encoding="utf-8")
    assert await live.reload() is True
    assert live.last_error is None


async def test_last_error_of_an_unexpected_failure_names_only_the_type(files, started, monkeypatch):
    live = await started(files[0])

    def broken(*args, **kwargs):
        raise RuntimeError("secret value")

    monkeypatch.setattr(stand_module, "read_includes", broken)
    assert await live.reload() is False
    assert live.last_error == "reading failed: RuntimeError"


async def test_live_without_clients_starts(files, started):
    files[0].write_text(own_file() + "\n[clients.x]\nnot_a_key = 1\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="not_a_key"):
        await started(files[0])
    live = await started(files[0], clients=False)
    assert live.current.config.clients == {} and "alpha" in live.current.sources
    assert await live.reload() is True  # a reload skips them too
    assert live.current.config.clients == {}


async def test_invalid_override_keeps_last_good(files, fake, started, caplog):
    live = await started(files[0])
    before = live.current
    files[0].write_text(own_file(extra='\n[sources.team]\ntrust = "bogus"\n'), encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        assert await live.reload() is False
    assert live.current is before and fake.built == ["alpha", "team"]
    assert "source 'team' trust must be one of" in caplog.text and "bogus" not in caplog.text


async def test_broken_own_file_at_start_refuses(files, started):
    files[0].write_text("[sources.alpha\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        await started(files[0])


async def test_missing_include_at_start_starts(files, started):
    files[1].unlink()
    live = await started(files[0], watch=True, interval=0.02)
    assert list(live.current.sources) == ["alpha"]
    assert any("included file not found" in w for w in live.current.warnings)
    files[1].write_text(wiki_block("team"), encoding="utf-8")
    await until(lambda: "team" in live.current.sources)
    assert live.current.sources["team"].started


async def test_included_tool_collision_drops_included(tmp_path, started):
    own = tmp_path / "kp.toml"
    own.write_text(
        'include = ["spine.toml"]\n[hindsight.mini]\nurl = "http://h:8888"\n'
        '[sources.hindsight]\nhindsight = "mini"\nbank = "b"\npurpose = "Memory."\n',
        encoding="utf-8",
    )
    (tmp_path / "spine.toml").write_text(wiki_block("hindsight_pages"), encoding="utf-8")
    live = await started(own)
    assert list(live.current.sources) == ["hindsight"]
    warning, = live.current.warnings
    assert "hindsight_pages" in warning and "'hindsight_pages_read'" in warning and "'hindsight'" in warning


async def test_own_tool_collision_refuses(tmp_path, started):
    own = tmp_path / "kp.toml"
    own.write_text(
        wiki_block("facts") + '[hindsight.mini]\nurl = "http://h:8888"\n'
        '[sources.hindsight]\nhindsight = "mini"\nbank = "b"\npurpose = "Memory."\n'
        '[sources.hindsight_pages]\nwiki = "facts"\npurpose = "Pages."\n',
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="'hindsight_pages_read'"):
        await started(own)


async def test_derived_build_error_is_a_warning(files, fake, started):
    fake.fail = {"team"}
    live = await started(files[0])
    assert list(live.current.sources) == ["alpha"]
    assert any("source 'team': broken" in w for w in live.current.warnings)


async def test_own_build_error_refuses_start(files, fake, started):
    fake.fail = {"alpha"}
    with pytest.raises(ConfigError, match="source 'alpha': broken"):
        await started(files[0])


async def test_duplicate_token_hash_is_an_own_error(files, started):
    live = await started(files[0])
    before = live.current
    files[0].write_text(own_file().replace(LAPTOP, HERMES), encoding="utf-8")
    assert await live.reload() is False
    assert live.current is before


async def test_derived_source_named_memory_is_dropped_with_search_all(files, started):
    search = '\n[semantic]\nembed_url = "http://tei/v1/embeddings"\nrerank_url = "http://tei/v1/rerank"\n'
    search += '\n[search_all]\npurpose = "Everything."\n'
    files[0].write_text(own_file(extra=search), encoding="utf-8")
    files[1].write_text(wiki_block("team") + wiki_block("memory"), encoding="utf-8")
    live = await started(files[0])
    assert list(live.current.sources) == ["alpha", "team"]
    assert any("'memory'" in w and "memory_search_all" in w for w in live.current.warnings)
    wrappers = list(live.current.sources.values())
    assert live.current.search_all.sources == wrappers  # memory_search_all asks the guarded sources


async def test_old_search_all_closes_after_switch(files, started):
    search = '\n[semantic]\nembed_url = "http://tei/v1/embeddings"\nrerank_url = "http://tei/v1/rerank"\n'
    search += '\n[search_all]\npurpose = "Everything."\n'
    files[0].write_text(own_file(extra=search), encoding="utf-8")
    live = await started(files[0])
    old = live.current.search_all
    files[1].write_text(wiki_block("team") + wiki_block("x"), encoding="utf-8")
    assert await live.reload() is True
    assert live.current.search_all is not old and len(live.current.search_all.sources) == 3
    await asyncio.sleep(0.01)  # it closes in the background once its running searches end (none here)
    with pytest.raises(SourceError, match="memory is being reconfigured"):
        await old.search("apple tree")


async def test_search_all_across_a_swap_ends_before_the_old_instance_stops(files, fake, started, monkeypatch):
    search = '\n[semantic]\nembed_url = "http://tei/v1/embeddings"\nrerank_url = "http://tei/v1/rerank"\n'
    search += '\n[search_all]\npurpose = "Everything."\n'
    files[0].write_text(own_file(extra=search), encoding="utf-8")
    live = await started(files[0])
    search_all = live.current.search_all

    async def rerank(query, texts, timeout):
        return [1.0] * len(texts)

    monkeypatch.setattr(search_all.tei, "rerank", rerank)
    old_instance, = fake.instances["team"]
    GRANT.set(Grant(write=frozenset(), unknown=frozenset(), limits=dict.fromkeys(("alpha", "team"), len(Trust))))
    searching = asyncio.create_task(search_all.search("hold team"))
    await old_instance.entered.wait()
    files[1].write_text(wiki_block("team", branch="dev"), encoding="utf-8")
    reloading = asyncio.create_task(live.reload())
    await until(lambda: len(fake.instances["team"]) == 2)  # the new instance is built; the old one drains
    assert not reloading.done() and not old_instance.stopped
    old_instance.release.set()
    envelope = await searching
    assert await reloading is True
    assert sorted(item.meta["source"] for item in envelope.items) == ["alpha", "team"]
    assert fake.events.index(("searched", old_instance)) < fake.events.index(("stop", old_instance))


async def test_reloads_are_serialized(files, fake, started):
    live = await started(files[0])
    old_instance, = fake.instances["team"]
    call = asyncio.create_task(live.current.sources["team"].capabilities()[0].handler("x", hold=True))
    await asyncio.sleep(0)
    files[1].write_text(wiki_block("team", branch="dev") + wiki_block("x"), encoding="utf-8")
    first, second = asyncio.create_task(live.reload()), asyncio.create_task(live.reload())
    await asyncio.sleep(0.01)  # the first drains `team`; the second must wait for it
    old_instance.release.set()
    assert await first is True and await second is True
    await call
    assert fake.built.count("team") == 2 and fake.built.count("x") == 1


async def test_reload_finishes_when_its_caller_is_cancelled(files, fake, started):
    live = await started(files[0])
    old_instance, = fake.instances["team"]
    call = asyncio.create_task(live.current.sources["team"].capabilities()[0].handler("x", hold=True))
    await asyncio.sleep(0)
    files[1].write_text(wiki_block("team", branch="dev"), encoding="utf-8")
    reloading = asyncio.create_task(live.reload())
    await asyncio.sleep(0.01)
    await cancel(reloading)  # e.g. the request that saved the file went away
    old_instance.release.set()
    await call
    await until(lambda: live.current.sources["team"].started and len(fake.instances["team"]) == 2)
    assert old_instance.stopped


async def test_watch_picks_up_change(files, started):
    live = await started(files[0], watch=True, interval=0.02)
    files[1].write_text(wiki_block("team") + wiki_block("x"), encoding="utf-8")
    await until(lambda: "x" in live.current.sources)


def rotate(path, value):
    """Replace `path` atomically under its old modification time, as a secret manager may."""
    mtime = path.stat().st_mtime_ns
    temp = path.with_name(path.name + ".new")
    temp.write_text(value, encoding="utf-8")
    os.utime(temp, ns=(mtime, mtime))
    os.replace(temp, path)


def secret(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")
    return path


def own_with_token(tmp_path):
    """(own, secret): wiki connection `facts` with a relative token_file, source alpha on it; token "tok-old"."""
    own = tmp_path / "kp.toml"
    own.write_text(
        wiki_block("facts", token_file="secrets/facts") + '[sources.alpha]\nwiki = "facts"\npurpose = "Alpha."\n',
        encoding="utf-8",
    )
    return own, secret(tmp_path / "secrets" / "facts", "tok-old")


async def test_rotated_token_file_rebuilds_on_watch(tmp_path, fake, started):
    own, token = own_with_token(tmp_path)
    live = await started(own, watch=True, interval=0.02)
    token.write_text("tok-newer", encoding="utf-8")  # in place, another length
    await until(lambda: fake.tokens["alpha"] == ["tok-old", "tok-newer"])
    assert fake.instances["alpha"][0].stopped and live.current.sources["alpha"].started


async def test_same_length_token_replaced_atomically_rebuilds(tmp_path, fake, started):
    own, token = own_with_token(tmp_path)
    await started(own, watch=True, interval=0.02)
    rotate(token, "tok-new")
    await until(lambda: fake.tokens["alpha"] == ["tok-old", "tok-new"])


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="chmod 0 does not block reading here")
async def test_token_file_made_readable_builds_the_source(files, fake, started):
    files[1].write_text(wiki_block("team", token_file="team-token"), encoding="utf-8")
    secret(files[1].parent / "team-token", "tok-team").chmod(0o000)
    live = await started(files[0], watch=True, interval=0.02)
    assert "team" not in live.current.sources
    (files[1].parent / "team-token").chmod(0o600)  # changes only the change time
    await until(lambda: "team" in live.current.sources)
    assert fake.tokens["team"] == ["tok-team"]


async def test_reload_logs_the_sources_built_anew(files, started, caplog):
    live = await started(files[0])
    with caplog.at_level(logging.INFO, logger="thalamus.core.stand"):
        assert await live.reload()  # nothing changed: everything carries over, no line
        files[1].write_text(wiki_block("team", branch="dev") + wiki_block("x"), encoding="utf-8")
        assert await live.reload()
    assert [r.getMessage() for r in caplog.records if r.levelno == logging.INFO] == ["reloaded: rebuilt team, x"]


async def test_unchanged_token_file_reuses_the_source(tmp_path, fake, started):
    live = await started(own_with_token(tmp_path)[0])
    assert await live.reload()
    assert fake.built.count("alpha") == 1


async def test_rotated_connection_token_rebuilds_every_user(tmp_path, fake, started):
    own = tmp_path / "kp.toml"
    own.write_text(
        wiki_block("facts") + '[hindsight.mini]\nurl = "http://h:8888"\ntoken_file = "secrets/mini"\n'
        '[sources.a]\nhindsight = "mini"\nbank = "a"\npurpose = "A."\n'
        '[sources.b]\nhindsight = "mini"\nbank = "b"\npurpose = "B."\n'
        '[sources.w]\nwiki = "facts"\npurpose = "W."\n',
        encoding="utf-8",
    )
    token = secret(tmp_path / "secrets" / "mini", "tok-one")
    live = await started(own)
    rotate(token, "tok-two")
    assert await live.reload()
    assert fake.tokens["a"] == fake.tokens["b"] == ["tok-one", "tok-two"]
    assert fake.built.count("w") == 1  # the source without a token file carries over


async def test_token_file_that_appears_later_builds_the_source(files, fake, started):
    files[1].write_text(wiki_block("team", token_file="team-token"), encoding="utf-8")
    live = await started(files[0], watch=True, interval=0.02)
    assert "team" not in live.current.sources
    assert any("source 'team': token missing" in w for w in live.current.warnings)
    await asyncio.sleep(0.1)
    assert fake.built.count("team") == 1  # watched while skipped, but no reload while nothing changes
    (files[1].parent / "team-token").write_text("tok-team", encoding="utf-8")
    await until(lambda: "team" in live.current.sources)
    assert fake.tokens["team"] == ["tok-team"]


async def test_rotated_semantic_token_rebuilds(tmp_path, fake, started):
    own = tmp_path / "kp.toml"
    own.write_text(
        wiki_block("facts") + '[sources.alpha]\nwiki = "facts"\npurpose = "Alpha."\n'
        '\n[semantic]\nembed_url = "http://tei/v1/embeddings"\nembed_token_file = "secrets/embed"\n'
        'rerank_url = "http://tei/v1/rerank"\n',
        encoding="utf-8",
    )
    embed = secret(tmp_path / "secrets" / "embed", "emb-old")
    live = await started(own)
    rotate(embed, "emb-new")
    assert await live.reload()
    assert fake.built.count("alpha") == 2


async def test_token_file_with_a_nul_byte_skips_only_its_source(files, fake, started):
    files[1].write_text(wiki_block("team") + 'token_file = "a\\u0000b"\n', encoding="utf-8")
    live = await started(files[0])
    assert list(live.current.sources) == ["alpha"]
    assert any("source 'team'" in w for w in live.current.warnings)
    assert await live.reload()


async def test_non_string_semantic_token_file_is_a_semantic_error(files, started):
    search = '\n[semantic]\nembed_url = "http://tei/v1/embeddings"\nembed_token_file = 5\n'
    search += 'rerank_url = "http://tei/v1/rerank"\n\n[search_all]\npurpose = "Everything."\n'
    files[0].write_text(own_file(extra=search), encoding="utf-8")
    with pytest.raises(ConfigError, match=r"^\[semantic\]"):
        await started(files[0])


async def test_include_finished_after_its_read_is_reloaded(files, started, monkeypatch):
    read_includes = stand_module.read_includes

    def read_then_finish(config, previous):  # Spine finishes the file right after Thalamus read it
        found = read_includes(config, previous)
        files[1].write_text(wiki_block("team") + wiki_block("x"), encoding="utf-8")
        monkeypatch.setattr(stand_module, "read_includes", read_includes)
        return found

    monkeypatch.setattr(stand_module, "read_includes", read_then_finish)
    live = await started(files[0], watch=True, interval=0.01)
    assert list(live.current.sources) == ["alpha", "team"]
    await until(lambda: "x" in live.current.sources)


async def test_watch_does_not_repeat_a_failed_reload(files, started, monkeypatch):
    live = await started(files[0])
    files[0].write_text("[sources.alpha\n", encoding="utf-8")
    reloads, rounds = [], []
    reload, stamps = live.reload, live._stamps

    async def counted_reload():
        reloads.append(await reload())
        return reloads[-1]

    def counted_stamps(*args):
        rounds.append(1)
        return stamps(*args)

    monkeypatch.setattr(live, "reload", counted_reload)
    monkeypatch.setattr(live, "_stamps", counted_stamps)
    monkeypatch.setattr(live, "interval", 0.005)
    task = asyncio.create_task(live.watch())
    try:
        await until(lambda: len(rounds) >= 6)
    finally:
        await cancel(task)
    assert reloads == [False]


async def test_close_stops_every_source(files, fake, started):
    live = await started(files[0])
    await live.close()
    assert all(instance.stopped for instances in fake.instances.values() for instance in instances)
    with pytest.raises(SourceError, match="alpha is being reconfigured"):
        await live.current.sources["alpha"].capabilities()[0].handler("x")


async def test_switch_sets_log_queries(files, started):
    own, _ = files
    own.write_text(own_file(extra="\n[server]\nlog_queries = true\n"), encoding="utf-8")
    live = await started(own)
    assert log_queries()
    own.write_text(own_file(extra="\n[server]\nlog_queries = false\n"), encoding="utf-8")
    assert await live.reload()
    assert not log_queries()
