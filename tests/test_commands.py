import pytest

from protean import Aggregate, Command
from protean.exceptions import IncorrectUsageError, NotSupportedError, ValidationError
from protean.fields import field
from protean.utils import _fully_qualified_name
from protean.utils.reflection import fields


class User(Aggregate):
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None
    address: str | None = None


class UserRegistrationCommand(Command, part_of=User):
    email: str = field(identifier=True, max_length=250)
    username: str = field(max_length=50)
    password: str = field(max_length=255)
    age: int = 21


class AbstractCommand(Command):
    foo: str | None = None


class AbstractCommand2(Command, abstract=True):
    foo: str | None = None


class ConcreteCommand2(AbstractCommand2, Command, part_of=User):
    bar: str | None = None


class ConcreteCommand3(AbstractCommand, Command, part_of=User):
    bar: str | None = None


class TestCommandInitialization:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(User)
        test_domain.register(UserRegistrationCommand)
        test_domain.init(traverse=False)

    def test_that_command_object_class_cannot_be_instantiated(self):
        with pytest.raises(NotSupportedError):
            Command()

    def test_that_a_concrete_dto_can_be_instantiated(self):
        command = UserRegistrationCommand(
            email="john.doe@gmail.com",
            username="john.doe",
            password="secret1!",
        )
        assert command is not None

    def test_that_invalid_data_input_throws_an_exception(self):
        with pytest.raises(ValidationError) as exception1:
            UserRegistrationCommand(
                foo="bar",
                username="john.doe",
                password="secret1!",
            )
        assert "Extra inputs are not permitted" in str(exception1.value.messages["foo"])
        assert "is required" in str(exception1.value.messages["email"])

        with pytest.raises(ValidationError) as exception2:
            UserRegistrationCommand(
                email="john.doe@gmail.com",
                username="123456789012345678901234567890123456789012345678901234567890",
                password="secret1!",
            )
        assert exception2.value.messages == {
            "username": ["String should have at most 50 characters"]
        }

    def test_command_missing_required_fields_raises_validation_error(self):
        with pytest.raises(ValidationError) as exc:
            UserRegistrationCommand(
                username="john.doe",
                password="secret1!",
            )

        assert "email" in exc.value.messages
        assert "is required" in exc.value.messages["email"]


class TestCommandRegistration:
    def test_that_command_can_be_registered_with_domain(self, test_domain):
        test_domain.register(UserRegistrationCommand)

        assert (
            _fully_qualified_name(UserRegistrationCommand)
            in test_domain.registry.commands
        )


class TestCommandProperties:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(User)
        test_domain.register(UserRegistrationCommand)
        test_domain.init(traverse=False)

    def test_two_commands_with_equal_values_are_considered_equal(self):
        command1 = UserRegistrationCommand(
            email="john.doe@gmail.com", username="john.doe", password="secret1!"
        )
        command2 = UserRegistrationCommand(
            email="john.doe@gmail.com", username="john.doe", password="secret1!"
        )

        # The metadata, such as the timestamp, can differ, so only the payloads are equal.
        assert command1.payload == command2.payload

    def test_that_commands_are_immutable(self):
        command = UserRegistrationCommand(
            email="john.doe@gmail.com", username="john.doe", password="secret1!"
        )
        with pytest.raises(IncorrectUsageError):
            command.username = "jane.doe"

    def test_output_to_dict(self):
        command = UserRegistrationCommand(
            email="john.doe@gmail.com", username="john.doe", password="secret1!"
        )
        assert command.payload == {
            "email": "john.doe@gmail.com",
            "username": "john.doe",
            "password": "secret1!",
            "age": 21,
        }

    def test_different_commands_are_distinct(self, test_domain):
        command1 = test_domain._enrich_command(
            UserRegistrationCommand(
                email="john.doe@gmail.com", username="john.doe", password="secret1!"
            ),
            asynchronous=True,
        )
        command2 = test_domain._enrich_command(
            UserRegistrationCommand(
                email="jane.doe@gmail.com",
                username="jane.doe",
                password="not-so-secret!",
            ),
            asynchronous=True,
        )

        assert command1 != command2


class TestCommandInheritance:
    class ConcreteCommand(AbstractCommand):
        bar: str | None = None

    def test_inheritance_of_parent_fields(self):
        assert all(
            field_name in fields(TestCommandInheritance.ConcreteCommand)
            for field_name in ["foo", "bar"]
        )

    def test_inheritance_of_parent_fields_with_annotations(self, test_domain):
        test_domain.register(ConcreteCommand2)

        assert all(
            field_name in fields(ConcreteCommand2) for field_name in ["foo", "bar"]
        )

    def test_inheritance_of_parent_fields_with_child_annotation_alone(
        self, test_domain
    ):
        test_domain.register(ConcreteCommand3)

        assert all(
            field_name in fields(ConcreteCommand3) for field_name in ["foo", "bar"]
        )
