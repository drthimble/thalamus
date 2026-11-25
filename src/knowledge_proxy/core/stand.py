"""The live state (spec §5.7): the loaded config with its built, started sources. A Stand never changes; a change of
the own or an included file makes a new one. Unchanged sources carry over as they are; changed and removed ones
drain behind their guard and stop before the new instances start and the new Stand is published. Whatever goes
wrong, the last good Stand stays: only an error of the own file at start stops the proxy."""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Callable, Collection, Coroutine, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from knowledge_proxy.core.access import AccessStore, SourceInfo, resolve_rights
from knowledge_proxy.core.config import AppConfig, ConfigError, load_config
from knowledge_proxy.core.envelope import Trust
from knowledge_proxy.core.guard import Guard, guarded
from knowledge_proxy.core.include import Included
from knowledge_proxy.core.registry import SourceBuilder, accept_tools, build_source
from knowledge_proxy.core.resolve import SourceSpec, read_includes, resolve
from knowledge_proxy.core.search_all import NAME as SEARCH_ALL
from knowledge_proxy.core.search_all import TOOL as SEARCH_ALL_TOOL
from knowledge_proxy.core.search_all import SearchAll, build_search_all
from knowledge_proxy.core.source import Source

log = logging.getLogger(__name__)

GRACE = 2.0  # seconds a draining instance gets beyond the time limit of its slowest tool
Stamp = tuple[int, int] | None  # (st_mtime_ns, st_size) of a file; None: missing or unreadable


@dataclass(frozen=True, eq=False)  # compared and hashed by identity: the server caches its tools per Stand
class Stand:
    config: AppConfig
    sources: Mapping[str, Source]  # guarded wrappers; own sources first, then derived ones in spec order
    specs: Mapping[str, SourceSpec]
    info: Mapping[str, SourceInfo]
    search_all: SearchAll | None
    warnings: tuple[str, ...]
    included: Mapping[Path, Included]  # the last good read of each included file

    def purposes(self, readable: Collection[str]) -> list[tuple[str, Trust, str]]:
        """(name, trust, purpose) of the sources in `readable`, in source order: the instructions' source list."""
        return [(name, source.trust, source.purpose) for name, source in self.sources.items() if name in readable]


@dataclass
class _Draft:
    stand: Stand
    access: AccessStore
    guards: dict[str, Guard]  # the guard of each instance in stand
    new: list[Source]  # the instances built for stand, not started yet


def _stamp(path: Path) -> Stamp:
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size


def _deadline(source: Source) -> float:
    return max((cap.timeout for cap in source.capabilities()), default=0.0) + GRACE


def _unknown_rights(access: AccessStore, info: Mapping[str, SourceInfo]) -> list[str]:
    """A warning per user whose rights name sources the Stand lacks: never an error (§5.5), the right works again
    once the source is back."""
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
    """The users whose rights name `name` itself (not through @all or @included), in store order."""
    users = [p.user for p in access.principals() if any(name in b.read or name in b.write for b in p.bundles)]
    return list(dict.fromkeys(users))


