"""What decides when the local copy syncs."""

from calcify.sources.jmap_push import JmapPush
from calcify.sources.jmap_stream import open_jmap_stream
from calcify.sources.polling import Polling
from calcify.sources.source import ChangeSource

__all__ = ['ChangeSource', 'JmapPush', 'Polling', 'open_jmap_stream']
