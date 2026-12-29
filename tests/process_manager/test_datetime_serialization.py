"""A process manager stores its datetime and date fields as ISO strings in the transition state.

The event store writes the transition state as JSON. A raw datetime or date
object is not JSON-serializable, and the unit of work failed at commit.
"""

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from protean import Aggregate, Event, ProcessManager
from protean.utils.mixins import handle


class Subscription(Aggregate):
    user_id: str | None = None
    plan: str | None = None


class SubscriptionCreated(Event, part_of=Subscription):
    subscription_id: str | None = None
    user_id: str | None = None
    plan: str | None = None


class SubscriptionActivated(Event, part_of=Subscription):
    subscription_id: str | None = None


class SubscriptionPM(ProcessManager, stream_categories=["test::subscription"]):
    subscription_id: str | None = None
    user_id: str | None = None
    plan: str = "free"
    started_at: datetime | None = None
    trial_end_date: date | None = None
    cancelled_at: datetime | None = None

    @handle(SubscriptionCreated, start=True, correlate="subscription_id")
    def on_created(self, event: SubscriptionCreated) -> None:
        self.subscription_id = event.subscription_id
        self.user_id = event.user_id
        self.plan = event.plan
        self.started_at = datetime(2025, 6, 15, 10, 30, 0)
        self.trial_end_date = date(2025, 7, 15)

    @handle(SubscriptionActivated, correlate="subscription_id", end=True)
    def on_activated(self, event: SubscriptionActivated) -> None:
        self.plan = "pro"


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Subscription)
    test_domain.register(SubscriptionCreated)
    test_domain.register(SubscriptionActivated)
    test_domain.register(SubscriptionPM)
    test_domain.init(traverse=False)


class TestDateTimeSerialization:
    def test_datetime_field_persists_without_error(self, test_domain):
        sub_id = str(uuid4())

        SubscriptionPM._handle(
            SubscriptionCreated(subscription_id=sub_id, user_id="USER-1", plan="trial")
        )

        stream_name = f"{SubscriptionPM.meta_.stream_category}-{sub_id}"
        messages = test_domain.event_store.read(stream_name)
        assert len(messages) == 1

    def test_datetime_field_serialized_as_iso_string(self, test_domain):
        sub_id = str(uuid4())

        SubscriptionPM._handle(
            SubscriptionCreated(subscription_id=sub_id, user_id="USER-1", plan="trial")
        )

        stream_name = f"{SubscriptionPM.meta_.stream_category}-{sub_id}"
        messages = test_domain.event_store.read(stream_name)
        transition = messages[0].to_domain_object()

        assert transition.state["started_at"] == "2025-06-15T10:30:00Z"
        assert isinstance(transition.state["started_at"], str)

    def test_date_field_serialized_as_iso_string(self, test_domain):
        sub_id = str(uuid4())

        SubscriptionPM._handle(
            SubscriptionCreated(subscription_id=sub_id, user_id="USER-1", plan="trial")
        )

        stream_name = f"{SubscriptionPM.meta_.stream_category}-{sub_id}"
        messages = test_domain.event_store.read(stream_name)
        transition = messages[0].to_domain_object()

        assert transition.state["trial_end_date"] == "2025-07-15"
        assert isinstance(transition.state["trial_end_date"], str)

    def test_none_datetime_field_stays_none(self, test_domain):
        sub_id = str(uuid4())

        SubscriptionPM._handle(
            SubscriptionCreated(subscription_id=sub_id, user_id="USER-1", plan="trial")
        )

        SubscriptionPM._handle(SubscriptionActivated(subscription_id=sub_id))

        stream_name = f"{SubscriptionPM.meta_.stream_category}-{sub_id}"
        messages = test_domain.event_store.read(stream_name)

        transition = messages[-1].to_domain_object()
        assert transition.state["cancelled_at"] is None
        assert transition.state["plan"] == "pro"
        assert transition.is_complete is True


class TestDateTimeReconstitution:
    def test_reconstitution_restores_datetime_and_date_values(self, test_domain):
        sub_id = str(uuid4())

        SubscriptionPM._handle(
            SubscriptionCreated(subscription_id=sub_id, user_id="USER-1", plan="trial")
        )

        pm = SubscriptionPM._load_or_create(sub_id, is_start=False)

        assert pm is not None
        assert pm.subscription_id == sub_id
        assert pm.user_id == "USER-1"
        assert pm.started_at == datetime(2025, 6, 15, 10, 30, 0, tzinfo=UTC)
        assert pm.trial_end_date == date(2025, 7, 15)

    def test_full_lifecycle_with_datetime_fields(self, test_domain):
        sub_id = str(uuid4())

        SubscriptionPM._handle(
            SubscriptionCreated(subscription_id=sub_id, user_id="USER-1", plan="trial")
        )
        SubscriptionPM._handle(SubscriptionActivated(subscription_id=sub_id))

        stream_name = f"{SubscriptionPM.meta_.stream_category}-{sub_id}"
        messages = test_domain.event_store.read(stream_name)
        assert len(messages) == 2

        final = messages[-1].to_domain_object()
        assert final.state["plan"] == "pro"
        assert final.is_complete is True

        # The process manager is complete, so it skips this event.
        SubscriptionPM._handle(SubscriptionActivated(subscription_id=sub_id))
        messages = test_domain.event_store.read(stream_name)
        assert len(messages) == 2
