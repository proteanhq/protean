from typing import Any

import pytest

from protean import Domain
from protean.adapters.event_store.memory import MemoryEventStore
from protean.adapters.event_store.message_db import MessageDBStore
from protean.port.event_store import EventStoreCapabilities, EventStorePort
from tests.shared import MESSAGE_DB_URI


class TestEventStoreCapabilityFlags:
    def test_flag_defines_exactly_the_nine_single_guarantees(self):
        assert {member.name for member in EventStoreCapabilities} == {
            "WRITE",
            "READ_STREAM",
            "READ_CATEGORY",
            "READ_ALL",
            "EXPECTED_VERSION",
            "CATEGORY_COMMIT_ORDER",
            "CONSUMER_GROUPS",
            "DURABLE",
            "SCHEMA_MANAGEMENT",
        }

    def test_basic_holds_the_read_and_write_flags(self):
        basic = EventStoreCapabilities.BASIC

        assert basic == (
            EventStoreCapabilities.WRITE
            | EventStoreCapabilities.READ_STREAM
            | EventStoreCapabilities.READ_CATEGORY
            | EventStoreCapabilities.READ_ALL
        )
        assert EventStoreCapabilities.EXPECTED_VERSION not in basic
        assert EventStoreCapabilities.CATEGORY_COMMIT_ORDER not in basic

    def test_consistent_adds_version_checks_and_commit_order(self):
        consistent = EventStoreCapabilities.CONSISTENT

        assert EventStoreCapabilities.BASIC in consistent
        assert EventStoreCapabilities.EXPECTED_VERSION in consistent
        assert EventStoreCapabilities.CATEGORY_COMMIT_ORDER in consistent
        assert EventStoreCapabilities.DURABLE not in consistent

    def test_production_adds_durability_only(self):
        production = EventStoreCapabilities.PRODUCTION

        assert production == (
            EventStoreCapabilities.CONSISTENT | EventStoreCapabilities.DURABLE
        )
        assert EventStoreCapabilities.CONSUMER_GROUPS not in production
        assert EventStoreCapabilities.SCHEMA_MANAGEMENT not in production


class TestMemoryEventStoreCapabilities:
    def test_memory_store_declares_consistent(self, test_domain):
        store = test_domain.event_store._adapter
        assert isinstance(store, MemoryEventStore)
        capabilities = store.capabilities

        assert capabilities == EventStoreCapabilities.CONSISTENT
        assert EventStoreCapabilities.DURABLE not in capabilities
        assert EventStoreCapabilities.CONSUMER_GROUPS not in capabilities
        assert EventStoreCapabilities.SCHEMA_MANAGEMENT not in capabilities


@pytest.mark.message_db
@pytest.mark.no_test_domain
class TestMessageDBStoreCapabilities:
    def test_message_db_store_declares_production_and_consumer_groups(self):
        domain = Domain(name="Message DB Capabilities")
        domain.config["event_store"] = {
            "provider": "message_db",
            "database_uri": MESSAGE_DB_URI,
        }
        domain.init(traverse=False)

        store = domain.event_store._adapter
        assert isinstance(store, MessageDBStore)
        assert store.capabilities == (
            EventStoreCapabilities.PRODUCTION | EventStoreCapabilities.CONSUMER_GROUPS
        )
        assert EventStoreCapabilities.SCHEMA_MANAGEMENT not in store.capabilities


class _StoreWithoutCapabilities(EventStorePort):
    """Implements every abstract member of ``EventStorePort`` but ``capabilities``."""

    def write_message(self, *args: Any, **kwargs: Any) -> int:  # pragma: no cover
        raise NotImplementedError

    def get_stream_messages(self, *args: Any, **kwargs: Any) -> Any:  # pragma: no cover
        raise NotImplementedError

    def get_category_messages(
        self, *args: Any, **kwargs: Any
    ) -> Any:  # pragma: no cover
        raise NotImplementedError

    def get_all_messages(self, *args: Any, **kwargs: Any) -> Any:  # pragma: no cover
        raise NotImplementedError

    def get_last_stream_message(
        self, *args: Any, **kwargs: Any
    ) -> Any:  # pragma: no cover
        raise NotImplementedError

    def get_last_category_message(
        self, *args: Any, **kwargs: Any
    ) -> Any:  # pragma: no cover
        raise NotImplementedError

    def get_last_message(self) -> Any:  # pragma: no cover
        raise NotImplementedError

    def stream_ids(self, *args: Any, **kwargs: Any) -> list[str]:  # pragma: no cover
        raise NotImplementedError

    def snapshot_streams(self) -> list[str]:  # pragma: no cover
        raise NotImplementedError

    def ping(self) -> bool:  # pragma: no cover
        raise NotImplementedError

    def health(self) -> Any:  # pragma: no cover
        raise NotImplementedError

    def get_connection(self) -> object:  # pragma: no cover
        raise NotImplementedError

    def clear(self) -> None:  # pragma: no cover
        raise NotImplementedError


class _StoreWithCapabilities(_StoreWithoutCapabilities):
    @property
    def capabilities(self) -> EventStoreCapabilities:  # pragma: no cover
        return EventStoreCapabilities.BASIC


@pytest.mark.no_test_domain
class TestCapabilitiesIsRequired:
    def test_subclass_without_capabilities_cannot_be_instantiated(self):
        with pytest.raises(TypeError, match=r"abstract methods? '?capabilities'?"):
            _StoreWithoutCapabilities("Partial", None, {})  # type: ignore[abstract, arg-type]

    def test_subclass_with_capabilities_can_be_instantiated(self):
        store = _StoreWithCapabilities("Complete", None, {})  # type: ignore[arg-type]

        assert EventStorePort in type(store).__mro__


@pytest.mark.no_test_domain
class TestSnapshotStreamsIsRequired:
    def test_subclass_without_snapshot_streams_cannot_be_instantiated(self):
        members = {
            name: getattr(_StoreWithCapabilities, name)
            for name in EventStorePort.__abstractmethods__
            if name != "snapshot_streams"
        }
        members["__init__"] = _StoreWithCapabilities.__init__
        store_class = type("_StoreWithoutSnapshotStreams", (EventStorePort,), members)

        with pytest.raises(TypeError, match=r"abstract methods? '?snapshot_streams'?"):
            store_class("Partial", None, {})
