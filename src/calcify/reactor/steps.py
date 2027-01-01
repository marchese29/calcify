"""The one failure rule for the reactor's task writes: which wait and are tried again, and which are dropped."""

import logging
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from calcify.model.instances import CopiedField
from calcify.model.ports import Conflict, NotFound, StoreError, UnwritableTask, WrongStatus
from calcify.model.schedules import Occurrence
from calcify.model.tasks import ListId, Task, TaskStatus, TaskUid, TemplateId

MAX_TRIES = 10
"""How many counted tries a waiting step may fail at before it is given up."""
COUNT_APART = timedelta(seconds=30)
"""A failed try counts only if its complete sync pass began at least this long after the last pass that
counted for that step."""

_log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Completion:
    """A completed instance, and the time it counts as completed at.

    That is its ``completed``, or the reactor's clock when it has none.
    """

    instance: Task
    at: datetime

    def same_as(self, other: Completion) -> bool:
        """By the instance's own ``completed``: ``at`` is not compared."""
        return (self.instance.uid, self.instance.completed) == (other.instance.uid, other.instance.completed)

    def holds_in(self, tasks: Iterable[Task]) -> bool:
        """Whether the instance is still completed with this completion, in whichever list it now is."""
        return any(
            task.uid == self.instance.uid
            and task.status == TaskStatus.COMPLETED
            and task.completed == self.instance.completed
            for task in tasks
        )


@dataclass(frozen=True, slots=True)
class Rewrite:
    """What an instance is given after an edit of its template."""

    list_id: ListId
    """Where the instance was when the write was asked for."""
    uid: TaskUid
    template_id: TemplateId
    fields: frozenset[CopiedField]
    """Written with the values the template has at each try."""
    occurrence: Occurrence | None
    """Worked out once, so every try writes the same due date. ``None`` leaves the due date."""
    reassigns: bool
    """Whether it gives the instance an assignee by the rule the template has at each try."""


@dataclass(frozen=True, slots=True, eq=False)
class Step:
    """One task write.

    ``write`` may be called again after it raises ``StoreError`` or ``Conflict``. ``completion`` is its trigger's, and
    is left out for an un-completing or a template edit. ``rewrite`` is what a template edit's write gives.
    """

    name: str
    write: Callable[[], Awaitable[object]]
    completion: Completion | None = None
    rewrite: Rewrite | None = None


@dataclass(frozen=True, slots=True)
class _Tries:
    """The counted tries of a waiting step."""

    count: int = 0
    last_began: datetime | None = None
    """When the pass of the last counted try began."""

    def counts(self, began: datetime) -> bool:
        return self.last_began is None or began - self.last_began >= COUNT_APART


class Steps:
    """Runs steps, and keeps the ones that wait."""

    def __init__(self, still_completed: Callable[[Completion], bool]):
        self._still_completed = still_completed
        self._waiting: dict[Step, _Tries] = {}
        """In the order the steps were first run."""

    async def run(self, step: Step) -> None:
        error = await _attempt(step)
        if error is not None:
            _log.warning('%s failed and waits to be tried again: %r', step.name, error)
            self._waiting[step] = _Tries()

    async def retry(self, *, began: datetime, complete: bool) -> None:
        """Try the waiting steps again. ``began`` is when the sync pass began.

        A failed try counts towards giving up only if the pass is ``complete`` and began at least ``COUNT_APART``
        after the last pass that counted for that step.
        """
        for step, tries in list(self._waiting.items()):
            if step.completion is not None and not self._still_completed(step.completion):
                del self._waiting[step]
                continue
            error = await _attempt(step)
            if error is None:
                del self._waiting[step]
            elif complete and tries.counts(began):
                count = tries.count + 1
                if count == MAX_TRIES:
                    _log.error('gave up on %s after %d tries: %r', step.name, count, error)
                    del self._waiting[step]
                else:
                    self._waiting[step] = _Tries(count, began)

    def drop(self, uid: TaskUid) -> None:
        """Forget what waits for a completion of this instance."""
        self._waiting = {
            step: tries
            for step, tries in self._waiting.items()
            if step.completion is None or step.completion.instance.uid != uid
        }

    def waiting_rewrites(self) -> tuple[Rewrite, ...]:
        return tuple(step.rewrite for step in self._waiting if step.rewrite is not None)

    def forget(self, rewrite: Rewrite) -> None:
        """Forget the step that waits to make ``rewrite``, as another takes its place."""
        self._waiting = {step: tries for step, tries in self._waiting.items() if step.rewrite is not rewrite}

    def waits_for(self, completion: Completion) -> bool:
        return any(step.completion is not None and step.completion.same_as(completion) for step in self._waiting)

    def any_waits(self) -> bool:
        return bool(self._waiting)

    def trigger_waits(self) -> bool:
        """Whether any trigger's step waits."""
        return any(step.completion is not None for step in self._waiting)


async def _attempt(step: Step) -> Exception | None:
    """Try a step once. Returns the error that makes it wait, or ``None`` when it is over: done, or dropped."""
    try:
        await step.write()
    except (StoreError, Conflict) as error:
        return error
    except (NotFound, WrongStatus, UnwritableTask, OverflowError) as error:
        _log.warning('dropped %s, which cannot work: %r', step.name, error)
    except Exception:
        # A bug. Dropped, so that one bad task can't stop every chore.
        _log.exception('dropped %s', step.name)
    return None
