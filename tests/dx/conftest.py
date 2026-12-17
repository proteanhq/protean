"""Fixtures for the tests that check the skill pack."""

import sys
from collections.abc import Iterator

import pytest

from tests.dx.support import close_added_assets


@pytest.fixture(autouse=True)
def close_loaded_assets() -> Iterator[None]:
    """Close the domains of the assets a test loads, and remove their modules.

    A domain that stayed live would hold its asset's folder, and the next test
    that loads the asset would fail at ``init()``.
    """
    before = set(sys.modules)
    yield
    close_added_assets(before)
