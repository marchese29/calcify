"""Template definitions (design doc 5 and 7.2)."""

from uuid import uuid4

from fastapi import APIRouter, status
from fastapi.concurrency import run_in_threadpool

from calcify.api.context import AttachedContext, Context
from calcify.api.refusals import answering_refusals
from calcify.api.schemas import InstanceCreate, Template, TemplateCreate, TemplateId, TemplatePatch, WriteResult
from calcify.api.template_bodies import KnownIds, new_template, patched_template
from calcify.api.wire import wire_template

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
    """Change a template. Applies to open instances unless the template's settings opt out (design doc 6.6)."""
    known = await _known_ids(context)
    with answering_refusals(takes_if_match=False):
        template = await context.templates.change(template_id, lambda held: patched_template(held, body, known))
    return wire_template(template)


@router.delete('/{template_id}', status_code=status.HTTP_204_NO_CONTENT)
async def delete_template(template_id: TemplateId, context: AttachedContext) -> None:
    """Delete a template. Its instances stay in CalDAV and act as one-off tasks."""
    with answering_refusals(takes_if_match=False):
        await context.templates.remove(template_id)


@router.post('/{template_id}/instances', status_code=status.HTTP_201_CREATED)
async def create_instance(template_id: TemplateId, body: InstanceCreate) -> WriteResult:
    """Create an instance of a template, such as the Start button for a template that isn't running."""
    raise NotImplementedError
