"""A command with an ``@invariant`` method raises ``IncorrectUsageError``.

Invariants run only on aggregates, entities, value objects and domain
services. A command takes rules on its data as field constraints and
``validators=[...]``.
"""

import pytest

from protean import Aggregate, Command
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


def test_a_post_invariant_on_a_decorated_command_raises(test_domain):
    test_domain.register(User)

    with pytest.raises(IncorrectUsageError, match="`Register`.*`name_is_set`") as exc:

        class Register(Command, part_of=User):
            user_id = Identifier(identifier=True)
            name = String()

            @invariant.post
            def name_is_set(self):
                if not self.name:
                    raise ValidationError({"name": ["is required"]})

        test_domain.register(Register)

    assert str(exc.value).startswith("Command `Register` declares invariant")


def test_a_pre_invariant_on_a_decorated_command_raises(test_domain):
    test_domain.register(User)

    with pytest.raises(IncorrectUsageError, match="`Register`.*`name_is_set`"):

        class Register(Command, part_of=User):
            user_id = Identifier(identifier=True)
            name = String()

            @invariant.pre
            def name_is_set(self):
                if not self.name:
                    raise ValidationError({"name": ["is required"]})

        test_domain.register(Register)


def test_an_invariant_inherited_from_a_mixin_raises_and_names_the_subclass():
    with pytest.raises(IncorrectUsageError, match="`Register`.*`name_must_be_long`"):

        class Register(NameMustBeLong, Command):
            user_id = Identifier(identifier=True)
            name = String()


def test_an_invariant_inherited_from_a_mixin_raises_on_a_decorated_command(test_domain):
    test_domain.register(User)

    with pytest.raises(
        IncorrectUsageError, match="`Register`.*`name_must_be_long`"
    ) as exc:

        class Register(NameMustBeLong, Command, part_of=User):
            user_id = Identifier(identifier=True)
            name = String()

        test_domain.register(Register)

    assert HINT in str(exc.value)
    assert test_domain.registry.commands == {}


def test_a_subclassed_command_raises_at_class_definition():
    with pytest.raises(IncorrectUsageError, match="`Register`.*`name_is_set`"):

        class Register(Command):
            user_id = Identifier(identifier=True)
            name = String()

            @invariant.post
            def name_is_set(self):
                pass


@pytest.mark.parametrize("wrapper", [classmethod, staticmethod])
def test_an_invariant_wrapped_in_classmethod_or_staticmethod_raises(wrapper):
    with pytest.raises(IncorrectUsageError, match="`Register`.*`name_is_set`"):

        class Register(Command):
            user_id = Identifier(identifier=True)
            name = String()

            name_is_set = wrapper(invariant.post(lambda *args: None))


@pytest.mark.parametrize("wrapper", [classmethod, staticmethod])
def test_an_inherited_invariant_wrapped_in_classmethod_or_staticmethod_raises(
    test_domain, wrapper
):
    class Mixin:
        name_is_set = wrapper(invariant.pre(lambda *args: None))

    test_domain.register(User)

    with pytest.raises(IncorrectUsageError, match="`Register`.*`name_is_set`"):

        class Register(Mixin, Command, part_of=User):
            user_id = Identifier(identifier=True)
            name = String()

        test_domain.register(Register)


def test_the_message_points_to_field_constraints_and_validators():
    with pytest.raises(IncorrectUsageError) as exc:

        class Register(Command):
            name = String()

            @invariant.post
            def name_is_set(self):
                pass

    assert HINT in str(exc.value)
    assert "aggregates, entities, value objects and domain services" in str(exc.value)


def test_a_command_with_a_field_validator_registers_and_validates(test_domain):
    test_domain.register(User)

    class Register(Command, part_of=User):
        user_id = Identifier(identifier=True)
        name = String(validators=[MinLengthValidator(3)])

    test_domain.register(Register)

    test_domain.init(traverse=False)

    # Only the kinds that run invariants carry an ``_invariants`` registry.
    assert not hasattr(Register, "_invariants")

    assert Register(user_id="1", name="Ada").name == "Ada"

    with pytest.raises(ValidationError) as exc:
        Register(user_id="1", name="Al")

    assert exc.value.messages == {"name": ["value has less than 3 characters"]}
