"""Which task writes wait and are tried again, and which are dropped."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

import pytest

from calcify.model.ports import Conflict, NotFound, StoreError, UnwritableTask, WrongStatus
from calcify.model.tasks import Task, TaskStatus, TaskUid
from calcify.reactor import COUNT_APART, MAX_TRIES, Completion, Step, Steps

NOON = datetime(2026, 12, 30, 12, tzinfo=UTC)
LIMIT = 10
"""Seconds to wait for something that should happen. Generous, so that a slow machine can't fail a test."""

WAITS = [StoreError('down'), Conflict('changed')]
CANNOT_WORK = [NotFound('gone'), WrongStatus('finished'), UnwritableTask('bad'), OverflowError('too late')]
BUG = RuntimeError('bug')


class Write:
    """A task write that raises ``error`` while it has one, and records each call of it."""

    def __init__(self, error: Exception | None = None, *, name: str = 'write', called: list[str] | None = None):
        self.error = error
        self.name = name
        self.called: list[str] = [] if called is None else called

    async def __call__(self):
        self.called.append(self.name)
        if self.error is not None:
            raise self.error

    @property
    def calls(self) -> int:
        return self.called.count(self.name)


def completion(uid: TaskUid, completed: datetime | None = NOON, *, at: datetime = NOON) -> Completion:
    task = Task('chores', uid, '"1"', 'Water plants', status=TaskStatus.COMPLETED, completed=completed)
    return Completion(task, at)


def everything_still_completed(_: Completion) -> bool:
    return True


def logged(caplog: pytest.LogCaptureFixture) -> list[tuple[int, bool]]:
    """The level of each record, and whether it has a traceback."""
    return [(record.levelno, record.exc_info is not None) for record in caplog.records]


class Passes:
    """Sync passes over ``steps``, each beginning ``apart`` after the one before, the first at ``NOON``."""

    def __init__(self, steps: Steps, *, apart: timedelta = COUNT_APART):
        self.steps = steps
        self.apart = apart
        self.began = NOON
        """When the next pass begins."""

    async def run(self, count: int = 1, *, complete: bool = True):
        for _ in range(count):
            await self.steps.retry(began=self.began, complete=complete)
            self.began += self.apart


def test_a_step_that_succeeds_is_called_once():
    async def run():
        steps = Steps(everything_still_completed)
        write = Write()

        await steps.run(Step('create', write, completion('a')))
        await Passes(steps).run(3)

        assert write.calls == 1
        assert not steps.trigger_waits()

    asyncio.run(run())


@pytest.mark.parametrize('error', WAITS)
def test_a_step_that_fails_for_now_waits_and_does_not_stop_the_next(error: Exception, caplog: pytest.LogCaptureFixture):
    async def run():
        steps = Steps(everything_still_completed)
        first, second = Write(error), Write()

        await steps.run(Step('first', first, completion('a')))
        await steps.run(Step('second', second, completion('a')))
        assert (first.calls, second.calls) == (1, 1)

        await Passes(steps).run(2)
        assert (first.calls, second.calls) == (3, 1)

    asyncio.run(run())
    assert logged(caplog) == [(logging.WARNING, False)]


def test_waiting_steps_are_tried_again_in_the_order_they_were_first_run():
    async def run():
        steps = Steps(everything_still_completed)
        called: list[str] = []
        writes = [Write(StoreError('down'), name=name, called=called) for name in ('first', 'edit', 'last')]
        for write, trigger in zip(writes, [completion('a'), None, completion('b')], strict=True):
            await steps.run(Step(write.name, write, trigger))
        called.clear()
        passes = Passes(steps)

        await passes.run()
        assert called == ['first', 'edit', 'last']

        writes[1].error = None
        called.clear()
        await passes.run()
        assert called == ['first', 'edit', 'last']

        called.clear()
        await passes.run()
        assert called == ['first', 'last']

    asyncio.run(run())


@pytest.mark.parametrize('on_retry', [False, True], ids=['first run', 'retry'])
@pytest.mark.parametrize(
    'error, record',
    [(error, (logging.WARNING, False)) for error in CANNOT_WORK] + [(BUG, (logging.ERROR, True))],
)
def test_a_step_that_cannot_work_is_dropped(
    error: Exception, record: tuple[int, bool], on_retry: bool, caplog: pytest.LogCaptureFixture
):
    async def run():
        steps = Steps(everything_still_completed)
        write = Write(StoreError('down') if on_retry else error)

        await steps.run(Step('create', write, completion('a')))
        passes = Passes(steps)
        if on_retry:
            caplog.clear()
            write.error = error
            await passes.run()
        calls = write.calls
        assert logged(caplog) == [record]

        await passes.run(2)
        assert write.calls == calls
        assert not steps.trigger_waits()

    asyncio.run(run())


