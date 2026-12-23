import pytest

from tests.shared import MSSQL_URI
from tests.support.migrations import (
    assert_db_drop_leaves_the_unowned_table,
    fresh_database,
    make_project,
)

pytestmark = [pytest.mark.mssql, pytest.mark.no_test_domain]


def test_db_drop_removes_the_domains_table_and_leaves_an_unowned_one(
    tmp_path, monkeypatch
):
    with fresh_database(MSSQL_URI) as url:
        project = make_project(
            tmp_path,
            monkeypatch,
            {"default": {"provider": "mssql", "database_uri": url}},
        )
        assert_db_drop_leaves_the_unowned_table(project, url)
