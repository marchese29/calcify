"""New instances of templates, and what an instance copies from its template."""

from dataclasses import dataclass, replace

from calcify.model.tasks import Alarm, DueDate, ListId, MemberId, Task, TaskUid
from calcify.model.templates import Template


@dataclass(frozen=True, slots=True)
class Copied:
    """What an instance copies from its template."""

    summary: str
    description: str | None
    priority: int
    categories: tuple[str, ...]
    alarm: Alarm | None


def copied(template: Template) -> Copied:
    return Copied(
        summary=template.summary,
        description=template.description,
        priority=template.priority,
        categories=template.categories,
        alarm=template.alarm,
    )


def with_copied(task: Task, values: Copied, *, fields: bool = True) -> Task:
    """``task`` with ``values``, or with only their alarm if not ``fields``."""
    if fields:
        task = replace(
            task,
            summary=values.summary,
            description=values.description,
            priority=values.priority,
            categories=values.categories,
        )
    # an alarm is relative to the due date, and the codec refuses one without it
    return replace(task, alarm=None if task.due is None else values.alarm)


def new_instance(
    template: Template,
    *,
    uid: TaskUid,
    list_id: ListId,
    due: DueDate | None,
    assignee: MemberId | None,
    prev_uid: TaskUid | None,
) -> Task:
    """An open instance of ``template``, not yet written."""
    blank = Task(
        list_id=list_id,
        uid=uid,
        etag='',
        summary='',
        due=due,
        template_id=template.id,
        prev_uid=prev_uid,
        assignee=assignee,
    )
    return with_copied(blank, copied(template))
