"""The live state (spec §5.7): the loaded config with its built, started sources. A Stand never changes; a change of
the own or an included file makes a new one, as does a change of a token file: a builder reads its token at build
time, so a rotated token rebuilds the sources that use it. Unchanged sources carry over as they are; changed and
removed ones drain behind their guard and stop before the new instances start and the new Stand is published.
Whatever goes wrong, the last good Stand stays: only an error of the own file at start stops Thalamus."""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Callable, Collection, Coroutine, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from thalamus.core.access import AccessStore, SourceInfo, resolve_rights
from thalamus.core.config import AppConfig, ConfigError, load_config
from thalamus.core.envelope import Trust
from thalamus.core.guard import Guard, guarded
from thalamus.core.include import Included
from thalamus.core.privacy import exc_info, set_log_queries
from thalamus.core.registry import SourceBuilder, build_sources
from thalamus.core.resolve import SourceSpec, read_includes, resolve
from thalamus.core.routing import Route
from thalamus.core.search_all import TOOL as SEARCH_ALL_TOOL
from thalamus.core.search_all import SearchAll, build_search_all
from thalamus.core.source import Source

log = logging.getLogger(__name__)

GRACE = 2.0  # seconds a draining instance gets beyond the time limit of its slowest tool
# (st_mtime_ns, st_size, st_ino, st_ctime_ns) of a file; None: missing, or stat failed. The change time shows
# a chmod or chown: a token file made readable.
Stamp = tuple[int, int, int, int] | None


@dataclass(frozen=True, eq=False)  # compared and hashed by identity: the server caches its tools per Stand
class Stand:
    config: AppConfig
    sources: Mapping[str, Source]  # guarded wrappers; own sources first, then derived ones in spec order
    specs: Mapping[str, SourceSpec]
    info: Mapping[str, SourceInfo]
    search_all: SearchAll | None
    warnings: tuple[str, ...]
    included: Mapping[Path, Included]  # the last good read of each included file
    # The stamps of the own file, the included files and the token files of every resolved spec (built or not),
    # taken before reading them.
    stamps: Mapping[Path, Stamp]

    def watched(self) -> tuple[Path, ...]:
        """The files whose change makes a new Stand: those in `stamps`. A spec skipped for a missing token stays
        watched, so its token file appearing builds it."""
        return tuple(self.stamps)

    def purposes(self, readable: Collection[str]) -> list[tuple[str, Trust, str, str | None]]:
        """(name, trust, purpose, kind) of the sources in `readable`, in source order: the instructions' source list.
        `kind` is the source kind of its spec ("wiki", ...); None if unknown."""
        return [
            (name, source.trust, source.purpose, self._kind(name))
            for name, source in self.sources.items()
            if name in readable
        ]

    def routes(self, readable: Collection[str], limits: Mapping[str, int]) -> list[Route]:
        """The sources in `readable` for the instructions' suggested order (core/routing.py), in source order: trust,
        kind from the spec, the names of their read tools and their entry page (`entry_page`, wikis only; left out
        where its `entry_trust` is beyond the reader's limit in `limits`, Grant.limits)."""
        return [
            Route(
                name,
                source.trust,
                self._kind(name),
                tuple(cap.name for cap in source.capabilities() if cap.scope == f"{name}:read"),
                _entry(name, source, limits),
            )
            for name, source in self.sources.items()
            if name in readable
        ]

    def _kind(self, name: str) -> str | None:
        """The source kind of its spec ("wiki", ...); None if unknown."""
        spec = self.specs.get(name)
        return None if spec is None else spec.kind


def _entry(name: str, source: Source, limits: Mapping[str, int]) -> str | None:
    """The entry page of `source` if the reader may read it (see Stand.routes), else None."""
    entry = getattr(source, "entry_page", None)
    if not isinstance(entry, str):
        return None
    trust = getattr(source, "entry_trust", None)
    hidden = isinstance(trust, Trust) and trust.rank > limits.get(name, len(Trust))
    return None if hidden else entry


