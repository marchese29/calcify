"""New instances of templates."""

from calcify.model.tasks import DueDate, ListId, MemberId, Task, TaskUid
from calcify.model.templates import Template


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
    return Task(
        list_id=list_id,
        uid=uid,
        etag='',
        summary=template.summary,
        description=template.description,
        due=due,
        priority=template.priority,
        categories=template.categories,
        # an alarm is relative to the due date, and the codec refuses one without it
        alarm=None if due is None else template.alarm,
        template_id=template.id,
        prev_uid=prev_uid,
        assignee=assignee,
    )
