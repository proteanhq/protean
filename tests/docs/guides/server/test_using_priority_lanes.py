import inspect
import os
import re
import shlex
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
import redis

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    apply,
    current_domain,
    handle,
)
from protean.fields import auto, field
from protean.port.broker import DLQ_SUFFIX
from protean.server import Engine
from protean.utils.outbox import reconcile_outbox
from protean.utils.processing import Priority, current_priority, processing_priority
from tests.docs.support import (
    DOCS,
    DOCS_SRC,
    domain_from_config,
    load_example,
    set_protean_env,
)
from tests.shared import REDIS_URI

pytestmark = pytest.mark.no_test_domain

FOLDER = "guides/server/using-priority-lanes"
PROJECT_CHECKS = Path(__file__).parent / "project_checks"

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
    account_id: str
    balance: float


class Account(Aggregate, event_sourced=True):
    account_id: str = auto(identifier=True)
    balance: float = 0.0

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
    account_id: str = field(identifier=True)
    balance: float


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
            "outbox": {"enabled": True},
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


@pytest.fixture
def migration():
    module = load_example("guides/server/using-priority-lanes/002/domain.py")
    with module.domain.domain_context():
        yield module


def _add_customers(migration, spends):
    repo = migration.domain.repository_for(migration.Customer)
    for index, spend in enumerate(spends):
        repo.add(migration.Customer(name=f"c{index}", lifetime_spend=spend))


def _published_by_migration(migration):
    published = _published(migration, lambda _: None)
    return {
        stream: published[stream]
        for stream in ("crm::customer", "crm::customer:backfill")
    }


@pytest.mark.parametrize(
    ("spend", "tier"),
    [(12000, "platinum"), (5000, "gold"), (4999.99, "silver"), (0, "bronze")],
)
def test_determine_tier_uses_the_highest_threshold_reached(migration, spend, tier):
    assert migration.determine_tier(spend) == tier


def test_migration_events_go_to_the_backfill_stream(migration):
    _add_customers(migration, [12000, 300])

    migration.run_migration()

    published = _published_by_migration(migration)
    assert sorted(e["loyalty_tier"] for e in published["crm::customer:backfill"]) == [
        "bronze",
        "platinum",
    ]
    assert published["crm::customer"] == []
    assert current_priority() == Priority.NORMAL


def test_a_second_run_publishes_every_event_again(migration):
    _add_customers(migration, [12000, 300])

    migration.run_migration()
    migration.run_migration()

    published = _published_by_migration(migration)
    assert sorted(e["loyalty_tier"] for e in published["crm::customer:backfill"]) == [
        "bronze",
        "bronze",
        "platinum",
        "platinum",
    ]


def test_a_production_command_stays_on_the_primary_stream(migration):
    _add_customers(migration, [1500])
    (customer,) = migration.domain.repository_for(migration.Customer).query.all().items

    migration.domain.process(
        migration.UpdateCustomerTier(
            customer_id=customer.customer_id, loyalty_tier="silver"
        )
    )

    published = _published_by_migration(migration)
    assert [e["customer_id"] for e in published["crm::customer"]] == [
        customer.customer_id
    ]
    assert published["crm::customer:backfill"] == []


def test_migration_reaches_every_customer_past_the_default_query_limit(migration):
    _add_customers(migration, [1000] * 120)

    migration.run_migration(batch_size=50)

    tiers = [
        c.loyalty_tier
        for c in migration.domain.repository_for(migration.Customer)
        .query.limit(None)
        .all()
        .items
    ]
    assert len(tiers) == 120
    assert set(tiers) == {"silver"}


def test_dry_run_changes_nothing(migration):
    _add_customers(migration, [12000])

    migration.run_migration(dry_run=True)

    (customer,) = migration.domain.repository_for(migration.Customer).query.all().items
    assert customer.loyalty_tier is None
    assert _published_by_migration(migration) == {
        "crm::customer": [],
        "crm::customer:backfill": [],
    }


