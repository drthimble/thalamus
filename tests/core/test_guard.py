import asyncio
import inspect

import pytest

from fakes import FakeSource, WhoAmISource
from thalamus.core import guard as guard_module
from thalamus.core.envelope import Envelope, Item, Trust
from thalamus.core.guard import Guard, guarded
from thalamus.core.search_all import Searchable
from thalamus.core.source import Source, SourceError

REFUSED = "alpha is being reconfigured; try again in a moment"


class SearchSource(FakeSource):
    """A source that also takes part in memory_search_all; `search_hits` waits for `release` when `hold` is set."""

    def __init__(self, name="alpha", hold=False):
        super().__init__(name)
        self.hold, self.release = hold, asyncio.Event()

    async def search_hits(self, query: str) -> Envelope:
        if self.hold:
            await self.release.wait()
        return Envelope(self.name, self.trust, items=[Item(ref="hit", content=query)])


async def test_guard_refuses_after_close_and_waits():
    guard = Guard("alpha")
    entered, release = asyncio.Event(), asyncio.Event()

    async def work():
        async with guard.use():
            entered.set()
            await release.wait()
        return "done"

    task = asyncio.create_task(work())
    await entered.wait()
    closing = asyncio.create_task(guard.close(deadline=10))
    await asyncio.sleep(0)  # close() marks the guard closed before it waits
    with pytest.raises(SourceError, match=REFUSED):
        async with guard.use():
            pass
    await asyncio.sleep(0.01)
    assert not closing.done()  # the running work holds it
    release.set()
    await closing
    assert task.done() and task.result() == "done"


async def test_guard_close_when_idle_returns_at_once():
    guard = Guard("alpha")
    async with guard.use():
        pass
    async with asyncio.timeout(1):
        await guard.close(deadline=10)
    with pytest.raises(SourceError, match=REFUSED):
        async with guard.use():
            pass


async def test_guard_cancels_after_deadline_and_awaits():
    guard = Guard("alpha")
    entered, ended = asyncio.Event(), []

    async def work():
        async with guard.use():
            entered.set()
            try:
                await asyncio.Event().wait()  # never set
            finally:
                await asyncio.sleep(0.01)  # a cancelled task may still need time to clean up
                ended.append(True)

    task = asyncio.create_task(work())
    await entered.wait()
    await guard.close(deadline=0.05)
    assert ended == [True] and task.done() and task.cancelled()


async def test_guard_cancels_again_until_idle(monkeypatch):
    monkeypatch.setattr(guard_module, "RECANCEL", 0.01)
    guard = Guard("alpha")
    entered, swallowed = asyncio.Event(), []

    async def stubborn():
        async with guard.use():
            entered.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                swallowed.append(True)  # a handler that swallows one cancellation and goes on waiting
            await asyncio.Event().wait()

    task = asyncio.create_task(stubborn())
    await entered.wait()
    async with asyncio.timeout(1):
        await guard.close(deadline=0.01)
    assert swallowed == [True] and task.cancelled()


async def test_guard_counts_nested_use_in_one_task():
    guard = Guard("alpha")
    outer_left, release = asyncio.Event(), asyncio.Event()

    async def work():
        async with guard.use():
            async with guard.use():
                pass
            outer_left.set()
            await release.wait()

    task = asyncio.create_task(work())
    await outer_left.wait()
    closing = asyncio.create_task(guard.close(deadline=10))
    await asyncio.sleep(0.01)
    assert not closing.done()  # the inner block ended, the outer still runs
    release.set()
    await closing
    await task


async def test_guarded_job_task_counts_until_done():
    source = WhoAmISource("alpha")
    guard = Guard("alpha")
    cap, = guarded(source, guard).capabilities()
    job = asyncio.create_task(cap.handler("x", hold=True))  # as the server runs a ticket's job
    await asyncio.sleep(0)
    closing = asyncio.create_task(guard.close(deadline=10))
    await asyncio.sleep(0.01)
    assert not closing.done()
    source.release.set()
    await closing
    assert job.done() and job.result().items[0].ref == "who"


async def test_guarded_keeps_tools_and_passes_attributes():
    source = WhoAmISource("alpha")
    wrapper = guarded(source, Guard("alpha"))
    original, = source.capabilities()
    cap, = wrapper.capabilities()
    assert (cap.name, cap.description, cap.scope, cap.timeout) == (
        original.name, original.description, original.scope, original.timeout
    )
    assert inspect.signature(cap.handler) == inspect.signature(original.handler)  # the tool's input schema
    assert (wrapper.name, wrapper.trust, wrapper.purpose) == ("alpha", Trust.CURATED, "Fake source.")
    assert isinstance(wrapper, Source) and not isinstance(wrapper, Searchable)
    await wrapper.start()
    assert source.started and wrapper.started  # everything else passes through
    assert wrapper.release is source.release


async def test_guarded_search_hits_counts_until_it_really_ends():
    source = SearchSource(hold=True)
    guard = Guard("alpha")
    wrapper = guarded(source, guard)
    assert isinstance(wrapper, Searchable)
    search = asyncio.create_task(wrapper.search_hits("apple"))
    await asyncio.sleep(0)
    closing = asyncio.create_task(guard.close(deadline=10))
    await asyncio.sleep(0.01)
    assert not closing.done()
    source.release.set()
    await closing
    assert search.result().items[0].content == "apple"
    with pytest.raises(SourceError, match=REFUSED):
        await wrapper.search_hits("apple")
