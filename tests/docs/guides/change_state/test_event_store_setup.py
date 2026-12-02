"""Each test writes account ``acc-001`` itself.

The example runs on the default memory event store. The account gets an
``AccountOpened`` event at position 0, then one ``Deposited`` event per deposit.
The tests at the end load the page's ``sql`` event store configurations.
"""

import inspect
from datetime import UTC, datetime

import pytest
from sqlalchemy.engine import make_url

from protean.adapters.event_store.sql.store import SqlEventStore
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ObjectNotFoundError
from tests.docs.support import domain_from_config, load_example
from tests.shared import POSTGRES_URI, provider_adapter
from tests.support.migrations import fresh_database

pytestmark = pytest.mark.no_test_domain

DEPOSITS = (10.0, 20.0, 30.0, 40.0, 50.0, 60.0)


class FixedClock:
    def __init__(self, now: datetime):
        self._now = now

    def now(self) -> datetime:
        return self._now


@pytest.fixture
def example():
    module = load_example("guides/change-state/event-store-setup/001.py")
    module.domain.init(traverse=False)
    with module.domain.domain_context():
        yield module
    module.domain.event_store._adapter.clear()


def open_account(example, deposits):
    account = example.Account.open("acc-001")
    for amount in deposits:
        account.deposit(amount)
    example.domain.repository_for(example.Account).add(account)


def test_the_example_uses_the_memory_event_store(example):
    assert example.domain.config["event_store"]["provider"] == "memory"


def test_read_returns_the_appended_events_with_their_payloads(example):
    open_account(example, DEPOSITS)

    messages, _, _, _ = example.read_account_events()

    assert len(messages) == 7
    assert messages[0].metadata.headers.type == "Myapp.AccountOpened.v1"
    assert messages[0].data == {"account_id": "acc-001"}
    assert messages[1].metadata.headers.type == "Myapp.Deposited.v1"
    assert messages[1].data == {"amount": 10.0}
    assert [message.data["amount"] for message in messages[1:]] == list(DEPOSITS)


def test_read_finds_nothing_before_the_account_is_written(example):
    messages, later, last, deposited = example.read_account_events()

    assert messages == []
    assert later == []
    assert last is None
    assert deposited == 0.0


def test_read_from_a_position_skips_the_earlier_events(example):
    open_account(example, DEPOSITS)

    _, later, _, _ = example.read_account_events()

    # Positions 5 and 6 hold the last two deposits.
    assert [message.data["amount"] for message in later] == [50.0, 60.0]


def test_read_last_message_returns_the_latest_event(example):
    open_account(example, DEPOSITS)

    _, _, last, _ = example.read_account_events()

    assert last.metadata.headers.type == "Myapp.Deposited.v1"
    assert last.data == {"amount": 60.0}


def test_read_all_pages_through_the_whole_category(example):
    open_account(example, DEPOSITS)

    _, _, _, deposited = example.read_account_events()

    assert deposited == sum(DEPOSITS)


def test_the_category_is_read_through_read_all_in_pages_of_1000(example, monkeypatch):
    # Seven events fit in one page, so the sum alone cannot tell `read_all`
    # from a single `read`. A stream long enough to need a second page takes
    # minutes to write to the memory store, so record the call instead.
    open_account(example, DEPOSITS)
    store = example.domain.event_store
    calls = []
    read_all = store.read_all

    def recording_read_all(stream, **kwargs):
        calls.append((stream, kwargs))
        return read_all(stream, **kwargs)

    monkeypatch.setattr(store, "read_all", recording_read_all)

    _, _, _, deposited = example.read_account_events()

    assert calls == [("myapp::account", {"page_size": 1000})]
    assert deposited == sum(DEPOSITS)
    # The adapter's delegate always passes ``page_size`` on, so the recorded
    # call alone cannot show that the example sets it.
    source = inspect.getsource(example.read_account_events)
    assert 'store.read_all("myapp::account", page_size=1000)' in source


def test_the_account_replays_from_its_events(example):
    open_account(example, DEPOSITS)

    account = example.domain.repository_for(example.Account).get("acc-001")

    assert account.id == "acc-001"
    assert account.balance == sum(DEPOSITS)
    assert account._version == 6


def test_temporal_queries_load_the_account_at_a_version_and_a_time(example):
    repo = example.domain.repository_for(example.Account)

    # Two deposits before noon on 15 June 2024, four after it.
    example.domain.clock = FixedClock(datetime(2024, 6, 15, 11, 0, tzinfo=UTC))
    open_account(example, DEPOSITS[:2])
    example.domain.clock = FixedClock(datetime(2024, 6, 15, 13, 0, tzinfo=UTC))
    account = repo.get("acc-001")
    for amount in DEPOSITS[2:]:
        account.deposit(amount)
    repo.add(account)

    at_version, as_of = example.account_history("acc-001")

    assert at_version._version == 5
    assert at_version.balance == sum(DEPOSITS[:5])
    assert as_of._version == 2
    assert as_of.balance == sum(DEPOSITS[:2])


def test_temporal_query_fails_when_no_event_is_that_old(example):
    open_account(example, DEPOSITS)  # written now, long after June 2024

    with pytest.raises(ObjectNotFoundError, match="no events on or before"):
        example.account_history("acc-001")


SQL_SHARED = "guides/change-state/event-store-setup/sql_shared.toml"
SQL_OWN_DATABASE = "guides/change-state/event-store-setup/sql_own_database.toml"


def test_the_shared_sql_store_commits_with_the_unit_of_work(tmp_path, monkeypatch):
    # The configuration names `myapp.db` relative to the working directory.
    monkeypatch.chdir(tmp_path)
    domain = domain_from_config(SQL_SHARED, tmp_path)
    domain.init(traverse=False)
    with domain.domain_context():
        store = domain.event_store._adapter
        try:
            store.create_schema()
            assert type(store) is SqlEventStore
            assert store.get_connection() is provider_adapter(domain)._engine

            with pytest.raises(RuntimeError, match="rolled back"):
                with UnitOfWork():
                    store.write_message("order-1", "Placed", {})
                    raise RuntimeError("rolled back")
            with UnitOfWork():
                store.write_message("order-1", "Confirmed", {})

            assert [m["type"] for m in store.get_stream_messages("order-1")] == [
                "Confirmed"
            ]
            assert (tmp_path / "myapp.db").is_file()
        finally:
            store.drop_schema()
            store.close()
            provider_adapter(domain).close()


@pytest.mark.postgresql
def test_the_sql_store_with_its_own_database_writes_there(tmp_path, monkeypatch):
    with fresh_database(POSTGRES_URI) as events_url:
        monkeypatch.setenv("DATABASE_URL", POSTGRES_URI)
        monkeypatch.setenv("SQL_EVENT_STORE_URL", events_url)
        domain = domain_from_config(SQL_OWN_DATABASE, tmp_path)
        domain.init(traverse=False)
        with domain.domain_context():
            store = domain.event_store._adapter
            try:
                store.create_schema()
                assert type(store) is SqlEventStore
                assert store.get_connection() is not provider_adapter(domain)._engine
                assert (
                    store.get_connection().url.database == make_url(events_url).database
                )

                store.write_message("order-1", "Placed", {"total": 10})

                assert [m["data"] for m in store.get_stream_messages("order-1")] == [
                    {"total": 10}
                ]
            finally:
                store.drop_schema()
                store.close()
                provider_adapter(domain).close()
