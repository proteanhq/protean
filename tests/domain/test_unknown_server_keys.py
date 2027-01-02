"""``Domain.init()`` warns about a server or subscription key that nothing reads."""

import logging

import pytest

from protean import (
    Aggregate,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    ProcessManager,
    Projection,
    Projector,
    handle,
)
from protean.fields import auto

pytestmark = pytest.mark.no_test_domain

_LOGGER = "protean.domain.validation"


class Order(Aggregate):
    status: str = "PLACED"


class OrderPlaced(Event, part_of=Order):
    order_id: str | None = None


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)


class MistypedEventHandler(
    EventHandler, part_of=Order, subscription_config={"dlq_retention": 24}
):
    pass


class MistypedCommandHandler(
    CommandHandler, part_of=Order, subscription_config={"dlq_retention": 24}
):
    pass


class MistypedProjector(
    Projector,
    projector_for=OrderSummary,
    aggregates=[Order],
    subscription_config={"dlq_retention": 24},
):
    pass


class MistypedProcessManager(
    ProcessManager,
    stream_categories=["order"],
    subscription_config={"dlq_retention": 24},
):
    order_id: str | None = None

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_order_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id


class ConfiguredHandler(
    EventHandler,
    part_of=Order,
    subscription_config={"profile": "batch", "dlq_retention_hours": 24},
):
    pass


def _warnings_on_init(caplog, server: object = None, *elements: type) -> list[str]:
    domain = Domain(name="UnknownKeys")
    if isinstance(server, dict):
        domain.config["server"].update(server)
    domain.config["outbox"]["enabled"] = False
    domain.config["event_processing"] = "sync"
    for element in elements:
        domain.register(element)
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        domain.init(traverse=False)
    domain.close()
    return [m for m in caplog.messages if m.startswith("Unknown key")]


def test_an_unknown_server_key_is_named(caplog):
    [warning] = _warnings_on_init(caplog, {"subscription_profile": "batch"})

    assert "`subscription_profile` in `[server]` is ignored" in warning
    assert "default_subscription_profile" in warning


def test_an_unknown_key_in_a_handler_section_is_named_with_its_handler(caplog):
    [warning] = _warnings_on_init(
        caplog,
        {"subscriptions": {"PaymentsProjector": {"subscription_profile": "batch"}}},
    )

    assert (
        "`subscription_profile` in `[server.subscriptions.PaymentsProjector]` "
        "is ignored"
    ) in warning
    assert "profile" in warning.partition("Known keys: ")[2].split(", ")


@pytest.mark.parametrize(
    "elements",
    [
        (Order, MistypedEventHandler),
        (Order, MistypedCommandHandler),
        (Order, OrderSummary, MistypedProjector),
        (Order, OrderPlaced, MistypedProcessManager),
    ],
    ids=["event_handler", "command_handler", "projector", "process_manager"],
)
def test_an_unknown_key_in_subscription_config_is_named_with_its_handler(
    caplog, elements
):
    [warning] = _warnings_on_init(caplog, None, *elements)

    assert (
        f"`dlq_retention` in the `subscription_config` of "
        f"`{elements[-1].__name__}` is ignored"
    ) in warning


def test_each_unknown_key_gets_its_own_warning(caplog):
    warnings = _warnings_on_init(caplog, {"workers": 2, 5: "five"})

    assert len(warnings) == 2
    assert "`5`" in warnings[0]
    assert "`workers`" in warnings[1]


def test_known_keys_log_nothing(caplog):
    warnings = _warnings_on_init(
        caplog,
        {
            "partitioning": {"lease_ttl_ms": 1000},
            "subscriptions": {
                "ConfiguredHandler": {"profile": "fast", "max_retries": 5}
            },
        },
        Order,
        ConfiguredHandler,
    )

    assert warnings == []


@pytest.mark.parametrize("subscriptions", [None, False, "text", {"Handler": None}])
def test_a_section_that_is_not_a_table_logs_nothing(caplog, subscriptions):
    assert _warnings_on_init(caplog, {"subscriptions": subscriptions}) == []
