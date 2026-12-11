"""Mark every diagnostics test ``no_test_domain``.

Each test builds its own ``Domain`` to trigger one diagnostic. The autouse
``test_domain`` fixture in ``tests/conftest.py`` would add setup and an unwanted
active ``domain_context()``.
"""

import pytest


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if "ir/diagnostics/" in item.nodeid:
            item.add_marker(pytest.mark.no_test_domain)
