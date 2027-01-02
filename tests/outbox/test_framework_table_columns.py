"""The outbox and the processed-message marker keep one table layout in every domain."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import inspect

from protean import Aggregate, Event, Projection, Projector, on
from protean.domain import Domain
from protean.exceptions import ValidationError
from protean.fields import field
from protean.utils.consume_idempotency import ProcessedMessage
from protean.utils.eventing import MessageHeaders, Metadata
from protean.utils.outbox import Outbox
from tests.shared import POSTGRES_URI, provider_adapter
from tests.support.migrations import fresh_database

pytestmark = pytest.mark.no_test_domain

# The identity settings whose generated ``id`` would differ in type or length.
IDENTITIES = [
    pytest.param("uuid", "string", id="uuid-string"),
    pytest.param("uuid", "integer", id="uuid-integer"),
    pytest.param("uuid", "uuid", id="uuid-uuid"),
    pytest.param("function", "string", id="function-string"),
]

# Each column as ``(name, type, nullable)``. ``{datetime}`` and ``{binary}`` are
# the names the dialect gives those types.
OUTBOX_COLUMNS = {
    ("id", "VARCHAR(36)", False),
    ("message_id", "VARCHAR(255)", False),
    ("stream_name", "VARCHAR(255)", False),
    ("type", "VARCHAR(255)", False),
    ("data", "JSON", False),
    ("metadata_", "{binary}", False),
    ("created_at", "{datetime}", True),
    ("published_at", "{datetime}", True),
    ("retry_count", "INTEGER", True),
    ("last_processed_at", "{datetime}", True),
    ("last_error", "JSON", True),
    ("status", "VARCHAR(32)", True),
    ("max_retries", "INTEGER", True),
    ("next_retry_at", "{datetime}", True),
    ("locked_until", "{datetime}", True),
    ("locked_by", "VARCHAR(128)", True),
    ("sequence_number", "INTEGER", True),
    ("correlation_id", "VARCHAR(255)", True),
    ("causation_id", "VARCHAR(255)", True),
    ("partition_key", "VARCHAR(255)", True),
    ("stream_category", "VARCHAR(255)", True),
    ("priority", "INTEGER", True),
    ("target_broker", "VARCHAR(128)", False),
    ("_version", "INTEGER", True),
}
MARKER_COLUMNS = {
    ("id", "VARCHAR(36)", False),
    ("message_id", "VARCHAR(255)", False),
    ("handler", "VARCHAR(255)", False),
    ("processed_at", "{datetime}", True),
    ("unsent_messages", "JSON", True),
    ("_version", "INTEGER", True),
}

TYPE_NAMES = {
    "sqlite": {"datetime": "DATETIME", "binary": "BLOB"},
    "postgresql": {"datetime": "TIMESTAMP", "binary": "BYTEA"},
}


@pytest.fixture(
    params=[
        pytest.param("memory", id="in-memory"),
        pytest.param("sqlite", marks=pytest.mark.sqlite),
        pytest.param("postgresql", marks=pytest.mark.postgresql),
    ]
)
def database(request, tmp_path):
    """Yield the provider name and the config of a database of the test's own."""
    provider = request.param
    if provider == "memory":
        yield provider, {"provider": "memory"}
    elif provider == "sqlite":
        yield (
            provider,
            {"provider": provider, "database_uri": f"sqlite:///{tmp_path}/shop.db"},
        )
    else:
        with fresh_database(POSTGRES_URI) as url:
            yield provider, {"provider": provider, "database_uri": url}


