"""What decides when the local copy syncs."""

from calcify.sources.polling import Polling
from calcify.sources.source import ChangeSource

__all__ = ['ChangeSource', 'Polling']
