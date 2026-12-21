import pytest

from protean import Aggregate, Command, ValueObject
from protean.exceptions import ValidationError
from protean.fields import Identifier, String, field
from protean.fields import ValueObject as ValueObjectField


class User(Aggregate, event_sourced=True):
    id: Identifier(identifier=True)
    email: String()
    name: String()


class Register(Command, part_of=User):
    user_id: Identifier(identifier=True)
    email: String()
    name: String()


def test_domain_stores_command_type_for_easy_retrieval(test_domain):
    test_domain.register(User)
    test_domain.register(Register)
    test_domain.init(traverse=False)

    assert Register.__type__ in test_domain._events_and_commands


def test_positional_dict_with_kwargs_raises_type_error(test_domain):
    test_domain.register(User)
    test_domain.register(Register)
    test_domain.init(traverse=False)

    with pytest.raises(TypeError) as exc:
        Register({"user_id": "1", "name": "John"}, name="Jane")
    assert str(exc.value) == (
        "Register takes keyword arguments only. "
        "Build it from a dict of values as Register(**(template | {...}))."
    )


def test_merged_dict_unpacked_as_keywords(test_domain):
    test_domain.register(User)
    test_domain.register(Register)
    test_domain.init(traverse=False)

    command = Register(**({"user_id": "1", "name": "John"} | {"name": "Jane"}))
    assert command.user_id == "1"
    assert command.name == "Jane"


def test_non_dict_positional_arg_raises_type_error(test_domain):
    test_domain.register(User)
    test_domain.register(Register)
    test_domain.init(traverse=False)

    with pytest.raises(TypeError) as exc:
        Register("not-a-dict")
    assert str(exc.value) == (
        "Register takes keyword arguments only. "
        "Build it from a dict of values as Register(**(template | {...}))."
    )


class Addr(ValueObject):
    city: String(required=True)


class Relocate(Command, part_of=User):
    name: String(required=True)
    addrs: list[Addr] = field(default_factory=list)
    home = ValueObjectField(Addr)


class TestCommandFromDict:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(User)
        test_domain.register(Register)
        test_domain.register(Relocate)
        test_domain.register(Addr, part_of=User)
        test_domain.init(traverse=False)

    def test_builds_command(self):
        command = Relocate.from_dict({"name": "a"})

        assert isinstance(command, Relocate)
        assert command.name == "a"

    def test_builds_each_item_of_a_list_of_value_objects(self):
        command = Relocate.from_dict(
            {"name": "a", "addrs": [{"city": "Pune"}, {"city": "Goa"}]}
        )

        assert len(command.addrs) == 2
        assert all(isinstance(addr, Addr) for addr in command.addrs)
        assert command.addrs[1].city == "Goa"

    def test_keys_a_list_item_error_by_the_item_field(self):
        with pytest.raises(ValidationError) as exc:
            Relocate.from_dict({"name": "a", "addrs": [{"city": "Pune"}, {}]})

        assert exc.value.messages == {"city": ["is required"]}

    def test_reports_the_constructor_errors_for_a_bad_value_object(self):
        with pytest.raises(ValidationError) as from_dict_exc:
            Relocate.from_dict({"name": "a", "home": {}})
        with pytest.raises(ValidationError) as constructor_exc:
            Relocate(name="a", home={})

        assert from_dict_exc.value.messages == constructor_exc.value.messages
        assert from_dict_exc.value.messages == {"home.city": ["is required"]}

    def test_sets_the_metadata_the_constructor_sets(self):
        command = Register.from_dict({"user_id": "1", "name": "a"})

        assert command._metadata.headers.type == "Test.Register.v1"
        assert command._metadata.domain.kind == "COMMAND"

    @pytest.mark.parametrize(
        "key, value", [("_metadata", {}), ("_rebuild", True), ("_version", 1)]
    )
    def test_refuses_underscore_key(self, key, value):
        with pytest.raises(ValidationError) as exc:
            Relocate.from_dict({"name": "a", key: value})

        assert list(exc.value.messages) == [key]

    @pytest.mark.parametrize("data", [[], "name", None])
    def test_refuses_input_that_is_not_a_dict(self, data):
        with pytest.raises(TypeError) as exc:
            Relocate.from_dict(data)

        assert str(exc.value) == (
            f"Relocate.from_dict() takes a dict, but received {type(data).__name__}."
        )
