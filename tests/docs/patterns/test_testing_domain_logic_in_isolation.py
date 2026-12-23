import pytest

from tests.docs.support import outcome_counts, run_example_tests

pytestmark = pytest.mark.no_test_domain


def test_the_aggregate_tests_pass():
    result = run_example_tests(
        "patterns/testing-domain-logic-in-isolation/test_aggregates.py"
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert outcome_counts(result) == {"passed": 2}
