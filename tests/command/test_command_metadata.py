from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from protean import Aggregate, Command, Event
from protean.exceptions import IncorrectUsageError
from protean.fields import Identifier, String
from protean.utils import Processing, fqn
from protean.utils.eventing import (
    Message,
    MessageEnvelope,
    MessageHeaders,
    Metadata,
    TraceParent,
)
from protean.utils.globals import g


class User(Aggregate):
    id: Identifier(identifier=True)
    email: String()
    name: String()


class Login(Command, part_of=User):
    user_id: Identifier(identifier=True)


class Logout(Command, part_of=User):
    __version__ = 2
    user_id: Identifier(identifier=True)


class LoginWithVersionOptionAndAttribute(Command, part_of=User, version=2):
    __version__ = 2
    user_id: Identifier(identifier=True)


class LoggedIn(Event, part_of=User):
    user_id: Identifier(identifier=True)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(Login)
    test_domain.register(LoggedIn)
    test_domain.init(traverse=False)


class TestMetadataType:
    def test_metadata_has_type_field(self):
        # `_metadata` is a pydantic private attribute, so the test reads the class fields.
        from protean.utils.eventing import Metadata

        assert "headers" in Metadata.model_fields

    def test_command_metadata_type_default(self):
        assert hasattr(Login, "__type__")
        assert Login.__type__ == "Test.Login.v1"

    def test_type_value_in_metadata(self, test_domain):
        command = test_domain._enrich_command(Login(user_id=str(uuid4())), True)
        assert command._metadata.headers.type == "Test.Login.v1"


class TestMetadataVersion:
    # The type string reads the class name, so this command keeps the name
    # `Logout` beside the module-level `Logout` that sets `__version__`.
    class Logout(Command, part_of=User, version=3):
        user_id: Identifier(identifier=True)

    def test_metadata_has_command_version(self):
        # `_metadata` is a pydantic private attribute, so the test reads the class fields.
        from protean.utils.eventing import Metadata

        assert "domain" in Metadata.model_fields

    def test_command_metadata_version_default(self):
        command = Login(user_id=str(uuid4()))
        assert command._metadata.domain.version == 1

    def test_overridden_version(self, test_domain):
        test_domain.register(Logout)
        test_domain.init(traverse=False)

        command = Logout(user_id=str(uuid4()))
        assert command._metadata.domain.version == 2
        assert Logout.__type__ == "Test.Logout.v2"

    def test_version_option(self, test_domain):
        test_domain.register(self.Logout)

        test_domain.init(traverse=False)

        assert self.Logout.__version__ == 3
        assert self.Logout.__type__ == "Test.Logout.v3"

    def test_version_option_and_class_attribute_conflict(self, test_domain):
        with pytest.raises(IncorrectUsageError, match="declares its version twice"):
            test_domain.register(LoginWithVersionOptionAndAttribute)


class TestMetadataAsynchronous:
    def test_metadata_has_asynchronous_field(self):
        # `_metadata` is a pydantic private attribute, so the test reads the class fields.
        from protean.utils.eventing import DomainMeta

        assert "asynchronous" in DomainMeta.model_fields

    def test_command_metadata_asynchronous_default(self):
        command = Login(user_id=str(uuid4()))
        assert command._metadata.domain.asynchronous is True

    def test_command_metadata_asynchronous_override(self, test_domain):
        identifier = str(uuid4())
        command = Login(user_id=identifier)
        test_domain.process(command, asynchronous=False)

        last_command = test_domain.event_store.read_last_message(
            f"test::user:command-{identifier}"
        )
        assert last_command is not None
        assert last_command.metadata.domain.asynchronous is False

    def test_command_metadata_asynchronous_default_from_domain(self, test_domain):
        test_domain.config["command_processing"] = Processing.SYNC.value

        identifier = str(uuid4())
        command = Login(user_id=identifier)
        test_domain.process(command)

        last_command = test_domain.event_store.read_last_message(
            f"test::user:command-{identifier}"
        )
        assert last_command is not None
        assert last_command.metadata.domain.asynchronous is False


def test_command_metadata(test_domain):
    identifier = str(uuid4())
    command = test_domain._enrich_command(Login(user_id=identifier), True)

    expected_checksum = MessageEnvelope.compute_checksum(command.payload)

    command_dict = command.to_dict()

    # `_enrich_command` generates the correlation ID, so the test checks only its form.
    generated_correlation_id = command_dict["_metadata"]["domain"]["correlation_id"]
    assert generated_correlation_id is not None
    assert len(generated_correlation_id) == 32  # A UUID4 in hex form, with no dashes.

    message_id = command_dict["_metadata"]["headers"]["id"]
    assert UUID(message_id).version == 4
    assert message_id != identifier

    assert command_dict == {
        "_metadata": {
            "domain": {
                "fqn": fqn(Login),
                "kind": "COMMAND",
                "origin_stream": None,
                "stream_category": None,
                "version": 1,
                "sequence_id": None,
                "asynchronous": True,
                "expected_version": None,
                "priority": 0,
                "correlation_id": generated_correlation_id,
                "causation_id": None,
            },
            "envelope": {
                "specversion": "1.0",
                "checksum": expected_checksum,
            },
            "headers": {
                "id": message_id,
                "type": "Test.Login.v1",
                "stream": f"test::user:command-{identifier}",
                "time": command._metadata.headers.time.isoformat(),
                "traceparent": None,
                "idempotency_key": None,
                "deadline": None,
            },
            "event_store": None,
            "extensions": {},
        },
        "user_id": command.user_id,
    }