def test_a_step_is_given_up_after_failing_at_ten_complete_passes(caplog: pytest.LogCaptureFixture):
    async def run():
        steps = Steps(everything_still_completed)
        write = Write(StoreError('down'))
        await steps.run(Step('create the bins', write, completion('a')))

        passes = Passes(steps)
        await passes.run(MAX_TRIES - 1)
        assert steps.trigger_waits()
        caplog.clear()

        await passes.run()
        assert not steps.trigger_waits()
        assert logged(caplog) == [(logging.ERROR, False)]
        assert 'create the bins' in caplog.text

        await passes.run()
        assert write.calls == 1 + MAX_TRIES

    assert MAX_TRIES == 10
    asyncio.run(run())


def test_a_try_counts_once_its_pass_begins_thirty_seconds_after_the_last_that_counted():
    async def run():
        steps = Steps(everything_still_completed)
        await steps.run(Step('create', Write(StoreError('down')), completion('a')))
        passes = Passes(steps)
        await passes.run(MAX_TRIES - 1)
        last_counted = passes.began - passes.apart

        await steps.retry(began=last_counted + COUNT_APART - timedelta(microseconds=1), complete=True)
        assert steps.trigger_waits()

        await steps.retry(began=last_counted + COUNT_APART, complete=True)
        assert not steps.trigger_waits()

    assert COUNT_APART == timedelta(seconds=30)
    asyncio.run(run())


def test_a_burst_of_passes_tries_the_step_each_time_and_uses_one_try():
    async def run():
        steps = Steps(everything_still_completed)
        write = Write(StoreError('down'))
        await steps.run(Step('create', write, completion('a')))

        await Passes(steps, apart=timedelta(seconds=0.5)).run(50)
        assert write.calls == 1 + 50

        # The burst's one try was that of its first pass, at `NOON`.
        passes = Passes(steps)
        passes.began += COUNT_APART
        await passes.run(MAX_TRIES - 2)
        assert steps.trigger_waits()
        await passes.run()
        assert not steps.trigger_waits()

    asyncio.run(run())


def test_with_passes_a_second_apart_a_step_is_given_up_270_seconds_after_its_first_counted_try(
    caplog: pytest.LogCaptureFixture,
):
    async def run():
        steps = Steps(everything_still_completed)
        write = Write(StoreError('down'))
        await steps.run(Step('create the bins', write, completion('a')))
        passes = Passes(steps, apart=timedelta(seconds=1))

        await passes.run(270)
        assert steps.trigger_waits()
        caplog.clear()

        assert passes.began == NOON + timedelta(seconds=270)
        await passes.run()
        assert not steps.trigger_waits()
        assert write.calls == 1 + 271

    asyncio.run(run())
    [error] = caplog.records
    assert error.getMessage().startswith(f'gave up on create the bins after {MAX_TRIES} tries')


def test_each_step_counts_its_own_tries():
    async def run():
        steps = Steps(everything_still_completed)
        await steps.run(Step('older', Write(StoreError('down')), completion('a')))
        passes = Passes(steps, apart=timedelta(seconds=1))
        await passes.run(100)
        await steps.run(Step('newer', Write(StoreError('down')), completion('b')))

        await passes.run(171)
        assert not steps.waits_for(completion('a'))
        assert steps.waits_for(completion('b'))

        # The newer one's first counted try was at 100 seconds, so its last is at 370.
        await passes.run(99)
        assert steps.waits_for(completion('b'))
        await passes.run()
        assert not steps.waits_for(completion('b'))

    asyncio.run(run())


def test_an_incomplete_pass_does_not_move_the_time_the_next_try_is_measured_from():
    async def run():
        steps = Steps(everything_still_completed)
        await steps.run(Step('create', Write(StoreError('down')), completion('a')))
        passes = Passes(steps)
        await passes.run(MAX_TRIES - 1)

        await steps.retry(began=passes.began - timedelta(seconds=1), complete=False)
        await passes.run()
        assert not steps.trigger_waits()

    asyncio.run(run())


