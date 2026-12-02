_SA_DATABASES = {
    "POSTGRESQL",
    "POSTGRESQL_PSYCOPG2",
    "SQLITE",
    "MSSQL",
    "MYSQL",
    "MARIADB",
}


def pytest_collection_modifyitems(config, items):
    """Deselect ``sa_provider`` tests when ``--db`` is not a SQLAlchemy database.

    Deselection keeps them out of the SKIPPED lines of the report.
    """
    db_option = config.getoption("--db", "MEMORY").upper()
    if db_option in _SA_DATABASES:
        return

    deselected = []
    remaining = []

    for item in items:
        if item.get_closest_marker("sa_provider"):
            deselected.append(item)
        else:
            remaining.append(item)

    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = remaining
