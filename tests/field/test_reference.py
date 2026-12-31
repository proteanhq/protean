import pytest

from protean import Aggregate, Entity
from protean.exceptions import ValidationError
from protean.fields import field
from protean.fields.association import _Reference


class Address(Entity, part_of="User"):
    postal_code: str | None = field(max_length=6, default=None)


class User(Aggregate):
    address = _Reference(Address, required=True)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(Address)
    test_domain.init(traverse=False)


def test_required_references_throw_a_validation_error_on_empty():
    ref = _Reference(Address, required=True)

    with pytest.raises(ValidationError) as exc:
        ref._load(None)

    assert exc.value.messages == {"unlinked": ["is required"]}


def test_required_references_in_entity_throw_a_validation_error_on_empty():
    with pytest.raises(ValidationError) as exc:
        User()

    assert exc.value.messages == {"address": ["is required"]}