def test_a_pass_that_is_not_complete_tries_again_without_counting():
    async def run():
        steps = Steps(everything_still_completed)
        write = Write(Conflict('changed'))
        await steps.run(Step('create', write, completion('a')))

        passes = Passes(steps)
        await passes.run(5)
        await passes.run(3 * MAX_TRIES, complete=False)
        await passes.run(MAX_TRIES - 6)
        assert steps.trigger_waits()
        assert write.calls == 1 + 4 * MAX_TRIES - 1

        await passes.run()
        assert not steps.trigger_waits()

    asyncio.run(run())


def test_a_step_whose_instance_is_no_longer_completed_is_dropped_uncalled():
    async def run():
        reopened: set[TaskUid] = set()
        steps = Steps(lambda done: done.instance.uid not in reopened)
        stale, kept, edit = Write(StoreError('down')), Write(StoreError('down')), Write(StoreError('down'))
        await steps.run(Step('stale', stale, completion('a')))
        await steps.run(Step('kept', kept, completion('b')))
        await steps.run(Step('edit', edit))

        reopened.add('a')
        await steps.retry(began=NOON, complete=False)

        assert (stale.calls, kept.calls, edit.calls) == (1, 2, 2)
        assert not steps.waits_for(completion('a'))

    asyncio.run(run())


def test_a_step_without_a_completion_is_not_checked():
    async def run():
        steps = Steps(lambda _: False)
        write = Write(StoreError('down'))
        await steps.run(Step('edit', write))

        await steps.retry(began=NOON, complete=True)

        assert write.calls == 2

    asyncio.run(run())


def test_a_completion_is_the_instance_and_its_own_completion_time():
    async def run():
        steps = Steps(everything_still_completed)
        later = NOON + timedelta(seconds=1)
        await steps.run(Step('timed', Write(StoreError('down')), completion('a')))
        await steps.run(Step('untimed', Write(StoreError('down')), completion('b', None)))

        assert steps.waits_for(completion('a', at=later))
        assert steps.waits_for(completion('b', None, at=later))
        assert not steps.waits_for(completion('a', later))
        assert not steps.waits_for(completion('b'))
        assert not steps.waits_for(completion('c'))

    asyncio.run(run())


@pytest.mark.parametrize(
    'error, complete_passes',
    [(None, 1), (NotFound('gone'), 1), (StoreError('down'), MAX_TRIES)],
    ids=['succeeds', 'is dropped', 'is given up'],
)
def test_a_trigger_waits_until_its_last_step_is_over(error: Exception | None, complete_passes: int):
    async def run():
        steps = Steps(everything_still_completed)
        await steps.run(Step('edit', Write(StoreError('down'))))
        assert not steps.trigger_waits()

        first, last = Write(StoreError('down')), Write(StoreError('down'))
        await steps.run(Step('first', first, completion('a')))
        await steps.run(Step('last', last, completion('b')))
        first.error = None
        await steps.retry(began=NOON, complete=False)
        assert steps.trigger_waits()

        last.error = error
        await Passes(steps).run(complete_passes)
        assert not steps.trigger_waits()

    asyncio.run(run())


def test_dropping_an_instance_leaves_the_other_steps():
    async def run():
        steps = Steps(everything_still_completed)
        called: list[str] = []
        for name, trigger in [
            ('earlier', completion('a')),
            ('other', completion('b')),
            ('edit', None),
            ('later', completion('a', NOON + timedelta(days=1))),
        ]:
            await steps.run(Step(name, Write(StoreError('down'), name=name, called=called), trigger))
        called.clear()

        steps.drop('a')
        await steps.retry(began=NOON, complete=True)

        assert called == ['other', 'edit']

    asyncio.run(run())


@pytest.mark.parametrize('on_retry', [False, True], ids=['first run', 'retry'])
def test_cancelling_a_step_in_flight_comes_out(on_retry: bool):
    async def run():
        steps = Steps(everything_still_completed)
        started = asyncio.Event()
        fail_first = on_retry

        async def write():
            nonlocal fail_first
            if fail_first:
                fail_first = False
                raise StoreError('down')
            started.set()
            _ = await asyncio.Event().wait()

        step = Step('create', write, completion('a'))
        if on_retry:
            await steps.run(step)
        running = asyncio.create_task(steps.retry(began=NOON, complete=True) if on_retry else steps.run(step))
        async with asyncio.timeout(LIMIT):
            _ = await started.wait()

        _ = running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running

    asyncio.run(run())
