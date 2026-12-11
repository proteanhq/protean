"""Shared fixtures for the serialization round-trip suite.

The suite runs against its own ``serialization_domain`` from ``strategies.py``.
Every module here is marked ``no_test_domain``, so the autouse ``test_domain``
fixture stays off. The fixture below enters the domain context once per module.
Function scope would fail Hypothesis' ``function_scoped_fixture`` health check.
Serialization only reads the context, so a module's examples can share it.

Each test takes its Hypothesis settings from the ``roundtrip_settings`` decorator
in ``strategies.py``. A loaded profile would change process-wide Hypothesis state
from this sub-directory conftest.
"""

import pytest

from tests.serialization.strategies import serialization_domain


@pytest.fixture(autouse=True, scope="module")
def _serialization_domain_context():
    with serialization_domain.domain_context():
        yield