class TestCommandEnvelope:
    def test_enrich_command_adds_envelope_with_checksum(self, test_domain):
        identifier = str(uuid4())
        command = Login(user_id=identifier)

        enriched_command = test_domain._enrich_command(command, True)

        assert enriched_command._metadata.envelope is not None
        assert enriched_command._metadata.envelope.specversion == "1.0"

        expected_checksum = MessageEnvelope.compute_checksum(enriched_command.payload)
        assert enriched_command._metadata.envelope.checksum == expected_checksum

    def test_command_envelope_checksum_changes_with_payload(self, test_domain):
        command1 = Login(user_id=str(uuid4()))
        command2 = Login(user_id=str(uuid4()))

        enriched1 = test_domain._enrich_command(command1, True)
        enriched2 = test_domain._enrich_command(command2, True)

        assert (
            enriched1._metadata.envelope.checksum
            != enriched2._metadata.envelope.checksum
        )

    def test_command_envelope_checksum_consistent_for_same_payload(self, test_domain):
        identifier = str(uuid4())
        command1 = Login(user_id=identifier)
        command2 = Login(user_id=identifier)

        enriched1 = test_domain._enrich_command(command1, True)
        enriched2 = test_domain._enrich_command(command2, True)

        assert (
            enriched1._metadata.envelope.checksum
            == enriched2._metadata.envelope.checksum
        )


def _root_command(test_domain, **trace_ids):
    command = test_domain._command_processor.enrich(
        Login(user_id=str(uuid4())), asynchronous=True
    )
    if not trace_ids:
        return command
    domain = command._metadata.domain.model_copy(update=trace_ids)
    metadata = command._metadata.model_copy(update={"domain": domain})
    return Login(**command.payload, _metadata=metadata)


@contextmanager
def _in_context(message):
    g.message_in_context = message
    try:
        yield message
    finally:
        g.pop("message_in_context", None)


def _other_message(test_domain):
    return Message.from_domain_object(
        _root_command(test_domain, correlation_id="corr-X", causation_id="cause-X")
    )


class TestTraceIdsOnRebuildFromStoredMessage:
    def test_root_command_keeps_empty_causation_id(self, test_domain):
        root = _root_command(test_domain)
        stored_correlation_id = root._metadata.domain.correlation_id
        assert stored_correlation_id is not None
        assert root._metadata.domain.causation_id is None
        stored = Message.from_domain_object(root)

        with _in_context(_other_message(test_domain)):
            rebuilt = stored.to_domain_object()

        assert rebuilt._metadata.domain.correlation_id == stored_correlation_id
        assert rebuilt._metadata.domain.causation_id is None

    def test_root_command_keeps_both_empty_trace_ids(self, test_domain):
        stored = Message.from_domain_object(
            _root_command(test_domain, correlation_id=None, causation_id=None)
        )

        with _in_context(_other_message(test_domain)):
            rebuilt = stored.to_domain_object()

        assert rebuilt._metadata.domain.correlation_id is None
        assert rebuilt._metadata.domain.causation_id is None

    def test_message_in_context_does_not_cause_itself(self, test_domain):
        stored = Message.from_domain_object(_root_command(test_domain))

        with _in_context(stored):
            rebuilt = stored.to_domain_object()

        assert stored.metadata.headers.id is not None
        assert rebuilt._metadata.domain.causation_id != stored.metadata.headers.id
        assert rebuilt._metadata.domain.causation_id is None

    def test_direct_construction_still_inherits_context_trace_ids(self, test_domain):
        root = _root_command(test_domain, correlation_id=None, causation_id=None)

        with _in_context(_other_message(test_domain)) as other:
            command = Login(**root.payload, _metadata=root._metadata)

        assert command._metadata.domain.correlation_id == "corr-X"
        assert command._metadata.domain.causation_id == other.metadata.headers.id

    def test_rebuild_keyword_keeps_empty_stored_trace_ids(self, test_domain):
        root = _root_command(test_domain, correlation_id=None, causation_id=None)

        with _in_context(_other_message(test_domain)):
            command = Login(**root.payload, _metadata=root._metadata, _rebuild=True)

        assert "_rebuild" not in command.to_dict()
        assert command._metadata.domain.correlation_id is None
        assert command._metadata.domain.causation_id is None


