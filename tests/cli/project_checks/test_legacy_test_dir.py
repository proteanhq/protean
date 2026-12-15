"""A custom ``--test-dir`` test that reads the old ``--db`` option."""

import pytest


@pytest.mark.basic_storage
def test_db_names_the_provider(request):
    assert request.config.getoption("db") == "MEMORY"
