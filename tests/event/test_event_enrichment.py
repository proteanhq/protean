from datetime import datetime
from uuid import uuid4

import pytest

from protean import Aggregate, Event, apply
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import auto, field
from protean.utils.eventing import Message


class UserRegistered(Event, part_of="User"):
    user_id: str = field(identifier=True)
    email: str | None = None


class UserActivated(Event, part_of="User"):
    user_id: str = field(identifier=True)


class User(Aggregate, event_sourced=True):
    id: str = auto(identifier=True)
    email: str | None = None
    name: str | None = None
    tenant_id: str = "default"

    def register(self):
        self.raise_(UserRegistered(user_id=self.id, email=self.email))

    def activate(self):
        self.raise_(UserActivated(user_id=self.id))

    @apply
    def on_registered(self, event: UserRegistered) -> None:
        self.id = event.user_id

    @apply
    def on_activated(self, event: UserActivated) -> None:
        pass


class Order(Aggregate, fact_events=True):
    id: str = auto(identifier=True)
    amount: str | None = None


class OrderPlaced(Event, part_of=Order):
    order_id: str = field(identifier=True)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(UserRegistered)
    test_domain.register(UserActivated)
    test_domain.init(traverse=False)


class TestBasicEventEnrichment:
    def test_single_enricher(self, test_domain):
        def add_audit(event, aggregate):
            return {"auditor": "system"}

        test_domain.register_event_enricher(add_audit)

        user = User(id=str(uuid4()), email="a@b.com", name="A")
        user.register()

        event = user._events[0]
        assert event._metadata.extensions == {"auditor": "system"}

    def test_multiple_enrichers_merge(self, test_domain):
        def add_user(event, aggregate):
            return {"user_id": "u-123"}

        def add_tenant(event, aggregate):
            return {"tenant_id": "t-456"}

        test_domain.register_event_enricher(add_user)
        test_domain.register_event_enricher(add_tenant)

        user = User(id=str(uuid4()), email="a@b.com", name="A")
        user.register()

        event = user._events[0]
        assert event._metadata.extensions == {
            "user_id": "u-123",
            "tenant_id": "t-456",
        }

    def test_later_enricher_overrides_earlier(self, test_domain):
        def first(event, aggregate):
            return {"source": "first"}

        def second(event, aggregate):
            return {"source": "second"}

        test_domain.register_event_enricher(first)
        test_domain.register_event_enricher(second)

        user = User(id=str(uuid4()), email="a@b.com", name="A")
        user.register()

        event = user._events[0]
        assert event._metadata.extensions["source"] == "second"


class TestEnricherAccess:
    def test_enricher_can_read_aggregate_fields(self, test_domain):
        def add_tenant(event, aggregate):
            return {"tenant_id": aggregate.tenant_id}

        test_domain.register_event_enricher(add_tenant)

        user = User(id=str(uuid4()), email="a@b.com", name="A", tenant_id="acme-corp")
        user.register()

        event = user._events[0]
        assert event._metadata.extensions["tenant_id"] == "acme-corp"

    def test_enricher_can_read_event_payload(self, test_domain):
        def mirror_email(event, aggregate):
            return {"event_email": event.email}

        test_domain.register_event_enricher(mirror_email)

        user = User(id=str(uuid4()), email="test@example.com", name="A")
        user.register()

        event = user._events[0]
        assert event._metadata.extensions["event_email"] == "test@example.com"

    def test_enricher_can_read_aggregate_identity(self, test_domain):
        def add_agg_id(event, aggregate):
            return {"aggregate_id": aggregate.id}

        test_domain.register_event_enricher(add_agg_id)

        user_id = str(uuid4())
        user = User(id=user_id, email="a@b.com", name="A")
        user.register()

        event = user._events[0]
        assert event._metadata.extensions["aggregate_id"] == user_id


