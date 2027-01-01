"""Member management, for the admin (design doc 6.9)."""

from fastapi import APIRouter, Depends, HTTPException, status

from calcify.api.context import AttachedContext, is_admin
from calcify.api.schemas import Member, MemberId, MemberPatch
from calcify.api.session import SignedInMember
from calcify.api.wire import wire_member
from calcify.db import NoSuchMember


def _require_admin(member: SignedInMember, context: AttachedContext):
    """403 unless the signed-in member is the admin. With no admin in the context, nobody is."""
    if not is_admin(context, member.id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, 'Only the admin may manage members')


# A dependency, so that it refuses before the body is validated.
router = APIRouter(prefix='/members', tags=['members'], dependencies=[Depends(_require_admin)])


def _no_such_member() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, 'No such member')


@router.get('')
def list_members(context: AttachedContext) -> list[Member]:
    """Every member."""
    return [wire_member(member) for member in context.database.members()]


@router.patch('/{member_id}')
async def rename_member(member_id: MemberId, body: MemberPatch, context: AttachedContext) -> Member:
    """Rename a member. The id never changes."""
    try:
        member = await context.membership.rename(member_id, body.name)
    except NoSuchMember:
        raise _no_such_member() from None
    return wire_member(member)


@router.delete('/{member_id}', status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(member_id: MemberId, context: AttachedContext) -> None:
    """Remove a member. Their tasks keep the id."""
    if is_admin(context, member_id):
        raise HTTPException(status.HTTP_409_CONFLICT, 'The admin cannot be removed')
    try:
        _ = await context.membership.remove(member_id)
    except NoSuchMember:
        raise _no_such_member() from None
