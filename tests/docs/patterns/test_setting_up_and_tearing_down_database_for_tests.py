"""Each example folder holds one ``conftest.py`` the page shows and a test module.

The test module uses the conftest's fixtures. Each test in a pair first
checks that a store is empty. If data leaked, the second test to run fails.
"""

import pytest

from tests.docs.support import outcome_counts, run_example_tests

pytestmark = pytest.mark.no_test_domain


def _assert_passed(result, count):
    assert result.returncode == 0, result.stdout + result.stderr
    assert outcome_counts(result) == {"passed": count}


def test_the_in_memory_conftest_resets_data_between_tests():
    _assert_passed(
        run_example_tests(
            "patterns/setting-up-and-tearing-down-database-for-tests/in_memory/test_orders.py"
        ),
        3,
    )


# The memory event store keeps its messages in its own list, so only
# clean_data's event-store line empties it, and the event-store pair checks
# that line ran.
def test_the_manual_cleanup_resets_the_database_and_the_broker():
    _assert_passed(
        run_example_tests(
            "patterns/setting-up-and-tearing-down-database-for-tests/manual_cleanup/test_cleanup.py"
        ),
        6,
    )
