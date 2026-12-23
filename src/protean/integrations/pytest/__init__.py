"""Pytest fixtures, query assertions and a plugin for testing a Protean domain.

``DomainFixture`` sets up the domain for a test run, activates it for each test
and tears it down. Pytest loads the plugin through the ``pytest11`` entry point.
The plugin sets ``PROTEAN_ENV`` before pytest loads ``conftest.py``.
The query assertions check query shape and the number of database round trips::

    from protean.integrations.pytest import assert_query_count

The adapter conformance plugin for every port is ``tests/conformance/conftest.py``
in a source checkout, with one folder per port under ``tests/conformance/``. The
older database-only plugin, ``protean.integrations.pytest.adapter_conformance``,
is deprecated: importing it raises ``RemovedInProtean021Warning``, and it is
removed in 0.21.0. Run ``protean test test-adapter --provider <name>`` from a
source checkout instead.

The event-sourcing test DSL is in [`protean.testing`][protean.testing]::

    from protean.testing import given
"""

from .query_assertions import (
    assert_no_overfetch,
    assert_no_subquery_wrap,
    assert_query_count,
    capture_queries,
)
from .testbed import DomainFixture

__all__ = [
    "DomainFixture",
    "assert_no_overfetch",
    "assert_no_subquery_wrap",
    "assert_query_count",
    "capture_queries",
]
