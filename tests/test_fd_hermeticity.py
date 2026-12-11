"""Check that the autouse fixtures in ``tests/conftest.py`` close event loops and test clients.

The fixtures track each event loop and each Starlette or FastAPI ``TestClient``
that a test creates. They close them at teardown. Without them, the suite keeps
opening file descriptors until it raises ``OSError: Too many open files``.

Teardown runs only after a test finishes, so each check is a pair of tests. The
first test records a resource it created. The second asserts that the teardown
between them closed it. The suite runs in one process and in definition order,
with no ``pytest-xdist``, so the first test of a pair always runs first. Without the trackers, the second test of each pair
fails.
"""

import asyncio
from typing import Any

import pytest

# The recording test stores a resource here, and the checking test reads it back.
_stash: dict[str, Any] = {}


class TestEventLoopReclamation:
    def test_loop_created_in_a_test_is_open(self) -> None:
        # ``tests/conftest.py`` patches asyncio.new_event_loop to track each loop it returns.
        loop = asyncio.new_event_loop()
        _stash["loop"] = loop
        assert not loop.is_closed()

    def test_prior_test_loop_was_closed_at_teardown(self) -> None:
        loop = _stash.get("loop")
        if loop is None:
            pytest.skip("recording test did not run in this session")
        assert loop.is_closed(), (
            "auto_set_and_close_loop should have closed the loop created in the "
            "previous test; a leaked loop keeps its self-pipe descriptors open"
        )


async def _minimal_asgi_app(scope: Any, receive: Any, send: Any) -> None:
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


class TestTestClientReclamation:
    def test_client_created_in_a_test_is_open(self) -> None:
        testclient = pytest.importorskip("starlette.testclient")
        client = testclient.TestClient(_minimal_asgi_app)
        _stash["client"] = client
        assert client.is_closed is False

    def test_prior_test_client_was_closed_at_teardown(self) -> None:
        client = _stash.get("client")
        if client is None:
            pytest.skip("recording test did not run in this session")
        assert client.is_closed is True, (
            "_close_test_clients should have closed the TestClient created in "
            "the previous test; a leaked client keeps its httpx sockets open"
        )
