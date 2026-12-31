"""An event loop whose clock is virtual, so that a test of a timing rule waits for no real time.

Use it as ``asyncio.run(..., loop_factory=VirtualTimeLoop)``. It is only for fakes in the loop's own thread: real
sockets and worker threads would not hold the clock back.
"""

import asyncio
import selectors


class _JumpingSelector(selectors.DefaultSelector):
    """Instead of waiting for the loop's next timer, moves the time on to it."""

    def __init__(self):
        super().__init__()
        self.now = 0.0

    def select(self, timeout: float | None = None) -> list[tuple[selectors.SelectorKey, int]]:
        # The loop gives no timeout when nothing is ready to run and no timer is set.
        if timeout is None:
            raise RuntimeError('nothing is left that could end the wait')
        self.now += timeout
        return super().select(0)


class VirtualTimeLoop(asyncio.SelectorEventLoop):
    """Its time starts at 0. A wait that nothing can end raises ``RuntimeError`` instead of hanging."""

    def __init__(self):
        self._clock = _JumpingSelector()
        super().__init__(self._clock)

    def time(self) -> float:
        return self._clock.now
