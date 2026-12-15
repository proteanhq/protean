"""Fixtures for the tests that check the ``docs_src`` examples."""

import sys
from collections.abc import Iterator

import pytest

from tests.docs.support import close_added_examples


@pytest.fixture(autouse=True)
def close_loaded_examples() -> Iterator[None]:
    """Close the domains of the examples a test loads, and remove their modules.

    A domain that stayed live would hold its example's folder, and the next
    test that loads the example would fail at ``init()``.
    """
    before = set(sys.modules)
    yield
    close_added_examples(before)