class TestEnricherEdgeCases:
    def test_the_event_an_enricher_receives_has_no_id_or_stream(self, test_domain):
        seen = []

        def record(event, aggregate):
            headers = event._metadata.headers
            seen.append((headers.id, headers.stream))
            return {}

        test_domain.register_event_enricher(record)

        user = User(email="a@b.com")
        user.register()

        assert seen == [(None, None)]
        assert user._events[0]._metadata.headers.id is not None
        assert user._events[0]._metadata.headers.stream is not None

    def test_no_enrichers_gives_empty_extensions(self, test_domain):
        user = User(id=str(uuid4()), email="a@b.com", name="A")
        user.register()

        event = user._events[0]
        assert event._metadata.extensions == {}

    def test_enricher_returning_none(self, test_domain):
        def noop(event, aggregate):
            return None

        test_domain.register_event_enricher(noop)

        user = User(id=str(uuid4()), email="a@b.com", name="A")
        user.register()

        event = user._events[0]
        assert event._metadata.extensions == {}

    def test_enricher_returning_empty_dict(self, test_domain):
        def noop(event, aggregate):
            return {}

        test_domain.register_event_enricher(noop)

        user = User(id=str(uuid4()), email="a@b.com", name="A")
        user.register()

        event = user._events[0]
        assert event._metadata.extensions == {}

    def test_error_in_enricher_propagates(self, test_domain):
        def bad_enricher(event, aggregate):
            raise ValueError("enricher failed")

        test_domain.register_event_enricher(bad_enricher)

        user = User(id=str(uuid4()), email="a@b.com", name="A")
        with pytest.raises(ValueError, match="enricher failed"):
            user.register()

        assert len(user._events) == 0

    def test_non_callable_raises_error(self, test_domain):
        with pytest.raises(IncorrectUsageError, match="callable"):
            test_domain.register_event_enricher("not a function")

    def test_enrichers_run_for_all_events(self, test_domain):
        call_count = 0

        def counting_enricher(event, aggregate):
            nonlocal call_count
            call_count += 1
            return {"call": call_count}

        test_domain.register_event_enricher(counting_enricher)

        user = User(id=str(uuid4()), email="a@b.com", name="A")
        user.register()
        user.activate()

        assert len(user._events) == 2
        assert user._events[0]._metadata.extensions == {"call": 1}
        assert user._events[1]._metadata.extensions == {"call": 2}


class TestDecoratorRegistration:
    def test_event_enricher_decorator(self, test_domain):
        @test_domain.event_enricher
        def add_source(event, aggregate):
            return {"source": "decorator"}

        assert callable(add_source)
        assert add_source.__name__ == "add_source"

        user = User(id=str(uuid4()), email="a@b.com", name="A")
        user.register()

        event = user._events[0]
        assert event._metadata.extensions == {"source": "decorator"}


class TestSerializationRoundTrip:
    def test_extensions_survive_message_round_trip(self, test_domain):
        def add_context(event, aggregate):
            return {"user_id": "u-1", "tenant_id": "t-2"}

        test_domain.register_event_enricher(add_context)

        user = User(id=str(uuid4()), email="a@b.com", name="A")
        user.register()

        event = user._events[0]

        message = Message.from_domain_object(event)
        msg_dict = message.to_dict()

        assert msg_dict["metadata"]["extensions"] == {
            "user_id": "u-1",
            "tenant_id": "t-2",
        }

        restored = Message.deserialize(msg_dict)
        assert restored.metadata.extensions == {"user_id": "u-1", "tenant_id": "t-2"}

    def test_empty_extensions_in_serialization(self, test_domain):
        user = User(id=str(uuid4()), email="a@b.com", name="A")
        user.register()

        event = user._events[0]
        message = Message.from_domain_object(event)
        msg_dict = message.to_dict()

        assert msg_dict["metadata"]["extensions"] == {}

        restored = Message.deserialize(msg_dict)
        assert restored.metadata.extensions == {}

    def test_extensions_absent_in_legacy_messages(self, test_domain):
        user = User(id=str(uuid4()), email="a@b.com", name="A")
        user.register()

        event = user._events[0]
        message = Message.from_domain_object(event)
        msg_dict = message.to_dict()

        # A message stored before enrichers existed has no extensions key.
        del msg_dict["metadata"]["extensions"]

        restored = Message.deserialize(msg_dict)
        assert restored.metadata.extensions == {}


