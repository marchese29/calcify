"""The local copy of every task, and the changes it publishes."""

from calcify.state.local_copy import State, load_state
from calcify.state.subscriber import MAX_PENDING_CHANGES

__all__ = ['MAX_PENDING_CHANGES', 'State', 'load_state']
