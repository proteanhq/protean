import inspect
import re

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    apply,
    current_domain,
    handle,
)
from protean.fields import Float, Identifier
from protean.server import Engine
from protean.utils.outbox import reconcile_outbox
from protean.utils.processing import Priority, current_priority, processing_priority
from tests.docs.support import DOCS, load_example

pytestmark = pytest.mark.no_test_domain

STREAMS = (
    "crm::customer",
    "crm::customer:backfill",
    "crm::product",
    "crm::product:backfill",
)


def _published(example, run):
    domain = example.domain
    with domain.domain_context():
        run(example)
        Engine(domain, test_mode=True).run()
        broker = domain.brokers["default"]
        return {
            stream: [payload["data"] for _, payload in broker.read(stream, "t", 10)]
            for stream in STREAMS
        }


def _row_priorities(example) -> dict[str, int]:
    """Map each customer or product ID to the priority of its outbox row."""
    domain = example.domain
    with domain.domain_context():
        rows = domain._get_outbox_repo("default").query.all().items
    return {
        row.data.get("customer_id") or row.data.get("product_id"): row.priority
        for row in rows
    }


def _update(example, customer_id):
    return example.UpdateCustomer(customer_id=customer_id, loyalty_tier="GOLD")


def test_low_priority_commands_publish_to_the_backfill_stream():
    example = load_example("guides/server/using-priority-lanes/001/domain.py")

    published = _published(example, lambda ex: ex.backfill_loyalty_tiers())

    assert sorted(e["customer_id"] for e in published["crm::customer:backfill"]) == [
        "cust-1",
        "cust-2",
    ]
    assert published["crm::customer"] == []
    assert current_priority() == Priority.NORMAL


def test_the_explicit_priority_parameter_routes_one_command_to_backfill():
    example = load_example("guides/server/using-priority-lanes/001/domain.py")

    published = _published(example, lambda ex: ex.reindex_catalog())

    assert [e["product_id"] for e in published["crm::product:backfill"]] == ["SKU-001"]
    assert published["crm::product"] == []
    assert _row_priorities(example) == {"SKU-001": Priority.BULK}


def test_the_innermost_context_wins():
    example = load_example("guides/server/using-priority-lanes/001/domain.py")

    published = _published(
        example,
        lambda ex: ex.process_nested(
            _update(ex, "cust-1"), _update(ex, "cust-2"), _update(ex, "cust-3")
        ),
    )

    assert [e["customer_id"] for e in published["crm::customer"]] == ["cust-2"]
    assert sorted(e["customer_id"] for e in published["crm::customer:backfill"]) == [
        "cust-1",
        "cust-3",
    ]
    assert _row_priorities(example) == {
        "cust-1": Priority.LOW,
        "cust-2": Priority.CRITICAL,
        "cust-3": Priority.LOW,
    }


def test_the_explicit_parameter_beats_the_context_manager():
    example = load_example("guides/server/using-priority-lanes/001/domain.py")

    published = _published(
        example, lambda ex: ex.process_urgently(_update(ex, "cust-1"))
    )

    assert [e["customer_id"] for e in published["crm::customer"]] == ["cust-1"]
    assert published["crm::customer:backfill"] == []
    assert _row_priorities(example) == {"cust-1": Priority.CRITICAL}


def test_normal_priority_commands_stay_on_the_primary_stream():
    example = load_example("guides/server/using-priority-lanes/001/domain.py")

    def update_one(ex):
        ex.domain.process(_update(ex, "cust-9"))

    published = _published(example, update_one)

    assert [e["customer_id"] for e in published["crm::customer"]] == ["cust-9"]
    assert published["crm::customer:backfill"] == []


def test_with_lanes_disabled_low_priority_work_stays_on_the_primary_stream():
    example = load_example("guides/server/using-priority-lanes/001/domain.py")
    example.domain.config["server"]["priority_lanes"]["enabled"] = False
    example.domain.init()

    published = _published(example, lambda ex: ex.backfill_loyalty_tiers())

    assert len(published["crm::customer"]) == 2
    assert published["crm::customer:backfill"] == []


def test_asynchronous_commands_also_reach_the_backfill_stream():
    example = load_example("guides/server/using-priority-lanes/001/domain.py")
    example.domain.config["command_processing"] = "async"
    example.domain.init()

    published = _published(example, lambda ex: ex.backfill_loyalty_tiers())

    assert len(published["crm::customer:backfill"]) == 2


def _lose_the_outbox(domain) -> int:
    """Delete every outbox row, as an in-memory database does when a script exits."""
    repo = domain._get_outbox_repo("default")
    rows = repo.query.all().items
    for row in rows:
        repo._dao.delete(row)
    assert repo.query.all().items == []
    return len(rows)


@pytest.mark.parametrize(
    ("outbox_lost", "backfill"), [(False, ["cust-1", "cust-2"]), (True, [])]
)
def test_a_lost_outbox_leaves_state_based_events_unpublished(outbox_lost, backfill):
    example = load_example("guides/server/using-priority-lanes/001/domain.py")

    def backfill_then_exit(ex):
        ex.backfill_loyalty_tiers()
        if outbox_lost:
            assert _lose_the_outbox(ex.domain) == 2

    published = _published(example, backfill_then_exit)

    assert published["crm::customer"] == []
    assert (
        sorted(e["customer_id"] for e in published["crm::customer:backfill"])
        == backfill
    )


