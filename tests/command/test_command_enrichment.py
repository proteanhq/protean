from datetime import datetime
from uuid import uuid4

import pytest

from protean import Aggregate, Command, CommandHandler, Event
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import auto, field
from protean.utils.eventing import Message
from protean.utils.mixins import handle


class User(Aggregate):
    id: str = auto(identifier=True)
    email: str | None = None
    name: str | None = None


class Register(Command, part_of=User):
    user_id: str = field(identifier=True)
    email: str | None = None


class Activate(Command, part_of=User):
    user_id: str = field(identifier=True)


class UserRegistered(Event, part_of=User):
    user_id: str = field(identifier=True)


class RegisterHandler(CommandHandler, part_of=User):
    @handle(Register)
    def handle_register(self, command: Register):
        User(id=command.user_id, email=command.email, name="Test")


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(Register)
    test_domain.register(Activate)
    test_domain.register(UserRegistered)
    test_domain.register(RegisterHandler)
    test_domain.init(traverse=False)


class TestBasicCommandEnrichment:
    def test_single_enricher(self, test_domain):
        def add_request_id(command):
            return {"request_id": "req-123"}

        test_domain.register_command_enricher(add_request_id)

        command = Register(user_id=str(uuid4()), email="a@b.com")
        enriched = test_domain._enrich_command(command, asynchronous=True)

        assert enriched._metadata.extensions == {"request_id": "req-123"}

    def test_the_command_an_enricher_receives_has_no_id_or_stream(self, test_domain):
        seen = []

        def record(command):
            headers = command._metadata.headers
            seen.append((headers.id, headers.stream))
            return {}

        test_domain.register_command_enricher(record)

        command = Register(user_id=str(uuid4()), email="a@b.com")
        enriched = test_domain._enrich_command(command, asynchronous=True)

        assert seen == [(None, None)]
        assert enriched._metadata.headers.id is not None
        assert enriched._metadata.headers.stream is not None

    def test_multiple_enrichers_merge(self, test_domain):
        def add_user(command):
            return {"user_id": "u-123"}

        def add_tenant(command):
            return {"tenant_id": "t-456"}

        test_domain.register_command_enricher(add_user)
        test_domain.register_command_enricher(add_tenant)

        command = Register(user_id=str(uuid4()), email="a@b.com")
        enriched = test_domain._enrich_command(command, asynchronous=True)

        assert enriched._metadata.extensions == {
            "user_id": "u-123",
            "tenant_id": "t-456",
        }

    def test_later_enricher_overrides_earlier(self, test_domain):
        def first(command):
            return {"source": "first"}

        def second(command):
            return {"source": "second"}

        test_domain.register_command_enricher(first)
        test_domain.register_command_enricher(second)

        command = Register(user_id=str(uuid4()), email="a@b.com")
        enriched = test_domain._enrich_command(command, asynchronous=True)

        assert enriched._metadata.extensions["source"] == "second"


class TestEnricherAccess:
    def test_enricher_can_read_command_fields(self, test_domain):
        def mirror_email(command):
            return {"command_email": command.email}

        test_domain.register_command_enricher(mirror_email)

        command = Register(user_id=str(uuid4()), email="test@example.com")
        enriched = test_domain._enrich_command(command, asynchronous=True)

        assert enriched._metadata.extensions["command_email"] == "test@example.com"


class TestCommandEnricherEdgeCases:
    def test_no_enrichers_gives_empty_extensions(self, test_domain):
        command = Register(user_id=str(uuid4()), email="a@b.com")
        enriched = test_domain._enrich_command(command, asynchronous=True)

        assert enriched._metadata.extensions == {}

    def test_enricher_returning_none(self, test_domain):
        def noop(command):
            return None

        test_domain.register_command_enricher(noop)

        command = Register(user_id=str(uuid4()), email="a@b.com")
        enriched = test_domain._enrich_command(command, asynchronous=True)

        assert enriched._metadata.extensions == {}

    def test_enricher_returning_empty_dict(self, test_domain):
        def noop(command):
            return {}

        test_domain.register_command_enricher(noop)

        command = Register(user_id=str(uuid4()), email="a@b.com")
        enriched = test_domain._enrich_command(command, asynchronous=True)

        assert enriched._metadata.extensions == {}

    def test_error_in_enricher_propagates(self, test_domain):
        def bad_enricher(command):
            raise ValueError("enricher failed")

        test_domain.register_command_enricher(bad_enricher)

        command = Register(user_id=str(uuid4()), email="a@b.com")
        with pytest.raises(ValueError, match="enricher failed"):
            test_domain._enrich_command(command, asynchronous=True)

    def test_non_callable_raises_error(self, test_domain):
        with pytest.raises(IncorrectUsageError, match="callable"):
            test_domain.register_command_enricher(42)


