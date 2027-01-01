"""Follows the local copy and the templates.

It runs a template's actions when an instance is completed, takes them back, and applies a template's edits.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from calcify.model.changes import Change, SyncFinished, TaskAdded, TaskDeleted, TaskUpdated, TemplateUpdated
from calcify.model.ports import Checkpoint, Definitions, TaskFeed, TaskReader, TemplateFeed
from calcify.model.tasks import Task
from calcify.model.templates import Action
from calcify.reactor.happened import Completed, Reopened, completed_since, what_happened
from calcify.reactor.steps import Completion, Rewrite, Step, Steps

_log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Write:
    """One task write that ``Actions`` asks for.

    ``name`` is for the log. ``call`` may be called again after it raises ``StoreError`` or ``Conflict``.
    """

    name: str
    call: Callable[[], Awaitable[object]]
    rewrite: Rewrite | None = None
    """What it gives an instance, if a template edit asks for it."""
    replaces: tuple[Rewrite, ...] = ()
    """The waiting rewrites that this write takes the place of."""


class Actions(Protocol):
    """What completing an instance writes, un-completing it, and editing a template."""

    async def writes(self, action: Action, position: int, completion: Completion) -> Sequence[Write]:
        """The writes that the action at ``position`` in ``on_completed`` needs. It makes none itself.

        It is asked when the action's turn comes, after the writes of the actions before it were tried.
        """
        ...

    def deletes(self, instance: Task) -> Sequence[Write]:
        """The deletes of the untouched follow-ups of ``instance``, which was reopened. It makes none itself."""
        ...

    async def rewrites(self, edit: TemplateUpdated, waiting: Sequence[Rewrite]) -> Sequence[Write]:
        """The writes that bring the open instances of the edited template up to date. It makes none itself.

        ``waiting`` are the rewrites of earlier edits that have yet to succeed.
        """
        ...


def _named(change: Change) -> str:
    """For the log: a change's repr holds whole tasks."""
    match change:
        case TaskAdded(task=task) | TaskUpdated(after=task) | TaskDeleted(task=task):
            return f'{type(change).__name__} of task {task.uid!r}'
        case _:
            return type(change).__name__


def _whole_seconds(at: datetime) -> datetime:
    """Rounded down, as completion times are whole seconds."""
    return at.replace(microsecond=0)


class Reactor:
    """Handles one change at a time, of a task or of a template, and each to its end."""

    def __init__(
        self,
        *,
        feed: TaskFeed,
        templates: TemplateFeed,
        reader: TaskReader,
        definitions: Definitions,
        checkpoint: Checkpoint,
        actions: Actions,
        now: Callable[[], datetime],
    ):
        self._feed = feed
        self._templates = templates
        self._one_at_a_time = asyncio.Lock()
        """Held over everything done for a change of either feed, and over a catch-up."""
        self._reader = reader
        self._definitions = definitions
        self._checkpoint = checkpoint
        self._actions = actions
        self._now = now
        self._steps = Steps(self._still_completed)
        self._handled_until: datetime
        """The checkpoint as last loaded or saved. Set by ``run``."""

    @property
    def step_waits(self) -> bool:
        """Whether any step waits to be tried again, of a trigger, an un-completing or a template edit."""
        return self._steps.any_waits()

    async def run(self):
        """Catch up from the checkpoint, then follow the changes until cancelled.

        A subscription that ends for falling behind is replaced. For the tasks the reactor then catches up again, and
        the template edits that were dropped are lost. Raises if the checkpoint can't be loaded, or can't be saved on
        the first start, or a feed can't be subscribed to.
        """
        saved = await self._checkpoint.load()
        self._handled_until = saved or _whole_seconds(self._now())
        following_templates = asyncio.Event()
        try:
            async with asyncio.TaskGroup() as group:
                _ = group.create_task(self._follow_templates(following_templates))
                # Before the tasks: no edit is missed during the catch-up, or after the first checkpoint is saved.
                _ = await following_templates.wait()
                _ = group.create_task(self._follow_tasks(first_start=saved is None))
        except ExceptionGroup as failed:
            error = failed.exceptions[0]
            raise error from error.__cause__

    async def _follow_tasks(self, *, first_start: bool):
        while True:
            async with self._feed.subscribe() as subscription:
                # No `await` since subscribing, so these and the changes are of one moment.
                held = self._reader.tasks()
                async with self._one_at_a_time:
                    if first_start:
                        await self._checkpoint.save(self._handled_until)
                        first_start = False
                    else:
                        await self._run_found(held)
                async for change in subscription.changes:
                    async with self._one_at_a_time:
                        try:
                            await self._handle(change)
                        except Exception:
                            _log.exception('could not handle %s', _named(change))

    async def _follow_templates(self, following: asyncio.Event):
        """Apply each edit. ``following`` is set once subscribed."""
        while True:
            async with self._templates.subscribe() as subscription:
                following.set()
                async for change in subscription.changes:
                    # an added or deleted template has no instances to bring up to date
                    if not isinstance(change, TemplateUpdated):
                        continue
                    async with self._one_at_a_time:
                        try:
                            await self._apply(change)
                        except Exception:
                            _log.exception('could not apply an edit of template %r', change.after.id)
            _log.warning('fell behind the template edits: those dropped do not reach the open instances')

    async def _apply(self, edit: TemplateUpdated):
        for write in await self._actions.rewrites(edit, self._steps.waiting_rewrites()):
            for replaced in write.replaces:
                self._steps.forget(replaced)
            await self._steps.run(Step(write.name, write.call, rewrite=write.rewrite))

    async def _handle(self, change: Change):
        match change:
            case SyncFinished():
                await self._steps.retry(began=change.began, complete=change.complete)
                if change.complete and not self._steps.trigger_waits():
                    began = _whole_seconds(change.began)
                    try:
                        await self._checkpoint.save(began)
                    except Exception:
                        _log.exception('could not save the checkpoint')
                    else:
                        self._handled_until = began
            case TaskAdded(task=task):
                await self._run_found((task,))
            case TaskUpdated():
                match what_happened(change):
                    case Completed() as completed:
                        await self._trigger(completed)
                    case Reopened() as reopened:
                        await self._take_back(reopened)
                    case None:
                        pass
            case _:
                pass

    async def _run_found(self, tasks: Iterable[Task]):
        """Run the triggers of the instances among ``tasks`` that were completed since the checkpoint."""
        for found in completed_since(tasks, self._handled_until):
            try:
                # The retry of a step that waits does what is left of its trigger.
                if not self._steps.waits_for(self._completion(found.instance)):
                    await self._trigger(found)
            except Exception:
                _log.exception('could not run the trigger of task %r', found.instance.uid)

    def _completion(self, instance: Task) -> Completion:
        return Completion(instance, instance.completed or self._now())

    async def _trigger(self, completed: Completed):
        """Run the template's actions in order, as the template is now."""
        instance = completed.instance
        # Two completions can have the same time, so the check before a retry can't tell them apart.
        self._steps.drop(instance.uid)
        completion = self._completion(instance)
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

    async def _take_back(self, reopened: Reopened):
        """Delete the follow-ups that nobody has touched."""
        if await self._definitions.template(reopened.template_id) is None:
            return
        for write in self._actions.deletes(reopened.instance):
            await self._steps.run(Step(write.name, write.call))

    def _still_completed(self, completion: Completion) -> bool:
        return completion.holds_in(self._reader.tasks())
