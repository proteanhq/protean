"""The server delivers to a stream handler in a domain that reads the event store by default."""

import asyncio

import pytest

from protean import Aggregate, Command, CommandHandler, Domain, Event, EventHandler
from protean.fields import field
from protean.server import Engine
from protean.server.subscription.event_store_subscription import EventStoreSubscription
from protean.server.subscription.stream_subscription import StreamSubscription
from protean.utils.globals import current_domain
from protean.utils.mixins import handle
from protean.utils.outbox import OutboxStatus
from tests.shared import REDIS_URI

pytestmark = pytest.mark.no_test_domain


class Ticket(Aggregate):
    ticket_id: str = field(identifier=True, max_length=50)


class TicketOpened(Event, part_of=Ticket):
    ticket_id: str = field(identifier=True, max_length=50)


class CloseTicket(Command, part_of=Ticket):
    ticket_id: str = field(identifier=True, max_length=50)


delivered: list[tuple[str, str]] = []


class StreamMailer(EventHandler, part_of=Ticket, subscription_type="stream"):
    @handle(TicketOpened)
    def on_opened(self, event: TicketOpened) -> None:
        delivered.append(("stream event", event.ticket_id))


class StoreAuditor(EventHandler, part_of=Ticket):
    @handle(TicketOpened)
    def on_opened(self, event: TicketOpened) -> None:
        delivered.append(("store event", event.ticket_id))


class TicketCommands(CommandHandler, part_of=Ticket, subscription_type="stream"):
    @handle(CloseTicket)
    def close(self, command: CloseTicket) -> None:
        delivered.append(("stream command", command.ticket_id))


def handler_name(handler) -> str:
    """Return the handler class's name, also for a dispatcher of command handlers."""
    return (
        "TicketCommands"
        if handler.__name__.startswith("Commands:")
        else handler.__name__
    )


@pytest.fixture(autouse=True)
def forget_deliveries():
    delivered.clear()


@pytest.mark.parametrize(
    "broker",
    [
        pytest.param({"provider": "inline"}, id="inline"),
        pytest.param(
            {"provider": "redis", "URI": f"{REDIS_URI}/3"},
            id="redis",
            marks=pytest.mark.redis,
        ),
    ],
)
def test_events_and_commands_reach_stream_handlers(broker):
    domain = Domain(
        name="Desk",
        config={"brokers": {"default": broker}, "outbox": {"enabled": True}},
    )
    for element in (
        Ticket,
        TicketOpened,
        CloseTicket,
        StreamMailer,
        StoreAuditor,
        TicketCommands,
    ):
        domain.register(element)
    domain.init(traverse=False)

    try:
        with domain.domain_context():
            ticket = Ticket(ticket_id="t-1")
            ticket.raise_(TicketOpened(ticket_id="t-1"))
            current_domain.repository_for(Ticket).add(ticket)
            domain.process(CloseTicket(ticket_id="t-1"))

            engine = Engine(domain, test_mode=True)
            kinds = {
                handler_name(subscription.handler): type(subscription)
                for subscription in engine._subscriptions.values()
            }
            engine.run()

            rows = domain._get_outbox_repo("default").query.all().items
            domain.brokers["default"].clear()
    finally:
        domain.close()
        asyncio.set_event_loop(None)

    assert kinds == {
        "StreamMailer": StreamSubscription,
        "StoreAuditor": EventStoreSubscription,
        "TicketCommands": StreamSubscription,
    }
    assert sorted(delivered) == [
        ("store event", "t-1"),
        ("stream command", "t-1"),
        ("stream event", "t-1"),
    ]
    assert [row.status for row in rows] == [OutboxStatus.PUBLISHED.value] * 2