class Live:
    """The current Stand of one config file, kept up to date. `current` and `access` are replaced as a pair, never
    changed in place; a request takes `current` once and works on that Stand to its end."""

    current: Stand
    access: AccessStore

    def __init__(
        self,
        path: Path,
        access: Callable[[Stand], AccessStore],
        env: Mapping[str, str] | None,
        builders: Mapping[str, SourceBuilder] | None,
        interval: float,
    ):
        self.path = Path(path).resolve()
        self.interval = interval
        self.notices: list[str] = []  # since the start, newest last
        self._access = access
        self._env = env
        self._builders = builders
        self._lock = asyncio.Lock()  # never two reloads at once
        self._guards: dict[str, Guard] = {}  # of the instances in current
        self._seen: dict[Path, Stamp] = {}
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
    ) -> Live:
        """Load, build and start. An error of the own file is a ConfigError, as at any start; a missing or broken
        included file is a warning."""
        live = cls(path, access, env, builders, interval)
        seen = live._stamps(())  # before reading: a change while reading is seen in the next round
        draft = await live._prepare(None)
        live._seen = live._stamps(draft.stand.config.include, seen)
        await live._switch(None, draft)
        return live

    def _stamps(self, include: Collection[Path], known: Mapping[Path, Stamp] | None = None) -> dict[Path, Stamp]:
        """The stamps of the own file and of `include`; those in `known` as they were."""
        known = known or {}
        return {path: known[path] if path in known else _stamp(path) for path in (self.path, *include)}

    async def _prepare(self, previous: Stand | None) -> _Draft:
        """The next Stand, with its new instances built but not started; changes nothing. ConfigError: an error of
        the own file."""
        config = load_config(self.path, self._env)
        included, warnings = read_includes(config, previous.included if previous else {})
        resolved = resolve(config, included)
        warnings += resolved.warnings
        sources: dict[str, Source] = {}
        specs: dict[str, SourceSpec] = {}
        guards: dict[str, Guard] = {}
        new: list[Source] = []
        taken: dict[str, str] = {}  # tool name -> source name
        for spec in sorted(resolved.specs, key=lambda s: s.origin is not None):  # own sources first
            name, own = spec.name, spec.origin is None
            if name == SEARCH_ALL and config.search_all is not None and not own:  # an own one: build_search_all
                warnings.append(f"{spec.origin}: source {name!r} skipped: {SEARCH_ALL_TOOL} takes that name")
                continue
            reused = previous is not None and self._reusable(previous, spec, config)
            if reused:
                source, guard = previous.sources[name], self._guards[name]
            else:
                try:
                    built = build_source(spec, config, self._builders)
                except ConfigError as exc:
                    if own:
                        raise
                    warnings.append(f"{spec.origin}: {exc}; the source is skipped")
                    continue
                except Exception as exc:  # its message may hold a value: name only the type, log the rest
                    if own:
                        raise
                    log.warning("building source %s failed", name, exc_info=True)
                    warnings.append(f"{spec.origin}: source {name!r} skipped: {type(exc).__name__}")
                    continue
                guard = Guard(name)
                source = guarded(built, guard)
            clashes = accept_tools([source], taken)
            if clashes:
                owner = taken.get(clashes[0], name)
                if own:
                    raise ConfigError(f"tool {clashes[0]!r} is offered by both {owner!r} and {name!r}")
                warnings.append(f"{spec.origin}: source {name!r} skipped: tool {clashes[0]!r} is offered by {owner!r}")
                continue
            if not reused:
                new.append(source)
            sources[name], specs[name], guards[name] = source, spec, guard
        info = {
            name: SourceInfo(
                trust=source.trust,
                included=specs[name].origin is not None,
                writable=any(cap.scope == f"{name}:write" for cap in source.capabilities()),
            )
            for name, source in sources.items()
        }
        search_all = build_search_all(config, list(sources.values()))
        included_by_path = {inc.path: inc for inc in included}
        stand = Stand(config, sources, specs, info, search_all, tuple(warnings), included_by_path)
        try:
            access = self._access(stand)
        except BaseException:
            if search_all is not None:
                await search_all.close()
            raise
        unknown = _unknown_rights(access, info)
        if unknown:  # `access` saw the Stand before these warnings; nothing else differs
            stand = replace(stand, warnings=stand.warnings + tuple(unknown))
        return _Draft(stand, access, guards, new)

    def _reusable(self, previous: Stand, spec: SourceSpec, config: AppConfig) -> bool:
        """The previous instance of the spec's name serves it unchanged. Beside the spec, a builder reads `[semantic]`
        (a wiki's embeddings): a change there builds anew too."""
        old = previous.specs.get(spec.name)
        return old is not None and old.fingerprint == spec.fingerprint and previous.config.semantic == config.semantic

    async def _retire(self, source: Source, guard: Guard) -> None:
        """Drain one instance, then stop it. Never raises: a failing stop is logged."""
        await guard.close(_deadline(source))
        try:
            await source.stop()
        except Exception:
            log.warning("stopping source %s failed", source.name, exc_info=True)

    async def _close_search_all(self, search_all: SearchAll) -> None:
        try:
            await search_all.guard.close(search_all.capability().timeout + GRACE)
            await search_all.close()
        except Exception:
            log.warning("closing %s failed", SEARCH_ALL_TOOL, exc_info=True)

    def _later(self, coro: Coroutine[Any, Any, Any]) -> asyncio.Task:
        """A background task that close() waits for (asyncio keeps only weak references to tasks)."""
        task = asyncio.create_task(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)
        return task

    async def _switch(self, previous: Stand | None, draft: _Draft) -> None:
        """Drain and stop the instances of `previous` that `draft` does not carry over, start the new ones, publish."""
        stand = draft.stand
        if previous is not None:
            gone = [(name, s) for name, s in previous.sources.items() if stand.sources.get(name) is not s]
            await asyncio.gather(*(self._retire(source, self._guards[name]) for name, source in gone))
        for source in draft.new:
            try:
                await source.start()
            except Exception:  # start() only spawns work; its tools report what is wrong
                log.error("starting source %s failed", source.name, exc_info=True)
        self.current, self.access, self._guards = stand, draft.access, draft.guards
        for warning in stand.warnings:
            if previous is None or warning not in previous.warnings:
                log.warning("%s", warning)
        if previous is None:
            return
        if previous.search_all is not None:
            self._later(self._close_search_all(previous.search_all))
        for name in previous.sources.keys() - stand.sources.keys():
            notice = f"{name} entfällt ({previous.specs[name].origin or 'own file'})"
            users = _named_by(name, draft.access)
            if users:
                notice += f", freigegeben für {', '.join(users)}"
            self.notices.append(notice)
            log.warning("%s", notice)

    async def reload(self) -> bool:
        """Build and switch to a new Stand; False, with a warning in the log, if the own file is in error (the last
        good Stand stays). Runs to its end even if the caller is cancelled: a switch stopped halfway would leave
        closed guards in the current Stand."""
        return await asyncio.shield(self._later(self._reload()))

    async def _reload(self) -> bool:
        async with self._lock:
            if self._closed:
                return False
            previous = self.current
            seen = self._stamps(previous.config.include)  # stored even if this fails: no warning every round
            self._seen = seen
            try:
                draft = await self._prepare(previous)
            except ConfigError as exc:
                log.warning("config %s: %s; keeping the last good state", self.path, exc)
                return False
            except Exception:
                log.exception("config %s: reading failed; keeping the last good state", self.path)
                return False
            self._seen = self._stamps(draft.stand.config.include, seen)
            await self._switch(previous, draft)
            return True

    async def watch(self) -> None:
        """Every `interval` seconds, reload if the own or an included file changed (modification time and size).
        Runs until cancelled; a failing round is logged."""
        while True:
            await asyncio.sleep(self.interval)
            try:
                if self._stamps(self.current.config.include) != self._seen:
                    await self.reload()
            except Exception:
                log.exception("watching config %s failed", self.path)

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
