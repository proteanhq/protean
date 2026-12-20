"""Wait for an event that a background task sets, without a time limit."""

from __future__ import annotations

import asyncio

import pytest


async def wait_for_event(event: asyncio.Event, task: asyncio.Task) -> None:
    """Return once ``event`` is set. Fail the test if ``task`` ends first.

    An exception that ended ``task`` is raised here.
    """
    waiter = asyncio.create_task(event.wait())
    await asyncio.wait({waiter, task}, return_when=asyncio.FIRST_COMPLETED)
    if event.is_set():
        return
    waiter.cancel()
    await task
    pytest.fail("The task ended before it set the event")
