import pytest

from protean import Aggregate, Command
from protean.fields import Identifier, String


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
