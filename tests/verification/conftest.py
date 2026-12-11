"""Activate ``verification_domain`` once per module for the property suite.

These tests use their own ``verification_domain`` from ``strategies.py`` in place
of the autouse ``test_domain`` fixture, so every module here is marked
``no_test_domain``. Module scope keeps Hypothesis' ``function_scoped_fixture``
health check from failing.
"""

import pytest

from tests.verification.strategies import verification_domain


@pytest.fixture(autouse=True, scope="module")
def _verification_domain_context():
    with verification_domain.domain_context():
        yield
