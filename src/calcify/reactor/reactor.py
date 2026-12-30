"""Follows the local copy, and runs a template's actions when an instance is completed."""

import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from calcify.model.changes import Change, SyncFinished, TaskAdded, TaskDeleted, TaskUpdated
from calcify.model.ports import Definitions, TaskFeed, TaskReader
from calcify.model.tasks import TaskStatus
from calcify.model.templates import Action
from calcify.reactor.happened import Completed, what_happened
from calcify.reactor.steps import Completion, Step, Steps

_log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Write:
    """One task write that an action asks for.

    ``name`` is for the log. ``call`` may be called again after it raises ``StoreError`` or ``Conflict``.
    """

    name: str
    call: Callable[[], Awaitable[object]]


class Actions(Protocol):
    """What the actions of a completed trigger do."""

    async def writes(self, action: Action, position: int, completion: Completion) -> Sequence[Write]:
        """The writes that the action at ``position`` in ``on_completed`` needs. It makes none itself.

        It is asked when the action's turn comes, after the writes of the actions before it were tried.
        """
        ...


def _named(change: Change) -> str:
    """For the log: a change's repr holds whole tasks."""
    match change:
        case TaskAdded(task=task) | TaskUpdated(after=task) | TaskDeleted(task=task):
            return f'{type(change).__name__} of task {task.uid!r}'
        case _:
            return type(change).__name__


class Reactor:
    """Handles each change to its end before it reads the next."""

    def __init__(
        self,
        *,
        feed: TaskFeed,
        reader: TaskReader,
        definitions: Definitions,
        actions: Actions,
        now: Callable[[], datetime],
    ):
        self._feed = feed
        self._reader = reader
        self._definitions = definitions
        self._actions = actions
        self._now = now
        self._steps = Steps(self._still_completed)

    async def run(self):
        """Follow the changes until cancelled, or until the subscription ends for falling behind."""
        async with self._feed.subscribe() as subscription:
            async for change in subscription.changes:
                try:
                    await self._handle(change)
                except Exception:
                    _log.exception('could not handle %s', _named(change))

    async def _handle(self, change: Change):
        match change:
            case SyncFinished():
                await self._steps.retry(complete=change.complete)
            case TaskUpdated():
                # A reopening is left alone.
                if isinstance(happened := what_happened(change), Completed):
                    await self._trigger(happened)
            case _:
                pass

    async def _trigger(self, completed: Completed):
        """Run the template's actions in order, as the template is now."""
        instance = completed.instance
        # Two completions can have the same time, so the check before a retry can't tell them apart.
        self._steps.drop(instance.uid)
        completion = Completion(instance, instance.completed or self._now())
        template = await self._definitions.template(completed.template_id)
        if template is None:
            return
        for position, action in enumerate(template.on_completed):
            try:
                writes = await self._actions.writes(action, position, completion)
            except Exception:
                _log.exception('action %d of template %r failed for task %r', position, template.id, instance.uid)
                continue
            for write in writes:
                await self._steps.run(Step(write.name, write.call, completion))

    def _still_completed(self, completion: Completion) -> bool:
        """Looks in every list, so that moving a task does not lose what waits for it."""
        instance = completion.instance
        return any(
            task.uid == instance.uid and task.status == TaskStatus.COMPLETED and task.completed == instance.completed
            for task in self._reader.tasks()
        )
