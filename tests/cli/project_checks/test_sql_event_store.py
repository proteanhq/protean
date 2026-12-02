"""An event-sourced aggregate's events land in the ``messages`` table of the
project's own database.

Runs inside a project that ``protean new`` generates with ``event_store=sql``,
under the project's own ``conftest.py``. The aggregate is registered when
pytest imports this file, before the session fixture initialises the domain.
"""

from scaffolded.domain import scaffolded as domain
from sqlalchemy import create_engine, text

from protean import apply
from protean.adapters.event_store.sql.store import SqlEventStore
from protean.fields import Float, Identifier


@domain.event(part_of="Account")
class AccountOpened:
    account_id = Identifier(required=True)


@domain.event(part_of="Account")
class Deposited:
    amount = Float(required=True)


@domain.aggregate(is_event_sourced=True)
class Account:
    balance = Float(default=0.0)

    @classmethod
    def open(cls, account_id: str) -> "Account":
        account = cls(id=account_id)
        account.raise_(AccountOpened(account_id=account_id))
        return account

    def deposit(self, amount: float) -> None:
        self.raise_(Deposited(amount=amount))

    @apply
    def opened(self, event: AccountOpened) -> None:
        self.balance = 0.0

    @apply
    def deposited(self, event: Deposited) -> None:
        self.balance += event.amount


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
