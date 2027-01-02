"""``planned_subscriptions`` lists what an ``Engine`` builds, with the setting that chose it."""

from collections import Counter

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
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
from protean.utils.mixins import handle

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
    )
    domain.init(traverse=False)

    with domain.domain_context():
        built = Counter(
            SubscriptionType.STREAM
            if isinstance(subscription, StreamSubscription)
            else SubscriptionType.EVENT_STORE
            for subscription in Engine(domain, test_mode=True)._subscriptions.values()
        )
    planned = Counter(
        subscription.subscription_type for subscription in planned_subscriptions(domain)
    )

    assert sum(built.values()) == 3
    assert planned == built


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
