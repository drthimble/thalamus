import asyncio

from knowledge_proxy.interfaces.mcp.jobs import ALPHABET, JobStore


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def store(clock=None, ttl=60.0, max_running=3, max_jobs=20, on_done=None):
    return JobStore(ttl, max_running, max_jobs, clock=clock or Clock(), on_done=on_done)


def pending():
    """A task that runs until its event is set."""
    event = asyncio.Event()
    task = asyncio.create_task(event.wait())
    task.event = event
    return task


async def finish(task):
    task.event.set()
    await asyncio.sleep(0)  # the task ends
    await asyncio.sleep(0)  # its done callbacks run


async def test_codes_are_short_private_and_forgiving():
    jobs = store()
    job = jobs.add("desktop", "alpha_slow", "q", pending(), 0.0)
    assert len(job.code) == 6
    assert set(job.code) <= set(ALPHABET)
    assert jobs.get("desktop", f"  {job.code.upper()} ") is job
    assert jobs.get("phone", job.code) is None
    assert jobs.get("desktop", "000000") is None  # "0" is never part of a code
    await jobs.close()


async def test_jobs_are_per_client_and_newest_first():
    jobs = store()
    first = jobs.add("desktop", "a", "1", pending(), 0.0)
    second = jobs.add("desktop", "b", "2", pending(), 1.0)
    other = jobs.add("phone", "c", "3", pending(), 2.0)
    assert jobs.jobs("desktop") == [second, first]
    assert jobs.jobs("phone") == [other]
    assert jobs.running("desktop") == 2
    await jobs.close()


async def test_status_and_on_done():
    clock, done = Clock(), []
    jobs = store(clock, on_done=done.append)

    async def boom():
        raise RuntimeError("x")

    ok = jobs.add("desktop", "a", "", pending(), clock.now)
    failed = jobs.add("desktop", "b", "", asyncio.create_task(boom()), clock.now)
    assert ok.status == "running"
    clock.now += 5
    await finish(ok.task)
    assert (ok.status, failed.status) == ("done", "failed")
    assert len(done) == 2 and set(done) == {ok, failed}
    assert ok.finished == 1005.0
    assert jobs.running("desktop") == 0


async def test_finished_jobs_expire_after_the_ttl():
    clock = Clock()
    jobs = store(clock, ttl=60.0)
    job = jobs.add("desktop", "a", "", pending(), clock.now)
    clock.now += 600  # running jobs never expire
    assert jobs.get("desktop", job.code) is job
    await finish(job.task)
    clock.now += 59
    assert jobs.get("desktop", job.code) is job
    clock.now += 1
    assert jobs.get("desktop", job.code) is None
    assert jobs.jobs("desktop") == []


async def test_the_oldest_finished_job_is_dropped_above_max_jobs():
    jobs = store(max_running=2, max_jobs=2)
    running, finished = jobs.add("desktop", "a", "", pending(), 0.0), jobs.add("desktop", "b", "", pending(), 1.0)
    await finish(finished.task)
    newest = jobs.add("desktop", "c", "", pending(), 2.0)
    assert jobs.jobs("desktop") == [newest, running]  # the running job is older but stays
    await jobs.close()


async def test_close_cancels_running_jobs():
    done = []
    jobs = store(on_done=done.append)
    job = jobs.add("desktop", "a", "", pending(), 0.0)
    await jobs.close()
    assert job.task.cancelled()
    assert job.status == "failed"
    assert done == [job]
