"""Only aggregates, entities, value objects and domain services run invariants.

An event takes rules on its data as field constraints and ``validators=[...]``.
"""

import pytest

from protean import Aggregate, Event
from protean.core.entity import invariant
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import Identifier, String
from protean.fields.validators import MinLengthValidator

HINT = "field constraints and `validators=[...]`"


class User(Aggregate):
    email = String()


class NameMustBeLong:
    @invariant.post
    def name_must_be_long(self):
        if len(self.name) < 3:
            raise ValidationError({"name": ["too short"]})


def test_a_post_invariant_on_a_decorated_event_raises(test_domain):
    test_domain.register(User)

    with pytest.raises(IncorrectUsageError, match="`Registered`.*`name_is_set`") as exc:

        class Registered(Event, part_of=User):
            user_id = Identifier(identifier=True)
            name = String()

            @invariant.post
            def name_is_set(self):
                if not self.name:
                    raise ValidationError({"name": ["is required"]})

        test_domain.register(Registered)

    assert str(exc.value).startswith("Event `Registered` declares invariant")


def test_a_pre_invariant_on_a_decorated_event_raises(test_domain):
    test_domain.register(User)

    with pytest.raises(IncorrectUsageError, match="`Registered`.*`name_is_set`"):

        class Registered(Event, part_of=User):
            user_id = Identifier(identifier=True)
            name = String()

            @invariant.pre
            def name_is_set(self):
                if not self.name:
                    raise ValidationError({"name": ["is required"]})

        test_domain.register(Registered)


def test_an_invariant_inherited_from_a_mixin_raises_and_names_the_subclass():
    with pytest.raises(IncorrectUsageError, match="`Registered`.*`name_must_be_long`"):

        class Registered(NameMustBeLong, Event):
            user_id = Identifier(identifier=True)
            name = String()


def test_an_invariant_inherited_from_a_mixin_raises_on_a_decorated_event(test_domain):
    test_domain.register(User)

    with pytest.raises(
        IncorrectUsageError, match="`Registered`.*`name_must_be_long`"
    ) as exc:

        class Registered(NameMustBeLong, Event, part_of=User):
            user_id = Identifier(identifier=True)
            name = String()

        test_domain.register(Registered)

    assert HINT in str(exc.value)
    assert test_domain.registry.events == {}


def test_a_subclassed_event_raises_at_class_definition():
    with pytest.raises(IncorrectUsageError, match="`Registered`.*`name_is_set`"):

        class Registered(Event):
            user_id = Identifier(identifier=True)
            name = String()

            @invariant.post
            def name_is_set(self):
                pass


def test_the_message_points_to_field_constraints_and_validators():
    with pytest.raises(IncorrectUsageError) as exc:

        class Registered(Event):
            name = String()

            @invariant.post
            def name_is_set(self):
                pass

    assert HINT in str(exc.value)
    assert "aggregates, entities, value objects and domain services" in str(exc.value)


def test_an_event_with_a_field_validator_registers_and_validates(test_domain):
    test_domain.register(User)

    class Registered(Event, part_of=User):
        user_id = Identifier(identifier=True)
        name = String(validators=[MinLengthValidator(3)])

    test_domain.register(Registered)

    test_domain.init(traverse=False)

    # Only the kinds that run invariants carry an ``_invariants`` registry.
    assert not hasattr(Registered, "_invariants")

    assert Registered(user_id="1", name="Ada").name == "Ada"

    with pytest.raises(ValidationError) as exc:
        Registered(user_id="1", name="Al")

    assert exc.value.messages == {"name": ["value has less than 3 characters"]}