@dataclass(frozen=True)
class Notice:
    """A source a reload removed: where it came from and the users whose rights name it. The log reads it in English
    (str); the app's pages render the fields in their language."""

    name: str
    origin: Path | None  # the included file it derived from; None = the own file
    users: tuple[str, ...]  # whose rights name it itself (not through @all), in store order

    def __str__(self) -> str:
        text = f"{self.name} removed ({self.origin or 'own file'})"
        return text + f", granted to {', '.join(self.users)}" if self.users else text


@dataclass
class _Draft:
    stand: Stand
    access: AccessStore
    guards: dict[str, Guard]  # the guard of each instance in stand
    new: list[Source]  # the instances built for stand, not started yet


def _stamp(path: Path) -> Stamp:
    try:
        stat = os.stat(path)
    except (OSError, ValueError):  # ValueError: a NUL byte in the path
        return None
    return stat.st_mtime_ns, stat.st_size, stat.st_ino, stat.st_ctime_ns


def token_files(spec: SourceSpec, config: AppConfig) -> tuple[Path, ...]:
    """The token files watched for `spec`: its own token_file (absolute, from resolve), then `[semantic]`'s, relative
    to the own file's directory as semantic_client reads them; those count for every source, as any `[semantic]`
    change does. A value that is not a non-empty string is left to semantic_client to report."""
    paths = [Path(spec.section["token_file"])] if spec.section.get("token_file") else []
    semantic = config.semantic or {}
    keys = ("embed_token_file", "rerank_token_file")
    paths += [config.path.parent / value for key in keys if isinstance(value := semantic.get(key), str) and value]
    return tuple(dict.fromkeys(paths))


def _deadline(source: Source) -> float:
    return max((cap.timeout for cap in source.capabilities()), default=0.0) + GRACE


def rights_warnings(access: AccessStore, info: Mapping[str, SourceInfo]) -> list[str]:
    """A warning per user whose rights name sources the Stand lacks: never an error (§5.5), the right works again
    once the source is back. Not part of a Stand: the app changes rights without a reload, so its pages ask anew."""
    unknown: dict[str, set[str]] = {}
    for principal in access.principals():
        names = resolve_rights(principal.bundles, info).unknown
        if names:
            unknown.setdefault(principal.user, set()).update(names)
    return [
        f"rights of {user!r} name sources that are missing or not writable: {', '.join(sorted(names))}"
        for user, names in unknown.items()
    ]


def _named_by(name: str, access: AccessStore) -> list[str]:
    """The users whose rights name `name` itself (not through @all), in store order."""
    users = [p.user for p in access.principals() if any(name in b.read or name in b.write for b in p.bundles)]
    return list(dict.fromkeys(users))


