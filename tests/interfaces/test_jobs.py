import asyncio

from knowledge_proxy.interfaces.mcp.jobs import ALPHABET, JobStore

DESKTOP = ("anna", "desktop")  # owners are (user, token name): token names are unique per user only
PHONE = ("anna", "phone")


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
    job = jobs.add(DESKTOP, "alpha_slow", "q", pending(), 0.0)
    assert len(job.code) == 6
    assert set(job.code) <= set(ALPHABET)
    assert jobs.get(DESKTOP, f"  {job.code.upper()} ") is job
    assert jobs.get(PHONE, job.code) is None
    assert jobs.get(DESKTOP, "000000") is None  # "0" is never part of a code
    await jobs.close()


async def test_jobs_are_per_owner_and_newest_first():
    jobs = store()
    first = jobs.add(DESKTOP, "a", "1", pending(), 0.0)
    second = jobs.add(DESKTOP, "b", "2", pending(), 1.0)
    other = jobs.add(PHONE, "c", "3", pending(), 2.0)
    namesake = jobs.add(("ben", "desktop"), "d", "4", pending(), 3.0)  # another user's token of the same name
    assert jobs.jobs(DESKTOP) == [second, first]
    assert jobs.jobs(PHONE) == [other]
    assert jobs.jobs(("ben", "desktop")) == [namesake]
    assert jobs.running(DESKTOP) == 2
    assert first.owner == DESKTOP
    await jobs.close()


async def test_status_and_on_done():
    clock, done = Clock(), []
    jobs = store(clock, on_done=done.append)

    async def boom():
        raise RuntimeError("x")

    ok = jobs.add(DESKTOP, "a", "", pending(), clock.now)
    failed = jobs.add(DESKTOP, "b", "", asyncio.create_task(boom()), clock.now)
    assert ok.status == "running"
    clock.now += 5
    await finish(ok.task)
    assert (ok.status, failed.status) == ("done", "failed")
    assert len(done) == 2 and set(done) == {ok, failed}
    assert ok.finished == 1005.0
    assert jobs.running(DESKTOP) == 0


async def test_finished_jobs_expire_after_the_ttl():
    clock = Clock()
    jobs = store(clock, ttl=60.0)
    job = jobs.add(DESKTOP, "a", "", pending(), clock.now)
    clock.now += 600  # running jobs never expire
    assert jobs.get(DESKTOP, job.code) is job
    await finish(job.task)
    clock.now += 59
    assert jobs.get(DESKTOP, job.code) is job
    clock.now += 1
    assert jobs.get(DESKTOP, job.code) is None
    assert jobs.jobs(DESKTOP) == []


async def test_the_oldest_finished_job_is_dropped_above_max_jobs():
    jobs = store(max_running=2, max_jobs=2)
    running, finished = jobs.add(DESKTOP, "a", "", pending(), 0.0), jobs.add(DESKTOP, "b", "", pending(), 1.0)
    await finish(finished.task)
    newest = jobs.add(DESKTOP, "c", "", pending(), 2.0)
    assert jobs.jobs(DESKTOP) == [newest, running]  # the running job is older but stays
    await jobs.close()


async def test_close_cancels_running_jobs():
    done = []
    jobs = store(on_done=done.append)
    job = jobs.add(DESKTOP, "a", "", pending(), 0.0)
    await jobs.close()
    assert job.task.cancelled()
    assert job.status == "failed"
    assert done == [job]
