"""Turns the iCalendar text of one CalDAV object into a model task.

It does no I/O, and it is the only module that knows the format.
"""

from calcify.codec.reading import UnreadableTask, decode

__all__ = ['UnreadableTask', 'decode']
