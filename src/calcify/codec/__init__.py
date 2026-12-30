"""Turns the iCalendar text of one CalDAV object into a model task, and writes a task back into that text.

It does no I/O, and it is the only module that knows the format.
"""

from calcify.codec.reading import UnreadableTask, decode
from calcify.codec.writing import UnwritableTask, create, update

__all__ = ['UnreadableTask', 'UnwritableTask', 'create', 'decode', 'update']