def test_paging_reaches_every_customer_when_an_earlier_one_is_deleted(migration):
    _add_customers(migration, [100] * 4)
    repo = migration.domain.repository_for(migration.Customer)

    seen = []
    for page in migration.customers_in_batches(batch_size=2):
        if not seen:
            repo._dao.delete(page.items[0])
        seen.extend(c.customer_id for c in page.items)

    expected = sorted(c.customer_id for c in repo.query.limit(None).all().items)
    assert len(expected) == 3
    assert set(expected) <= set(seen)


@pytest.fixture
def crm(tmp_path):
    """Write the page's two blocks as it says, and yield the domain's module.

    ``crm.py`` holds the model on a SQLite database. The script imports it.
    """
    source = (DOCS_SRC / FOLDER / "002" / "domain.py").read_text(encoding="utf-8")
    model, script = source.split("# --8<-- [end:model]\n")
    database = {"provider": "sqlite", "database_uri": f"sqlite:///{tmp_path}/crm.db"}
    assert model.count("    config={\n") == 1
    (tmp_path / "crm.py").write_text(
        model.replace(
            "    config={\n",
            f'    config={{\n        "databases": {{"default": {database!r}}},\n',
        ),
        encoding="utf-8",
    )
    module = load_example("crm.py", root=tmp_path)
    # Loading the domain imports every file in its folder, so add the script after.
    imports = (PROJECT_CHECKS / "migration_script_imports.py").read_text(
        encoding="utf-8"
    )
    (tmp_path / "migrate_loyalty_tiers.py").write_text(
        imports + script, encoding="utf-8"
    )
    with module.domain.domain_context():
        module.domain.setup_database()
        yield module


def _shell_lines(section: str) -> list[str]:
    """Return the commands in one section of the page's shell file."""
    text = (DOCS_SRC / FOLDER / "commands.sh").read_text(encoding="utf-8")
    body = text.split(f"[start:{section}]\n")[1].split(f"# --8<-- [end:{section}]")[0]
    return [line for line in body.splitlines() if line and not line.startswith("#")]


