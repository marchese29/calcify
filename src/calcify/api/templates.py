"""Template definitions (design doc 5 and 7.2)."""

from datetime import datetime
from uuid import uuid4

from fastapi import APIRouter, status
from fastapi.concurrency import run_in_threadpool

from calcify.api.context import AttachedContext, Context
from calcify.api.refusals import answering_refusals
from calcify.api.schemas import InstanceCreate, Template, TemplateCreate, TemplateId, TemplatePatch, WriteResult
from calcify.api.template_bodies import KnownIds, UnknownId, new_template, patched_template
from calcify.api.wire import wire_template, wire_write_result
from calcify.db import NoSuchTemplate
from calcify.model.assignment import assign, assignee_in_turn
from calcify.model.first_dates import first_date_gained
from calcify.model.instances import new_instance
from calcify.model.ports import NotFound
from calcify.model.schedules import due_of, first_occurrence, one_time_occurrence, started

router = APIRouter(prefix='/templates', tags=['templates'])


async def _known_ids(context: Context) -> KnownIds:
    async with context.feed.subscribe() as subscription:
        lists = frozenset(task_list.id for task_list in subscription.lists)
    members = await run_in_threadpool(context.database.members)
    templates = await run_in_threadpool(context.database.templates)
    return KnownIds(lists, frozenset(member.id for member in members), frozenset(template.id for template in templates))


@router.post('', status_code=status.HTTP_201_CREATED)
async def create_template(body: TemplateCreate, context: AttachedContext) -> Template:
    """Create a template. It creates no instance until started."""
    known = await _known_ids(context)
    with answering_refusals(takes_if_match=False):
        template = new_template(str(uuid4()), body, known)
    await context.templates.add(template)
    return wire_template(template)


@router.patch('/{template_id}')
async def update_template(template_id: TemplateId, body: TemplatePatch, context: AttachedContext) -> Template:
    """Change a template, and its open instances too if ``change_open_instances`` says so (design doc 6.6)."""
    known = await _known_ids(context)
    with answering_refusals(takes_if_match=False):
        template = await context.templates.change(
            template_id,
            lambda held: patched_template(held, body, known),
            change_open_instances=body.change_open_instances,
        )
    return wire_template(template)


@router.delete('/{template_id}', status_code=status.HTTP_204_NO_CONTENT)
async def delete_template(template_id: TemplateId, context: AttachedContext) -> None:
    """Delete a template. Its instances stay in CalDAV and act as one-off tasks."""
    with answering_refusals(takes_if_match=False):
        await context.templates.remove(template_id)


@router.post('/{template_id}/instances', status_code=status.HTTP_201_CREATED)
async def create_instance(template_id: TemplateId, body: InstanceCreate, context: AttachedContext) -> WriteResult:
    """Create an instance of a template: Start for one that isn't running, or "Do one now" with ``one_time``."""
    with answering_refusals(takes_if_match=False):
        template = await run_in_threadpool(context.database.template, template_id)
        if template is None:
            raise NoSuchTemplate(template_id)
        members = await run_in_threadpool(context.database.members)
        one_time = bool(body.one_time)
        today = datetime.fromtimestamp(context.clock(), context.timezone).date()
        # "Do one now" gives the chore no first date
        schedule = template.schedule if one_time else started(template.schedule, today)
        due = body.due
        if due is None:
            occurrence = one_time_occurrence if one_time else first_occurrence
            due = due_of(occurrence(schedule, template.due_rule, today=today, timezone=context.timezone))
        instance = new_instance(
            template,
            uid=str(uuid4()),
            list_id=template.list_id if body.list_id is None else body.list_id,
            due=due,
            assignee=assignee_in_turn(template, context.reader.tasks(), members, just_finished=None),
            prev_uid=None,
            one_time=one_time,
        )
        # one that is named wins, whoever's turn it is
        task = instance if body.assignee is None else assign(instance, body.assignee, members)
        try:
            stored = await context.writer.create(task)
        except NotFound as error:
            # The list is not part of the path here, so it is an id that names nothing.
            raise UnknownId(str(error)) from error
        # after the write, so that a Start that fails leaves the date unset
        if (starts := first_date_gained(template.schedule, schedule)) is not None:
            _ = await context.templates.set_first_date(template, starts)
        return wire_write_result(stored)
