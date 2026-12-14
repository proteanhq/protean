"""An event-sourced aggregate's events land in the ``messages`` table of the
project's own database.

Runs inside a project that ``protean new`` generates with ``event_store=sql``,
under the project's own ``conftest.py``. The caller copies ``account.py`` into
the project's package, so the domain registers ``Account`` when it initializes.
"""

from scaffolded.account.account import Account
from scaffolded.domain import scaffolded as domain
from sqlalchemy import create_engine, text

from protean.adapters.event_store.sql.store import SqlEventStore


def test_the_event_store_is_the_sql_store() -> None:
    assert type(domain.event_store._adapter) is SqlEventStore


def test_the_events_are_rows_in_the_default_database() -> None:
    account = Account.open("acc-1")
    account.deposit(25.0)
    domain.repository_for(Account).add(account)

    uri = domain.config["databases"]["default"]["database_uri"]
    engine = create_engine(uri)
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT stream_name, position, type FROM messages "
                    "ORDER BY global_position"
                )
            ).all()
    finally:
        engine.dispose()

    assert [tuple(row) for row in rows] == [
        ("scaffolded::account-acc-1", 0, "Scaffolded.AccountOpened.v1"),
        ("scaffolded::account-acc-1", 1, "Scaffolded.Deposited.v1"),
    ]
    assert domain.repository_for(Account).get("acc-1").balance == 25.0
