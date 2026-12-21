import pytest

from protean import Aggregate, Event
from protean.exceptions import ValidationError
from protean.fields import Identifier, String


class User(Aggregate):
    name: String()


class Registered(Event, part_of=User):
    user_id: Identifier()
    name: String(required=True)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(Registered)
    test_domain.init(traverse=False)


def test_builds_event():
    event = Registered.from_dict({"name": "a"})

    assert isinstance(event, Registered)
    assert event.name == "a"


def test_sets_the_metadata_the_constructor_sets():
    event = Registered.from_dict({"user_id": "1", "name": "a"})

    assert event._metadata.headers.type == "Test.Registered.v1"
    assert event._metadata.domain.kind == "EVENT"


def test_refuses_its_own_to_dict_output():
    event = Registered(user_id="1", name="a")

    with pytest.raises(ValidationError) as exc:
        Registered.from_dict(event.to_dict())

    assert list(exc.value.messages) == ["_metadata"]


@pytest.mark.parametrize(
    "key, value",
    [("_metadata", {}), ("_rebuild", True), ("_expected_version", 2)],
)
def test_refuses_underscore_key(key, value):
    with pytest.raises(ValidationError) as exc:
        Registered.from_dict({"name": "a", key: value})

    assert list(exc.value.messages) == [key]


@pytest.mark.parametrize("data", [[], "name", None])
def test_refuses_input_that_is_not_a_dict(data):
    with pytest.raises(TypeError) as exc:
        Registered.from_dict(data)

    assert str(exc.value) == (
        f"Registered.from_dict() takes a dict, but received {type(data).__name__}."
    )