class TestDecoratorRegistration:
    def test_command_enricher_decorator(self, test_domain):
        @test_domain.command_enricher
        def add_source(command):
            return {"source": "decorator"}

        assert callable(add_source)
        assert add_source.__name__ == "add_source"

        command = Register(user_id=str(uuid4()), email="a@b.com")
        enriched = test_domain._enrich_command(command, asynchronous=True)

        assert enriched._metadata.extensions == {"source": "decorator"}


class TestExtensionsThroughProcessing:
    def test_extensions_reach_event_store(self, test_domain):
        def add_context(command):
            return {"tenant_id": "acme"}

        test_domain.register_command_enricher(add_context)

        identifier = str(uuid4())
        command = Register(user_id=identifier, email="a@b.com")
        test_domain.process(command, asynchronous=False)

        last_msg = test_domain.event_store.read_last_message(
            f"test::user:command-{identifier}"
        )
        assert last_msg is not None
        assert last_msg.metadata.extensions == {"tenant_id": "acme"}

    def test_failing_enricher_stops_processing(self, test_domain):
        def bad_enricher(command):
            raise ValueError("enricher failed")

        test_domain.register_command_enricher(bad_enricher)

        identifier = str(uuid4())
        command = Register(user_id=identifier, email="a@b.com")
        with pytest.raises(ValueError, match="enricher failed"):
            test_domain.process(command, asynchronous=False)

        assert (
            test_domain.event_store.read_last_message(
                f"test::user:command-{identifier}"
            )
            is None
        )


class TestSerializationRoundTrip:
    def test_extensions_survive_message_round_trip(self, test_domain):
        def add_context(command):
            return {"request_id": "r-1", "ip": "127.0.0.1"}

        test_domain.register_command_enricher(add_context)

        command = Register(user_id=str(uuid4()), email="a@b.com")
        enriched = test_domain._enrich_command(command, asynchronous=True)

        message = Message.from_domain_object(enriched)
        msg_dict = message.to_dict()

        assert msg_dict["metadata"]["extensions"] == {
            "request_id": "r-1",
            "ip": "127.0.0.1",
        }

        restored = Message.deserialize(msg_dict)
        assert restored.metadata.extensions == {
            "request_id": "r-1",
            "ip": "127.0.0.1",
        }

    def test_empty_extensions_in_serialization(self, test_domain):
        command = Register(user_id=str(uuid4()), email="a@b.com")
        enriched = test_domain._enrich_command(command, asynchronous=True)

        message = Message.from_domain_object(enriched)
        msg_dict = message.to_dict()

        assert msg_dict["metadata"]["extensions"] == {}

        restored = Message.deserialize(msg_dict)
        assert restored.metadata.extensions == {}


class TestNonJsonExtensions:
    def test_enricher_returning_a_datetime_raises(self, test_domain):
        def add_time(command):
            return {"at": datetime.now()}

        test_domain.register_command_enricher(add_time)
        command = Register(user_id=str(uuid4()), email="a@b.com")

        with pytest.raises(ValidationError) as exc_info:
            test_domain._enrich_command(command, asynchronous=True)

        assert exc_info.value.messages == {
            "extensions": [
                "Value at 'at' is of type datetime, which is not a JSON type"
            ]
        }

    def test_enricher_returning_a_string_succeeds(self, test_domain):
        def add_time(command):
            return {"at": "noon"}

        test_domain.register_command_enricher(add_time)
        command = Register(user_id=str(uuid4()), email="a@b.com")

        enriched = test_domain._enrich_command(command, asynchronous=True)

        assert enriched._metadata.extensions == {"at": "noon"}
