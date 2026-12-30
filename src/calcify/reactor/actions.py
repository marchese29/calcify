"""What the actions of a completed trigger write (design doc sections 5.3 and 5.6)."""

import logging
from collections.abc import Sequence
from datetime import UTC
from functools import partial
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

from calcify.model.assignment import next_assignee
from calcify.model.instances import new_instance
from calcify.model.ports import Conflict, Definitions, NotFound, TaskReader, TaskWriter
from calcify.model.schedules import next_due, offset_due
from calcify.model.tasks import DueDate, TaskUid
from calcify.model.templates import Action, CreateAction, OffsetDue, ScheduleDue, Template, UpdateAction
from calcify.reactor.reactor import Write
from calcify.reactor.steps import Completion

_log = logging.getLogger(__name__)

# Neither this nor the form of the name may change: a restart would then create follow-ups again.
_NAMESPACE = UUID('c26fe224-dc66-4db6-88e3-166467825cd3')


def _derived_uid(position: int, completion: Completion) -> TaskUid:
    """The UID of what the action at ``position`` creates for this completion."""
    instance = completion.instance
    # The instance's own time: `completion.at` is the clock's when it has none, which a restart would change.
    time = '' if instance.completed is None else f'{instance.completed.astimezone(UTC):%Y%m%dT%H%M%SZ}'
    # the UID last, as it may hold any character
    return str(uuid5(_NAMESPACE, f'{position}:{time}:{instance.uid}'))


class TaskActions:
    """``Actions`` that writes tasks."""

    def __init__(self, *, writer: TaskWriter, reader: TaskReader, definitions: Definitions, timezone: ZoneInfo):
        self._writer = writer
        self._reader = reader
        self._definitions = definitions
        self._timezone = timezone

    async def writes(self, action: Action, position: int, completion: Completion) -> Sequence[Write]:
        match action:
            case CreateAction():
                uid = _derived_uid(position, completion)
                name = f'the create of task {uid!r} after task {completion.instance.uid!r}'
                return (Write(name, partial(self._create, action, uid, completion)),)
            case UpdateAction():
                return ()

    async def _create(self, action: CreateAction, uid: TaskUid, completion: Completion):
        """Create the follow-up, unless its UID is held. Everything is read again on each try."""
        if any(task.uid == uid for task in self._reader.tasks()):
            return
        template = await self._definitions.template(action.template_id)
        if template is None:
            raise NotFound(f'there is no template {action.template_id!r}')
        members = await self._definitions.members()
        list_id = template.list_id if action.list_id is None else action.list_id
        task = new_instance(
            template,
            uid=uid,
            list_id=list_id,
            due=self._due(action, template, completion),
            assignee=next_assignee(action.assignee, completion.instance.assignee, members),
            prev_uid=completion.instance.uid,
        )
        try:
            _ = await self._writer.create(task)
        except Conflict:
            # The store raises this for a 404 too, so the task may well not exist.
            _log.warning('the server refused to create task %r in list %r: the follow-up may be missing', uid, list_id)

    def _due(self, action: CreateAction, template: Template, completion: Completion) -> DueDate | None:
        instance = completion.instance
        match action.due:
            case ScheduleDue():
                previous_due = instance.due if instance.template_id == template.id else None
                return next_due(
                    template.schedule, completed=completion.at, previous_due=previous_due, timezone=self._timezone
                )
            case OffsetDue(offset=offset):
                return offset_due(offset, completed=completion.at, timezone=self._timezone)
