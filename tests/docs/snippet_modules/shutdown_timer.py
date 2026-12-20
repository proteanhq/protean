"""Let a page decide when the snippet runner's shutdown timer starts counting.

Pages in ``tests/docs/test_snippets_runner.py`` import this module.
"""

import sys
import threading
from collections.abc import Callable


def wait_before_counting(wait: Callable[[], None]) -> None:
    """Make the shutdown timer call ``wait`` on its own thread before it counts."""

    class ShutdownTimer(threading.Timer):
        def start(self) -> None:
            # The runner closes its report before it starts the shutdown timer.
            self.ends_shutdown = sys.modules["__main__"].report.closed
            super().start()

        def run(self) -> None:
            if self.ends_shutdown:
                wait()
            super().run()

    threading.Timer = ShutdownTimer  # type: ignore[misc]
