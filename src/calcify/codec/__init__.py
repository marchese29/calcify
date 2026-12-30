"""Turns the iCalendar text of one CalDAV object into a model task, and writes a task back into that text.

It does no I/O, and it is the only module that knows the format.
"""

from calcify.codec.reading import NoTask, UnreadableTask, decode
from calcify.codec.writing import create, update
from calcify.model.ports import UnwritableTask

__all__ = ['NoTask', 'UnreadableTask', 'UnwritableTask', 'create', 'decode', 'update']
