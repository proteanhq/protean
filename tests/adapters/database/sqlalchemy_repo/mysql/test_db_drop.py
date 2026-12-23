import pytest

from tests.shared import MARIADB_URI, MYSQL_URI
from tests.support.migrations import (
    assert_db_drop_leaves_the_unowned_table,
    fresh_database,
    make_project,
)

pytestmark = [pytest.mark.mysql, pytest.mark.no_test_domain]


@pytest.mark.parametrize(
    "server_url",
    [
        pytest.param(MYSQL_URI, id="mysql"),
        pytest.param(MARIADB_URI, id="mariadb"),
    ],
)
def test_db_drop_removes_the_domains_table_and_leaves_an_unowned_one(
    tmp_path, monkeypatch, server_url
):
    with fresh_database(server_url) as url:
        project = make_project(
            tmp_path,
            monkeypatch,
            {"default": {"provider": "mysql", "database_uri": url}},
        )
        assert_db_drop_leaves_the_unowned_table(project, url)
