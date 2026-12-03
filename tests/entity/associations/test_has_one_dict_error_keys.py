"""A dict passed where a ``HasOne`` entity is expected reports each error under
a dotted key that starts with the association's name."""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.exceptions import ValidationError
from protean.fields import HasOne, String


class Badge(BaseEntity):
    code: String(required=True)


class User(BaseAggregate):
    code: String()
    badge = HasOne(Badge)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(Badge, part_of=User)
    test_domain.init(traverse=False)


def _assign(value):
    User().badge = value


@pytest.mark.parametrize(
    "build",
    [
        pytest.param(lambda value: User(badge=value), id="construction"),
        pytest.param(_assign, id="assignment"),
    ],
)
def test_missing_field_is_keyed_under_the_association(build):
    with pytest.raises(ValidationError) as exc:
        build({})

    assert exc.value.messages == {"badge.code": ["is required"]}
    assert "code" not in exc.value.messages


def test_valid_dict_builds_and_links_the_child_entity():
    user = User(badge={"code": "GOLD"})

    assert user.badge.code == "GOLD"
    assert user.badge.user_id == user.id
