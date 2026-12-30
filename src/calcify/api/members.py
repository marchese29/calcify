"""Member management, for the admin (design doc 6.9)."""

from fastapi import APIRouter, status

from calcify.api.schemas import Member, MemberId, MemberPatch

router = APIRouter(prefix='/members', tags=['members'])


@router.get('')
async def list_members() -> list[Member]:
    """Every member."""
    raise NotImplementedError


@router.patch('/{member_id}')
async def rename_member(member_id: MemberId, body: MemberPatch) -> Member:
    """Rename a member. The id never changes."""
    raise NotImplementedError


@router.delete('/{member_id}', status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(member_id: MemberId) -> None:
    """Remove a member. Their tasks keep the id."""
    raise NotImplementedError
