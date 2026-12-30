"""The status code for each way a task or template request is refused."""

from collections.abc import Generator
from contextlib import contextmanager

from fastapi import HTTPException, status

from calcify.api.template_bodies import UnknownId
from calcify.db import NoSuchTemplate
from calcify.model.assignment import UnknownMember
from calcify.model.ports import Conflict, NotFound, StoreError, UnwritableTask, WrongStatus
from calcify.model.templates import InvalidSchedule


@contextmanager
def answering_refusals(*, takes_if_match: bool) -> Generator[None]:
    """Turn a refusal into an ``HTTPException`` that says what was refused.

    ``takes_if_match`` says whether the route takes ``If-Match``, which decides what a ``Conflict`` is.
    """
    try:
        yield
    except NotFound as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except NoSuchTemplate as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, 'No such template') from error
    except Conflict as error:
        code = status.HTTP_412_PRECONDITION_FAILED if takes_if_match else status.HTTP_409_CONFLICT
        raise HTTPException(code, str(error)) from error
    except WrongStatus as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    except (InvalidSchedule, UnknownId, UnknownMember, UnwritableTask) as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    except StoreError as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(error)) from error
