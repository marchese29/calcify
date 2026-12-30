"""The local copy of every task, and the changes it publishes."""

from calcify.state.local_copy import MAX_PENDING_CHANGES, State, load_state

__all__ = ['MAX_PENDING_CHANGES', 'State', 'load_state']