@pytest.fixture
def make_domain(database):
    """Return a function that builds a domain with an outbox and an idempotent projector."""
    built = []

    def make(strategy: str, identity_type: str) -> Domain:
        # Every element declares its own identifier, so the function never runs.
        identity_function = (lambda: None) if strategy == "function" else None
        domain = Domain(name="Shop", identity_function=identity_function)
        domain.config["identity_strategy"] = strategy
        domain.config["identity_type"] = identity_type
        domain.config["databases"]["default"] = database[1]
        domain.config["outbox"]["enabled"] = True
        domain.config["server"]["default_subscription_type"] = "stream"

        class Order(Aggregate):
            number: str = field(identifier=True, max_length=36)

        class OrderPlaced(Event, part_of=Order):
            number: str

        class OrderSummary(Projection):
            number: str = field(identifier=True, max_length=36)

        class OrderSummaryProjector(
            Projector,
            projector_for=OrderSummary,
            aggregates=[Order],
            idempotent=True,
        ):
            @on(OrderPlaced)
            def on_placed(self, event: OrderPlaced) -> None:
                pass

        domain.register(Order)
        domain.register(OrderPlaced)
        domain.register(OrderSummary)
        domain.register(OrderSummaryProjector)
        domain.init(traverse=False)
        built.append(domain)
        return domain

    yield make
    for domain in built:
        domain.close()


@pytest.mark.parametrize(("strategy", "identity_type"), IDENTITIES)
def test_each_row_holds_a_36_character_string_id(make_domain, strategy, identity_type):
    domain = make_domain(strategy, identity_type)

    with domain.domain_context():
        domain.setup_database()
        outbox_repo = domain._get_outbox_repo("default")
        outbox_repo.add(
            Outbox.create_message(
                message_id="m1",
                stream_name="shop::order",
                message_type="Shop.OrderPlaced.v1",
                data={"number": "1"},
                metadata=Metadata(
                    headers=MessageHeaders(id="m1", time=datetime.now(UTC))
                ),
            )
        )
        marker_repo = domain._get_processed_message_repo("default")
        marker_repo.add(ProcessedMessage(message_id="m1", handler="shop.on_placed"))

        row = outbox_repo.find_by_message_id("m1")
        marker = marker_repo.find_marker("m1", "shop.on_placed")

    assert isinstance(row.id, str)
    assert len(row.id) == 36
    assert row.metadata_.headers.id == "m1"
    assert isinstance(marker.id, str)
    assert len(marker.id) == 36


@pytest.mark.parametrize(("strategy", "identity_type"), IDENTITIES)
def test_columns_are_the_same_for_every_identity(
    make_domain, database, strategy, identity_type
):
    provider_name = database[0]
    if provider_name == "memory":
        pytest.skip("the memory provider has no columns")
    domain = make_domain(strategy, identity_type)

    with domain.domain_context():
        domain.setup_database()
        inspector = inspect(provider_adapter(domain, "default")._engine)
        columns = {
            table: {
                (column["name"], str(column["type"]), column["nullable"])
                for column in inspector.get_columns(table)
            }
            for table in ("outbox", "processed_message")
        }

    names = TYPE_NAMES[provider_name]
    assert columns == {
        "outbox": {(n, t.format(**names), null) for n, t, null in OUTBOX_COLUMNS},
        "processed_message": {
            (n, t.format(**names), null) for n, t, null in MARKER_COLUMNS
        },
    }


@pytest.mark.parametrize(
    ("record", "field_name"),
    [
        *(
            (Outbox, name)
            for name in (
                "id",
                "message_id",
                "stream_name",
                "type",
                "status",
                "target_broker",
            )
        ),
        *((ProcessedMessage, name) for name in ("id", "message_id", "handler")),
    ],
)
def test_a_text_field_that_takes_no_none_refuses_an_empty_string(record, field_name):
    values = {
        Outbox: {
            "id": "1",
            "message_id": "m1",
            "stream_name": "shop::order",
            "type": "Shop.OrderPlaced.v1",
            "data": {},
            "metadata_": Metadata(headers=MessageHeaders(id="m1")),
            "target_broker": "default",
        },
        ProcessedMessage: {"id": "1", "message_id": "m1", "handler": "shop.on_placed"},
    }[record]

    with pytest.raises(ValidationError) as error:
        record(**{**values, field_name: ""})

    assert list(error.value.messages) == [field_name]
