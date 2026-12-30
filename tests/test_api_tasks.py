"""The task routes."""

import asyncio

import pytest

from calcify.api import Context
from calcify.model.ports import NotFound
from tests.state.helpers import task


def test_the_attached_writer_is_a_local_copy_that_holds_no_lists(attached: Context):
    with pytest.raises(NotFound):
        _ = asyncio.run(attached.writer.create(task('a')))