class TestFactEventEnrichment:
    """Enrichers also run for auto-generated fact events."""

    def test_enrichers_run_on_fact_events(self, test_domain):
        """Fact events raised during repository.add() also get enriched."""
        test_domain.register(Order)
        test_domain.init(traverse=False)

        def add_tag(event, aggregate):
            return {"enriched": True}

        test_domain.register_event_enricher(add_tag)

        order = Order(id=str(uuid4()), amount="100")
        test_domain.repository_for(Order).add(order)

        category = Order.meta_.stream_category
        messages = test_domain.event_store.read(f"{category}-fact-{order.id}")
        assert len(messages) == 1
        assert messages[0].metadata.headers.type.endswith("OrderFactEvent.v1")
        assert messages[0].metadata.extensions == {"enriched": True}


class TestEventSourcedAggregateEnrichment:
    def test_enrichers_work_with_es_aggregates(self, test_domain):
        def add_version_tag(event, aggregate):
            return {"agg_version": aggregate._version}

        test_domain.register_event_enricher(add_version_tag)

        user = User(id=str(uuid4()), email="a@b.com", name="A")
        user.register()

        # `raise_` moves `_version` from -1 to 0 before the enricher runs.
        event = user._events[0]
        assert "agg_version" in event._metadata.extensions

    def test_multiple_events_on_es_aggregate(self, test_domain):
        call_count = 0

        def add_seq(event, aggregate):
            nonlocal call_count
            call_count += 1
            return {"seq": call_count}

        test_domain.register_event_enricher(add_seq)

        user = User(id=str(uuid4()), email="a@b.com", name="A")
        user.register()
        user.activate()

        assert user._events[0]._metadata.extensions["seq"] == 1
        assert user._events[1]._metadata.extensions["seq"] == 2


class TestComplexExtensionValues:
    def test_nested_dict_in_extensions(self, test_domain):
        def add_nested(event, aggregate):
            return {"context": {"user": "admin", "roles": ["read", "write"]}}

        test_domain.register_event_enricher(add_nested)

        user = User(id=str(uuid4()), email="a@b.com", name="A")
        user.register()

        event = user._events[0]
        assert event._metadata.extensions["context"] == {
            "user": "admin",
            "roles": ["read", "write"],
        }

    def test_nested_dict_survives_round_trip(self, test_domain):
        def add_nested(event, aggregate):
            return {"context": {"user": "admin", "roles": ["read", "write"]}}

        test_domain.register_event_enricher(add_nested)

        user = User(id=str(uuid4()), email="a@b.com", name="A")
        user.register()

        event = user._events[0]
        message = Message.from_domain_object(event)
        msg_dict = message.to_dict()

        restored = Message.deserialize(msg_dict)
        assert restored.metadata.extensions["context"] == {
            "user": "admin",
            "roles": ["read", "write"],
        }


class TestNonJsonExtensions:
    def test_enricher_returning_a_datetime_raises(self, test_domain):
        def add_time(event, aggregate):
            return {"at": datetime.now()}

        test_domain.register_event_enricher(add_time)
        user = User(id=str(uuid4()), email="a@b.com", name="A")

        with pytest.raises(ValidationError) as exc_info:
            user.register()

        assert exc_info.value.messages == {
            "extensions": [
                "Value at 'at' is of type datetime, which is not a JSON type"
            ]
        }

    def test_enricher_returning_a_string_succeeds(self, test_domain):
        def add_time(event, aggregate):
            return {"at": "noon"}

        test_domain.register_event_enricher(add_time)
        user = User(id=str(uuid4()), email="a@b.com", name="A")

        user.register()

        assert user._events[0]._metadata.extensions == {"at": "noon"}
