"""``planned_subscriptions`` lists what an ``Engine`` builds, with the setting that chose it."""

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    ProcessManager,
    Projection,
    Projector,
)
from protean.core.projector import on
from protean.exceptions import ConfigurationError
from protean.fields import auto, field
from protean.server import Engine
from protean.server.subscription.planned import planned_subscriptions
from protean.server.subscription.profiles import SubscriptionType
from protean.server.subscription.stream_subscription import StreamSubscription
from protean.utils import DomainObjects
from protean.utils.mixins import handle
from tests.shared import REDIS_URI

pytestmark = pytest.mark.no_test_domain


class Parcel(Aggregate):
    parcel_id: str = field(identifier=True, max_length=50)


class ParcelSent(Event, part_of=Parcel):
    parcel_id: str = field(identifier=True, max_length=50)


class SendParcel(Command, part_of=Parcel):
    parcel_id: str = field(identifier=True, max_length=50)


class LoseParcel(Command, part_of=Parcel):
    parcel_id: str = field(identifier=True, max_length=50)


class ParcelView(Projection):
    parcel_id: str = auto(identifier=True)


class Sender(CommandHandler, part_of=Parcel):
    @handle(SendParcel)
    def send(self, command: SendParcel) -> None: ...


class Loser(CommandHandler, part_of=Parcel, subscription_type="stream"):
    @handle(LoseParcel)
    def lose(self, command: LoseParcel) -> None: ...


class ParcelViewProjector(Projector, projector_for=ParcelView, aggregates=[Parcel]):
    @on(ParcelSent)
    def on_sent(self, event: ParcelSent) -> None: ...


class Claims(ProcessManager, stream_categories=["post::parcel"], sequential_by=True):
    parcel_id: str | None = None

    @handle(ParcelSent, start=True, correlate="parcel_id")
    def on_sent(self, event: ParcelSent) -> None: ...


def tracker(**options) -> type:
    class Tracker(EventHandler, part_of=Parcel, **options):
        @handle(ParcelSent)
        def on_sent(self, event: ParcelSent) -> None: ...

    return Tracker


_open: list[Domain] = []


def close_open_domain() -> None:
    while _open:
        _open.pop().close()


@pytest.fixture(autouse=True)
def close_domains():
    yield
    close_open_domain()


def build(config: dict, *elements: type) -> Domain:
    domain = Domain(name="Post", config=config)
    _open.append(domain)
    for element in (
        Parcel,
        ParcelSent,
        SendParcel,
        LoseParcel,
        ParcelView,
        *elements,
    ):
        domain.register(element)
    return domain


def built_types(domain: Domain) -> dict[str, SubscriptionType]:
    """Return the type of each subscription an engine holds, by subscriber name."""
    with domain.domain_context():
        engine = Engine(domain, test_mode=True)
    assert engine._subscriptions
    return {
        subscription.handler.__name__: SubscriptionType.STREAM
        if isinstance(subscription, StreamSubscription)
        else SubscriptionType.EVENT_STORE
        for subscription in engine._subscriptions.values()
    }


def planned_types(domain: Domain) -> dict[str, SubscriptionType | None]:
    return {
        "Commands:post::parcel:command"
        if item.element_type == DomainObjects.COMMAND_HANDLER
        else item.handler_name: item.subscription_type
        for item in planned_subscriptions(domain)
    }


@pytest.mark.parametrize(
    "server",
    [
        {},
        {"default_subscription_type": "stream"},
        {"subscriptions": {"Commands:post::parcel:command": {"profile": "fast"}}},
        {
            "subscriptions": {
                "Sender": {"subscription_type": "stream"},
                "ParcelViewProjector": {"profile": "production"},
            }
        },
    ],
    ids=["defaults", "stream-default", "category-section", "handler-sections"],
)
def test_the_plan_matches_the_engine(server):
    domain = build(
        {"server": server, "outbox": {"enabled": True}},
        Sender,
        Loser,
        ParcelViewProjector,
        tracker(subscription_type="stream"),
        Claims,
    )
    domain.init(traverse=False)

    built = built_types(domain)

    assert set(built) == {
        "Commands:post::parcel:command",
        "ParcelViewProjector",
        "Tracker",
        "Claims",
    }
    assert planned_types(domain) == built


@pytest.mark.parametrize(
    ("provider", "expected"),
    [
        ("redis", SubscriptionType.STREAM),
        ("redis_pubsub", SubscriptionType.EVENT_STORE),
    ],
)
@pytest.mark.redis
def test_sequential_by_follows_the_default_broker(provider, expected):
    domain = build(
        {
            "brokers": {
                "default": {"provider": provider, "URI": f"{REDIS_URI}/3"},
                "streams": {"provider": "redis", "URI": f"{REDIS_URI}/4"},
            },
            "outbox": {"enabled": True, "broker": "streams"},
        },
        tracker(subscription_type="stream"),
        Claims,
    )
    domain.init(traverse=False)

    assert built_types(domain)["Claims"] == expected
    assert planned_types(domain) == built_types(domain)


@pytest.mark.parametrize(
    ("options", "server", "source"),
    [
        (
            {},
            {"default_subscription_type": "stream"},
            "`server.default_subscription_type`",
        ),
        (
            {},
            {"subscriptions": {"Tracker": {"subscription_type": "stream"}}},
            "`subscription_type` in `[server.subscriptions.Tracker]`",
        ),
        ({"subscription_type": "stream"}, {}, "the handler's `subscription_type`"),
        (
            {"subscription_config": {"subscription_type": "stream"}},
            {},
            "`subscription_type` in the handler's `subscription_config`",
        ),
        (
            {"subscription_profile": "fast"},
            {},
            "the `fast` profile, set by the handler's `subscription_profile`",
        ),
    ],
)
def test_the_plan_names_the_setting_that_chose_stream(options, server, source):
    domain = build({"server": server, "outbox": {"enabled": True}}, tracker(**options))
    domain.init(traverse=False)

    [subscription] = planned_subscriptions(domain)

    assert subscription.handler_name == "Tracker"
    assert subscription.subscription_type == SubscriptionType.STREAM
    assert subscription.source == source


@pytest.mark.parametrize(
    "subscriptions", ["stream", {"Tracker": "stream"}], ids=["section", "handler"]
)
def test_a_subscriptions_section_that_is_not_a_table_is_refused(subscriptions):
    domain = build({"server": {"subscriptions": subscriptions}}, tracker())

    with pytest.raises(ConfigurationError, match=r"server\.subscriptions"):
        domain.init(traverse=False)
