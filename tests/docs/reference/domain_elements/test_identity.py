import time
import uuid

import pytest

from protean import Aggregate, Domain
from protean.exceptions import NotSupportedError
from protean.fields import Auto, Identifier, String
from protean.utils.reflection import attributes, declared_fields, id_field
from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain


def test_user_id_is_the_declared_identity_field():
    example = load_example("guides/compose-a-domain/023/domain.py")

    assert list(declared_fields(example.User)) == ["user_id", "name"]
    assert id_field(example.User).field_name == "user_id"
    assert id_field(example.User).identifier is True
    assert list(attributes(example.User)) == ["user_id", "name", "_version"]


def test_user_id_is_generated_as_a_uuid_string():
    example = load_example("guides/compose-a-domain/023/domain.py")

    with example.domain.domain_context():
        user = example.User(name="John Doe")

    data = user.to_dict()
    assert list(data) == ["user_id", "name", "_version"]
    assert isinstance(data["user_id"], str)
    assert str(uuid.UUID(data["user_id"])) == data["user_id"]
    assert data["name"] == "John Doe"
    assert data["_version"] == -1


def test_an_id_field_is_added_when_none_is_declared():
    example = load_example(
        "guides/domain-definition/fields/simple-fields/001/domain.py"
    )

    assert list(declared_fields(example.Person)) == ["name", "id"]
    assert id_field(example.Person).field_name == "id"
    assert id_field(example.Person).identifier is True

    with example.domain.domain_context():
        person = example.Person(name="John Doe")

    assert uuid.UUID(person.id)


@pytest.mark.parametrize(
    ("identity_type", "passed", "expected"),
    [
        ("uuid", "9cf4ddc4-2919-4021-bd1a-c8083b5fdda7", uuid.UUID),
        ("string", uuid.uuid4(), str),
        ("integer", 42, int),
    ],
)
def test_a_passed_id_takes_the_form_of_the_identity_type(
    identity_type, passed, expected
):
    domain = Domain(name="People", config={"identity_type": identity_type})

    class Person(Aggregate):
        name: String(max_length=50)

    domain.register(Person)
    domain.init(traverse=False)

    with domain.domain_context():
        person = Person(id=passed, name="John Doe")

    assert type(person.id) is expected
    assert str(person.id) == str(passed)


def test_two_identifier_fields_are_rejected():
    example = load_example("guides/compose-a-domain/023/domain.py")

    with pytest.raises(NotSupportedError) as exc:

        class Order(Aggregate):
            order_id = Auto(identifier=True)
            customer_id = Identifier(identifier=True)

        example.domain.register(Order)

    message = (
        "Multiple identifier fields found in entity Order. "
        "Only one identifier field is allowed."
    )
    assert str(exc.value) == str({"_entity": [message]})


def test_custom_function_generates_an_epoch_millisecond_identity():
    example = load_example("guides/compose-a-domain/024/domain.py")

    before = int(time.time() * 1000)
    with example.domain.domain_context():
        user = example.User(name="John Doe")
    after = int(time.time() * 1000)

    data = user.to_dict()
    assert list(data) == ["user_id", "name", "_version"]
    # The function returns an int. The Auto field holds it as a digit string.
    assert isinstance(data["user_id"], str)
    assert data["user_id"].isdigit()
    assert before <= int(data["user_id"]) <= after
    assert data["name"] == "John Doe"
