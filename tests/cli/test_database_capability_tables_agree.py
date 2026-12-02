"""Two copies of the database capability table must stay equal.

``protean test`` picks the marker expression for a ``--db`` leg in
``src/protean/cli/test.py``. It reads ``TestRunner.database_capabilities`` and
``database_capability_markers`` there. The generic conformance conftest
deselects on the same information from its own ``_DB_CAPABILITY_MARKERS``.
Neither reads the other. A provider added to one copy alone runs a leg with the
wrong set of tests. With too few tests, a capability goes untested and nothing
fails. Too many tests fail the leg for a capability the provider never claimed.
"""

import pytest

from protean.cli.test import TestRunner
from tests.adapters.database.generic.conftest import (
    _ALL_CAPABILITY_MARKERS,
    _DB_CAPABILITY_MARKERS,
)

# This guard compares two dicts and touches no database, so it opts out of the
# autouse domain.
pytestmark = pytest.mark.no_test_domain


def cli_markers_by_database():
    """Flatten the CLI's two-step table into ``{database: {marker, ...}}``."""
    runner = TestRunner()
    return {
        database: runner.database_capability_markers[capability]
        for database, capability in runner.database_capabilities.items()
    }


def test_both_copies_cover_the_same_databases():
    assert set(cli_markers_by_database()) == set(_DB_CAPABILITY_MARKERS)


def test_both_copies_agree_on_every_database():
    assert cli_markers_by_database() == _DB_CAPABILITY_MARKERS


def test_every_marker_used_is_a_known_capability_marker():
    """A typo in either copy would otherwise deselect or select nothing."""
    for database, markers in _DB_CAPABILITY_MARKERS.items():
        assert markers <= _ALL_CAPABILITY_MARKERS, database
