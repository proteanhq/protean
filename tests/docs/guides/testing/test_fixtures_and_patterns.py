"""Each example folder holds the page's ``conftest.py`` and a test module that uses it.

The application-tests folder holds the page's BDD steps, and
``test_application_tests.py`` runs them.
"""

import ast

import pytest

from tests.docs.support import DOCS_SRC, outcome_counts, run_example_tests
from tests.shared import MESSAGE_DB_URI, POSTGRES_URI, REDIS_URI

pytestmark = pytest.mark.no_test_domain


def test_the_minimal_conftest_and_clock_examples_pass():
    result = run_example_tests(
        "guides/testing/fixtures-and-patterns/minimal/test_patterns.py"
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert outcome_counts(result) == {"passed": 6}


# A bare "sqlite" id would become a keyword, and the suite's conftest skips a
# test with that keyword unless --sqlite is given. SQLite needs no service.
@pytest.mark.parametrize(
    "env",
    [
        pytest.param({}, id="default-memory"),
        pytest.param({"TEST_DB": "sqlite"}, id="sqlite-adapter"),
        pytest.param(
            {"TEST_DB": "postgresql", "DATABASE_URL": POSTGRES_URI},
            id="postgresql",
            marks=pytest.mark.postgresql,
        ),
        pytest.param({"REDIS_URL": REDIS_URI}, id="redis", marks=pytest.mark.redis),
        pytest.param(
            {"MESSAGE_DB_URL": MESSAGE_DB_URI},
            id="message_db",
            marks=pytest.mark.message_db,
        ),
        pytest.param(
            {
                "TEST_DB": "postgresql",
                "DATABASE_URL": POSTGRES_URI,
                "REDIS_URL": REDIS_URI,
                "MESSAGE_DB_URL": MESSAGE_DB_URI,
            },
            id="every-adapter",
            marks=[
                pytest.mark.postgresql,
                pytest.mark.redis,
                pytest.mark.message_db,
            ],
        ),
    ],
)
def test_the_integration_ready_conftest_follows_the_environment(env):
    result = run_example_tests(
        "guides/testing/fixtures-and-patterns/integration_ready/test_provider.py",
        env=env,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert outcome_counts(result) == {"passed": 4}


def test_the_manual_cleanup_resets_data_between_tests():
    result = run_example_tests(
        "guides/testing/fixtures-and-patterns/manual_cleanup/test_cleanup.py"
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert outcome_counts(result) == {"passed": 4}


def test_the_library_tests_register_module_level_classes_in_a_per_test_domain():
    result = run_example_tests(
        "guides/testing/fixtures-and-patterns/library/test_library.py"
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert outcome_counts(result) == {"passed": 2}


@pytest.mark.parametrize(
    "path",
    [
        "guides/testing/fixtures-and-patterns/library/test_library.py",
        "patterns/testing-event-driven-flows/test_error_handling.py",
    ],
)
def test_library_path_tests_initialise_their_domain_without_traversal(path):
    # `init(traverse=False)` claims no folder, so the per-test domain leaves the
    # folder to the application's domain.
    tree = ast.parse((DOCS_SRC / path).read_text())
    init_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "init"
    ]

    assert init_calls
    for call in init_calls:
        traverse = [kw.value for kw in call.keywords if kw.arg == "traverse"]
        assert len(traverse) == 1 and isinstance(traverse[0], ast.Constant)
        assert traverse[0].value is False
