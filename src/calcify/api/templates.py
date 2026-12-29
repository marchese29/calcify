"""Template definitions (design doc 5 and 7.2)."""

from fastapi import APIRouter, status

from calcify.api.schemas import InstanceCreate, Template, TemplateCreate, TemplateId, TemplatePatch, WriteResult

router = APIRouter(prefix='/templates', tags=['templates'])


@router.post('', status_code=status.HTTP_201_CREATED)
async def create_template(body: TemplateCreate) -> Template:
    """Create a template. It creates no instance until started."""
    raise NotImplementedError


@router.patch('/{template_id}')
async def update_template(template_id: TemplateId, body: TemplatePatch) -> Template:
    """Change a template. Applies to open instances unless the template's settings opt out (design doc 6.6)."""
    raise NotImplementedError


@router.delete('/{template_id}', status_code=status.HTTP_204_NO_CONTENT)
async def delete_template(template_id: TemplateId) -> None:
    """Delete a template. Its instances stay in CalDAV and act as one-off tasks."""
    raise NotImplementedError


@router.post('/{template_id}/instances', status_code=status.HTTP_201_CREATED)
async def create_instance(template_id: TemplateId, body: InstanceCreate) -> WriteResult:
    """Create an instance of a template, such as the Start button for a template that isn't running."""
    raise NotImplementedError