def _run_script(section: str, folder: Path) -> str:
    """Run the script command in ``section`` and return what it logs."""
    [line] = _shell_lines(section)
    program, *args = shlex.split(line)
    assert program == "python"
    result = subprocess.run(
        [sys.executable, *args],
        cwd=folder,
        env={**os.environ, "PROTEAN_LOG_LEVEL": "INFO", "NO_COLOR": "1"},
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return result.stderr


def test_the_displayed_commands_run_the_migration_script(crm, tmp_path):
    domain = crm.domain
    customers = domain.repository_for(crm.Customer)
    for spend in (12000, 300):
        customers.add(crm.Customer(name="c", lifetime_spend=spend))

    def tiers() -> list[str | None]:
        items = customers.query.order_by("-lifetime_spend").all().items
        return [customer.loyalty_tier for customer in items]

    log = _run_script("dry_run", tmp_path)
    assert "Found 2 customers to migrate" in log
    assert tiers() == [None, None]

    log = _run_script("migrate", tmp_path)
    assert "Migration complete: 2/2 migrated, 0 errors" in log
    assert tiers() == ["platinum", "bronze"]

    with sqlite3.connect(tmp_path / "crm.db") as connection:
        query = (DOCS_SRC / FOLDER / "outbox.sql").read_text(encoding="utf-8")
        rows = connection.execute(query).fetchall()
    assert [priority for _, priority, _ in rows] == [Priority.LOW] * 2
    assert all(stream.startswith("crm::customer-") for _, _, stream in rows)


def test_the_script_exits_with_status_0_when_a_customer_fails(crm, tmp_path):
    customers = crm.domain.repository_for(crm.Customer)
    customers.add(crm.Customer(name="c", lifetime_spend=300))
    with sqlite3.connect(tmp_path / "crm.db") as connection:
        connection.execute(
            "CREATE TRIGGER refuse BEFORE UPDATE ON customer "
            "BEGIN SELECT RAISE(ABORT, 'refused'); END"
        )

    # ``_run_script`` asserts the exit status.
    log = _run_script("migrate", tmp_path)

    assert "Migration complete: 0/1 migrated, 1 errors" in log


def test_the_example_domain_finds_no_customers(migration, caplog):
    with caplog.at_level("INFO"):
        migration.run_migration(dry_run=True)

    assert "Found 0 customers to migrate" in caplog.text
    assert migration.domain.config["databases"]["default"]["provider"] == "memory"


def test_the_outbox_query_returns_the_ten_newest_rows(crm, tmp_path):
    _add_customers(crm, [100] * 12)
    _run_script("migrate", tmp_path)

    query = (DOCS_SRC / FOLDER / "outbox.sql").read_text(encoding="utf-8")
    with sqlite3.connect(tmp_path / "crm.db") as connection:
        shown = [row[0] for row in connection.execute(query)]
        stored = connection.execute("SELECT created_at, message_id FROM outbox")
        newest_first = [message_id for _, message_id in sorted(stored, reverse=True)]

    assert len(newest_first) == 12
    assert shown == newest_first[:10]


@pytest.mark.parametrize("section", ["lag", "groups", "dead_letters"])
def test_the_redis_commands_name_the_streams_of_the_example(migration, section):
    primary = migration.Customer.meta_.stream_category
    lanes = migration.domain.config["server"]["priority_lanes"]
    backfill = f"{primary}:{lanes['backfill_suffix']}"
    expected = {
        "lag": [primary, backfill],
        "groups": [backfill],
        "dead_letters": [f"{backfill}{DLQ_SUFFIX}"],
    }

    lines = _shell_lines(section)

    assert [shlex.split(line)[0] for line in lines] == ["redis-cli"] * len(lines)
    streams = [
        next(word for word in shlex.split(line) if "::" in word) for line in lines
    ]
    assert streams == expected[section]


@pytest.fixture
def redis_migration():
    """Yield the migration example on a Redis broker, with a handler that fails."""
    module = load_example("guides/server/using-priority-lanes/002/domain.py")
    domain = module.domain

    class WelcomeGift(EventHandler, part_of=module.Customer):
        @handle(module.LoyaltyTierAssigned)
        def send(self, event) -> None:
            raise RuntimeError("the gift service is down")

    domain.register(WelcomeGift)
    uri = f"{REDIS_URI}/13"
    domain.config["brokers"]["default"] = {"provider": "redis", "URI": uri}
    domain.config["server"]["stream_subscription"].update(
        max_retries=1, retry_delay_seconds=0, blocking_timeout_ms=100
    )
    with redis.Redis.from_url(uri, decode_responses=True) as client:
        client.flushdb()
        domain.init(traverse=False)
        with domain.domain_context():
            yield module, client
        client.flushdb()


@pytest.mark.redis
def test_the_redis_commands_show_the_groups_and_the_dead_letters(redis_migration):
    migration, client = redis_migration

    def run(section):
        return [
            client.execute_command(*shlex.split(line)[1:])
            for line in _shell_lines(section)
        ]

    _add_customers(migration, [12000, 300])
    migration.run_migration()
    Engine(migration.domain, test_mode=True).run()

    [primary], [backfill] = run("lag")
    assert run("groups") == [[backfill]]
    assert "WelcomeGift" in backfill["name"]
    assert primary["name"] == backfill["name"]
    assert (primary["entries-read"] or 0, backfill["entries-read"]) == (0, 2)
    assert (backfill["lag"], backfill["pending"]) == (0, 0)
    [dead_letters] = run("dead_letters")
    assert len(dead_letters) == 2


def test_the_configuration_turns_the_lanes_on(tmp_path):
    domain = domain_from_config(f"{FOLDER}/domain.toml", tmp_path)

    assert domain.config["command_processing"] == "sync"
    assert domain.config["outbox"]["enabled"] is True
    assert domain.config["server"]["default_subscription_type"] == "stream"
    assert domain.config["server"]["priority_lanes"] == {
        "enabled": True,
        "threshold": 0,
        "backfill_suffix": "backfill",
    }


@pytest.mark.parametrize(("env", "enabled"), [(None, False), ("production", True)])
def test_the_overlay_turns_the_lanes_on_in_production_only(
    tmp_path, monkeypatch, env, enabled
):
    set_protean_env(monkeypatch, env)

    domain = domain_from_config(f"{FOLDER}/production_only.toml", tmp_path)

    lanes = domain.config["server"]["priority_lanes"]
    assert (lanes["enabled"], lanes["threshold"]) == (enabled, 0)