def _with_origin_stream(command, origin_stream):
    message = Message.from_domain_object(command)
    domain = message.metadata.domain.model_copy(update={"origin_stream": origin_stream})
    metadata = message.metadata.model_copy(update={"domain": domain})
    return message.model_copy(update={"metadata": metadata})


def _event_from_stream_b():
    message = Message.from_domain_object(LoggedIn(user_id=str(uuid4())))
    headers = message.metadata.headers.model_copy(update={"stream": "test::stream-b"})
    metadata = message.metadata.model_copy(update={"headers": headers})
    message = message.model_copy(update={"metadata": metadata})
    # Commands built while handling this event take its stream
    assert message.metadata.domain.kind == "EVENT"
    assert message.metadata.headers.stream == "test::stream-b"
    return message


class TestOriginStreamOnRebuildFromStoredMessage:
    def test_empty_stored_origin_stream_stays_empty(self, test_domain):
        stored = _with_origin_stream(_root_command(test_domain), None)
        assert stored.metadata.domain.origin_stream is None

        with _in_context(_event_from_stream_b()):
            rebuilt = stored.to_domain_object()

        assert rebuilt._metadata.domain.origin_stream is None

    def test_stored_origin_stream_wins_over_context(self, test_domain):
        stored = _with_origin_stream(_root_command(test_domain), "test::stream-a")
        assert stored.metadata.domain.origin_stream == "test::stream-a"

        with _in_context(_event_from_stream_b()):
            rebuilt = stored.to_domain_object()

        assert rebuilt._metadata.domain.origin_stream == "test::stream-a"

    def test_stored_origin_stream_kept_with_no_message_in_context(self, test_domain):
        stored = _with_origin_stream(_root_command(test_domain), "test::stream-a")

        rebuilt = stored.to_domain_object()

        assert rebuilt._metadata.domain.origin_stream == "test::stream-a"

    def test_direct_construction_still_takes_origin_stream_from_context(
        self, test_domain
    ):
        root = _root_command(test_domain)

        with _in_context(_event_from_stream_b()):
            command = Login(**root.payload, _metadata=root._metadata)

        assert command._metadata.domain.origin_stream == "test::stream-b"

    def test_rebuild_keyword_keeps_the_stored_origin_stream(self, test_domain):
        root = _with_origin_stream(
            _root_command(test_domain), "test::stream-a"
        ).to_domain_object()

        with _in_context(_event_from_stream_b()):
            command = Login(**root.payload, _metadata=root._metadata, _rebuild=True)

        assert command._metadata.domain.origin_stream == "test::stream-a"


class TestStorePositions:
    def test_a_fresh_command_has_no_store_positions(self):
        assert Login(user_id=str(uuid4()))._metadata.event_store is None

    def test_a_command_rebuilt_from_the_store_keeps_its_positions(self, test_domain):
        identifier = str(uuid4())
        test_domain.process(Login(user_id=identifier), asynchronous=True)

        stored = test_domain.event_store.read_last_message(
            f"test::user:command-{identifier}"
        )
        assert stored is not None
        assert stored.metadata.event_store is not None
        assert stored.metadata.event_store.position == 0

        command = stored.to_domain_object()

        assert command._metadata.event_store == stored.metadata.event_store

    def test_a_new_command_built_from_a_rebuilt_ones_metadata_has_no_positions(
        self, test_domain
    ):
        identifier = str(uuid4())
        test_domain.process(Login(user_id=identifier), asynchronous=True)
        stored = test_domain.event_store.read_last_message(
            f"test::user:command-{identifier}"
        )
        rebuilt = stored.to_domain_object()
        assert rebuilt._metadata.event_store is not None

        copy = Login(user_id=identifier, _metadata=rebuilt._metadata)

        assert copy._metadata.event_store is None


class TestHeadersKeptForTraceparent:
    def test_incoming_headers_without_a_type_get_the_command_type(self):
        trace_id = "a" * 32
        traceparent = TraceParent(trace_id=trace_id, parent_id="b" * 16, sampled=True)
        deadline = datetime(2099, 1, 1, tzinfo=UTC)
        incoming = Metadata(
            headers=MessageHeaders(
                id="msg-1",
                traceparent=traceparent,
                idempotency_key="idem-1",
                deadline=deadline,
            )
        )

        command = Login(user_id=str(uuid4()), _metadata=incoming)

        headers = command._metadata.headers
        assert headers.type == Login.__type__
        assert headers.id == "msg-1"
        assert headers.traceparent.trace_id == trace_id
        assert headers.time is not None
        assert headers.idempotency_key == "idem-1"
        assert headers.deadline == deadline