class Live:
    """The current Stand of one config file, kept up to date. `current` and `access` are replaced, never changed in
    place; a request takes `current` once and works on that Stand to its end. A switch publishes the new `access`
    before it drains (it does not depend on the sources: a removed client is refused at once), `current` after."""

    current: Stand
    access: AccessStore
    switched_at: datetime  # UTC, the last switch: the start or the last reload that worked

    def __init__(
        self,
        path: Path,
        access: Callable[[Stand], AccessStore],
        env: Mapping[str, str] | None,
        builders: Mapping[str, SourceBuilder] | None,
        interval: float,
        clients: bool = True,
    ):
        self.path = Path(path).resolve()
        self.interval = interval
        self.notices: list[Notice] = []  # since the start, newest last
        self.last_error: str | None = None  # why the last reload() failed; None after one that worked
        self._rights: list[str] = []  # the rights warnings at the last switch: a new one is logged once
        self._clients = clients  # False: `[clients]` is skipped (`thalamus app`, see load_config)
        self._access = access
        self._env = env
        self._builders = builders
        self._lock = asyncio.Lock()  # never two reloads at once
        self._guards: dict[str, Guard] = {}  # of the instances in current
        self._seen: Mapping[Path, Stamp] = {}
        self._background: set[asyncio.Task] = set()
        self._closed = False

    @classmethod
    async def start(
        cls,
        path: Path,
        *,
        access: Callable[[Stand], AccessStore],
        env: Mapping[str, str] | None = None,
        builders: Mapping[str, SourceBuilder] | None = None,
        interval: float = 2.0,
        clients: bool = True,
    ) -> Live:
        """Load, build and start. An error of the own file is a ConfigError, as at any start; a missing or broken
        included file is a warning. `clients` goes to every load_config."""
        live = cls(path, access, env, builders, interval, clients)
        draft = await live._prepare(None, live._stamps(()))
        live._seen = draft.stand.stamps
        await live._switch(None, draft)
        return live

    def _stamps(self, paths: Collection[Path], known: Mapping[Path, Stamp] | None = None) -> dict[Path, Stamp]:
        """The stamps of the own file and of `paths`; those in `known` as they were."""
        known = known or {}
        return {path: known[path] if path in known else _stamp(path) for path in (self.path, *paths)}

    async def _prepare(self, previous: Stand | None, seen: Mapping[Path, Stamp]) -> _Draft:
        """The next Stand, with its new instances built but not started; changes nothing. ConfigError: an error of
        the own file. `seen`: stamps taken before reading; a file not in it is stamped before it is read, so a
        change while reading is seen in the next round."""
        config = load_config(self.path, self._env, clients=self._clients)
        stamps = self._stamps(config.include, seen)
        included, warnings = read_includes(config, previous.included if previous else {})
        resolved = resolve(config, included)
        warnings += resolved.warnings
        tokens = [path for spec in resolved.specs for path in token_files(spec, config)]
        stamps |= self._stamps(tokens, {**seen, **stamps})  # before the builders read them

        def reuse(spec: SourceSpec) -> Source | None:  # the previous instance, if it serves the spec unchanged
            if previous is not None and self._reusable(previous, spec, config, stamps):
                return previous.sources[spec.name]
            return None

        selected, skipped = build_sources(resolved.specs, config, self._builders, reuse=reuse)
        warnings += skipped
        by_name = {spec.name: spec for spec in resolved.specs}
        sources: dict[str, Source] = {}
        specs: dict[str, SourceSpec] = {}
        guards: dict[str, Guard] = {}
        new: list[Source] = []  # built for this Stand: guarded here, started by _switch
        for name, source in selected.items():
            if previous is not None and source is previous.sources.get(name):  # carried over with its guard
                guard = self._guards[name]
            else:
                guard = Guard(name)
                source = guarded(source, guard)
                new.append(source)
            sources[name], specs[name], guards[name] = source, by_name[name], guard
        info = {
            name: SourceInfo(
                trust=source.trust,
                writable=any(cap.scope == f"{name}:write" for cap in source.capabilities()),
            )
            for name, source in sources.items()
        }
        search_all = build_search_all(config, list(sources.values()))
        included_by_path = {inc.path: inc for inc in included}
        stand = Stand(config, sources, specs, info, search_all, tuple(warnings), included_by_path, stamps)
        try:
            access = self._access(stand)
        except BaseException:
            if search_all is not None:
                await search_all.close()
            raise
        return _Draft(stand, access, guards, new)

    def _reusable(self, previous: Stand, spec: SourceSpec, config: AppConfig, stamps: Mapping[Path, Stamp]) -> bool:
        """The previous instance of the spec's name serves it unchanged. Beside the spec, a builder reads `[semantic]`
        (a wiki's embeddings) and its token files: a change there builds anew too."""
        old = previous.specs.get(spec.name)
        return (
            old is not None
            and old.fingerprint == spec.fingerprint
            and previous.config.semantic == config.semantic
            and all(previous.stamps.get(path) == stamps[path] for path in token_files(spec, config))
        )

    async def _retire(self, source: Source, guard: Guard) -> None:
        """Drain one instance, then stop it. Never raises: a failing stop is logged."""
        await guard.close(_deadline(source))
        try:
            await source.stop()
        except Exception as exc:
            log.warning("stopping source %s failed: %s", source.name, type(exc).__name__, exc_info=exc_info(exc))

    async def _close_search_all(self, search_all: SearchAll) -> None:
        try:
            await search_all.guard.close(search_all.capability().timeout + GRACE)
            await search_all.close()
        except Exception as exc:
            log.warning("closing %s failed: %s", SEARCH_ALL_TOOL, type(exc).__name__, exc_info=exc_info(exc))

    def _later(self, coro: Coroutine[Any, Any, Any]) -> asyncio.Task:
        """A background task that close() waits for (asyncio keeps only weak references to tasks)."""
        task = asyncio.create_task(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)
        return task

    async def _switch(self, previous: Stand | None, draft: _Draft) -> None:
        """Publish the new access store; drain and stop the instances of `previous` that `draft` does not carry
        over, start the new ones, publish the new Stand. `[server] log_queries` takes effect at once, unlike the
        rest of `[server]`."""
        stand = draft.stand
        self.access = draft.access
        set_log_queries(stand.config.server.log_queries)
        if previous is not None:
            gone = [(name, s) for name, s in previous.sources.items() if stand.sources.get(name) is not s]
            await asyncio.gather(*(self._retire(source, self._guards[name]) for name, source in gone))
        for source in draft.new:
            try:
                await source.start()
            except Exception as exc:  # start() only spawns work; its tools report what is wrong
                log.error("starting source %s failed: %s", source.name, type(exc).__name__, exc_info=exc_info(exc))
        self.current, self._guards = stand, draft.guards
        self.switched_at = datetime.now(UTC)
        for warning in stand.warnings:
            if previous is None or warning not in previous.warnings:
                log.warning("%s", warning)
        rights = rights_warnings(draft.access, stand.info)
        for warning in rights:
            if warning not in self._rights:
                log.warning("%s", warning)
        self._rights = rights
        if previous is None:
            return
        if draft.new:  # names only, in source order
            log.info("reloaded: rebuilt %s", ", ".join(source.name for source in draft.new))
        if previous.search_all is not None:
            self._later(self._close_search_all(previous.search_all))
        for name in previous.sources.keys() - stand.sources.keys():
            notice = Notice(name, previous.specs[name].origin, tuple(_named_by(name, draft.access)))
            self.notices.append(notice)
            log.warning("%s", notice)

    async def reload(self) -> bool:
        """Build and switch to a new Stand; False, with a warning in the log and the reason in `last_error`, if the own
        file is in error (the last good Stand stays). Runs to its end even if the caller is cancelled: a switch stopped
        halfway would leave closed guards in the current Stand."""
        return await asyncio.shield(self._later(self._reload()))

    async def _reload(self) -> bool:
        async with self._lock:
            if self._closed:
                return False
            previous = self.current
            seen = self._stamps(previous.watched())  # stored even if this fails: no warning every round
            self._seen = seen
            try:
                draft = await self._prepare(previous, seen)
            except ConfigError as exc:
                log.warning("config %s: %s; keeping the last good state", self.path, exc)
                self.last_error = exc.text  # coded: the page shows it in its language
                return False
            except Exception as exc:  # its message may hold a value: name only the type, log the rest
                log.error(
                    "config %s: reading failed: %s; keeping the last good state",
                    self.path,
                    type(exc).__name__,
                    exc_info=exc_info(exc),
                )
                self.last_error = f"reading failed: {type(exc).__name__}"
                return False
            self._seen = draft.stand.stamps
            await self._switch(previous, draft)
            self.last_error = None
            return True

    async def watch(self) -> None:
        """Every `interval` seconds, reload if the own file, an included file or a token file changed (modification
        time, size, inode and change time: an atomic replace of a same-length token shows in the inode, a chmod in
        the change time). Runs until cancelled; a failing round is logged."""
        while True:
            await asyncio.sleep(self.interval)
            try:
                if self._stamps(self.current.watched()) != self._seen:
                    await self.reload()
            except Exception as exc:
                log.error("watching config %s failed: %s", self.path, type(exc).__name__, exc_info=exc_info(exc))

    async def close(self) -> None:
        """Drain and stop every instance and memory_search_all; a reload running now ends first, none starts after."""
        async with self._lock:
            if not self._closed:
                self._closed = True
                stand = self.current
                await asyncio.gather(*(self._retire(s, self._guards[name]) for name, s in stand.sources.items()))
                if stand.search_all is not None:
                    self._later(self._close_search_all(stand.search_all))
        await asyncio.gather(*self._background, return_exceptions=True)