@pytest.mark.parametrize(
    ("outbox_lost", "backfill"), [(False, ["cust-1", "cust-2"]), (True, [])]
)
def test_a_lost_outbox_leaves_asynchronous_commands_unpublished(outbox_lost, backfill):
    example = load_example("guides/server/using-priority-lanes/001/domain.py")
    example.domain.config["command_processing"] = "async"
    example.domain.init()

    with example.domain.domain_context():
        example.backfill_loyalty_tiers()
        if outbox_lost:
            assert _lose_the_outbox(example.domain) == 2
        Engine(example.domain, test_mode=True).run()

        broker = example.domain.brokers["default"]
        assert broker.read("crm::customer:command", "t", 10) == []
        assert (
            sorted(
                payload["data"]["customer_id"]
                for _, payload in broker.read("crm::customer:command:backfill", "t", 10)
            )
            == backfill
        )


def test_the_guide_asks_for_an_outbox_database_that_outlives_the_script():
    page = (DOCS / "guides" / "server" / "using-priority-lanes.md").read_text(
        encoding="utf-8"
    )
    setup = page.split("## Enable Priority Lanes")[1].split("\n## ")[0]

    assert "The outbox needs a database that outlives the script." in " ".join(
        setup.split()
    )


def test_the_guide_states_the_limit_of_the_startup_scan():
    page = (DOCS / "guides" / "server" / "using-priority-lanes.md").read_text(
        encoding="utf-8"
    )
    [limit] = re.findall(r"startup scan reads the newest ([\d,]+) messages", page)

    default = inspect.signature(reconcile_outbox).parameters["limit"].default
    assert int(limit.replace(",", "")) == default


class AccountOpened(Event, part_of="Account"):
    account_id: Identifier(required=True)
    balance: Float(required=True)


class Account(Aggregate, event_sourced=True):
    account_id: Identifier(identifier=True)
    balance: Float(default=0.0)

    @classmethod
    def open(cls, account_id: str, balance: float) -> "Account":
        account = cls._create_new(account_id=account_id)
        account.raise_(AccountOpened(account_id=account_id, balance=balance))
        return account

    @apply
    def on_opened(self, event: AccountOpened) -> None:
        self.account_id = event.account_id
        self.balance = event.balance


class OpenAccount(Command, part_of=Account):
    account_id: Identifier(identifier=True)
    balance: Float(required=True)


class AccountCommandHandler(CommandHandler, part_of=Account):
    @handle(OpenAccount)
    def open_account(self, command: OpenAccount) -> None:
        account = Account.open(command.account_id, command.balance)
        current_domain.repository_for(Account).add(account)


@pytest.fixture
def ledger():
    """Yield an event-sourced domain with the guide's lanes configuration."""
    domain = Domain(
        name="Ledger",
        config={
            "command_processing": "sync",
            "server": {
                "default_subscription_type": "stream",
                "priority_lanes": {"enabled": True},
            },
        },
    )
    domain.register(Account)
    domain.register(AccountOpened)
    domain.register(OpenAccount)
    domain.register(AccountCommandHandler)
    domain.init(traverse=False)
    with domain.domain_context():
        yield domain
    domain.close()


@pytest.mark.parametrize(
    ("outbox_lost", "primary", "backfill"),
    [(False, [], ["acc-1"]), (True, ["acc-1"], [])],
)
def test_a_lost_outbox_sends_event_sourced_events_to_the_primary_stream(
    ledger, outbox_lost, primary, backfill
):
    with processing_priority(Priority.LOW):
        ledger.process(OpenAccount(account_id="acc-1", balance=100.0))
    if outbox_lost:
        assert _lose_the_outbox(ledger) == 1

    Engine(ledger, test_mode=True).run()

    broker = ledger.brokers["default"]
    assert [
        [payload["data"]["account_id"] for _, payload in broker.read(stream, "t", 10)]
        for stream in ("ledger::account", "ledger::account:backfill")
    ] == [primary, backfill]


def test_the_rebuild_scan_counts_stored_commands_toward_its_limit(ledger):
    for number in range(4):
        ledger.process(OpenAccount(account_id=f"acc-{number}", balance=100.0))
    assert _lose_the_outbox(ledger) == 4

    # Each command stored two messages: itself and its event.
    assert reconcile_outbox(ledger, limit=4) == 2


def test_an_event_published_before_the_outbox_was_lost_is_published_again(ledger):
    with processing_priority(Priority.LOW):
        ledger.process(OpenAccount(account_id="acc-1", balance=100.0))
    Engine(ledger, test_mode=True).run()
    assert _lose_the_outbox(ledger) == 1

    Engine(ledger, test_mode=True).run()

    broker = ledger.brokers["default"]
    assert [
        [payload["data"]["account_id"] for _, payload in broker.read(stream, "t", 10)]
        for stream in ("ledger::account", "ledger::account:backfill")
    ] == [["acc-1"], ["acc-1"]]
