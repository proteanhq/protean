import enum

import pytest

from protean.exceptions import ValidationError
from protean.fields.base import Field


# Field is abstract, so the tests use a minimal subclass.
class ConcreteField(Field):
    def _cast_to_type(self, value):
        return value

    def as_dict(self, value):
        return value


class TestFieldReprParams:
    def test_description_in_repr(self):
        field = ConcreteField(description="A test field")
        values = field._generic_param_values_for_repr()
        assert "description='A test field'" in values

    def test_identifier_in_repr(self):
        field = ConcreteField(identifier=True)
        values = field._generic_param_values_for_repr()
        assert "identifier=True" in values

    def test_referenced_as_in_repr(self):
        field = ConcreteField(referenced_as="alt_name")
        values = field._generic_param_values_for_repr()
        assert "referenced_as='alt_name'" in values

    def test_non_string_default_in_repr(self):
        field = ConcreteField(default=42)
        values = field._generic_param_values_for_repr()
        assert "default=42" in values


class TestFieldDelete:
    def test_field_delete(self):
        field = ConcreteField()
        field.field_name = "test_field"

        class FakeInstance:
            pass

        instance = FakeInstance()
        instance.__dict__["test_field"] = "some_value"
        field.__delete__(instance)
        assert "test_field" not in instance.__dict__


class TestFieldRunValidators:
    def test_run_validators_with_empty_value_returns_early(self):
        field = ConcreteField()
        field.field_name = "test_field"
        field._run_validators(None)

    def test_validators_given_as_an_iterator_run_on_every_value(self):
        def reject(value):
            raise ValidationError({"test_field": ["is refused"]})

        field = ConcreteField(validators=iter([reject]))
        field.field_name = "test_field"
        for _ in range(2):
            with pytest.raises(ValidationError):
                field._load("value")


class TestFieldClone:
    def test_clone_preserves_attributes(self):
        field = ConcreteField(
            referenced_as="test_ref",
            description="A field",
            identifier=False,
            default="hello",
            required=True,
            unique=False,
            validators=[],
        )
        cloned = field._clone()
        assert cloned is not field
        assert type(cloned) is type(field)
        assert cloned.referenced_as == field.referenced_as
        assert cloned.description == field.description
        assert cloned.default == field.default
        assert cloned.required == field.required


class TestFieldLoadWithChoices:
    def test_load_with_enum_choices(self):
        class Color(enum.Enum):
            RED = "red"
            GREEN = "green"
            BLUE = "blue"

        field = ConcreteField(choices=Color)
        field.field_name = "color"
        assert field._load(Color.RED) == "red"
        assert field._load("green") == "green"

    def test_load_with_invalid_enum_choice(self):
        class Status(enum.Enum):
            ACTIVE = "active"
            INACTIVE = "inactive"

        field = ConcreteField(choices=Status)
        field.field_name = "status"
        with pytest.raises(ValidationError):
            field._load("unknown")

    def test_load_with_list_choices(self):
        field = ConcreteField(choices=["a", "b", "c"])
        field.field_name = "letter"
        assert field._load("a") == "a"
        with pytest.raises(ValidationError):
            field._load("z")

    def test_load_with_none_returns_none(self):
        field = ConcreteField(required=False)
        field.field_name = "optional"
        assert field._load(None) is None


class TestFieldConstructor:
    def test_identifier_is_always_required_and_unique(self):
        field = ConcreteField(identifier=True, required=False, unique=False)
        assert field.required is True
        assert field.unique is True

    def test_error_messages_replace_the_default_for_their_code(self):
        field = ConcreteField(required=True, error_messages={"required": "needed"})
        field.field_name = "name"
        with pytest.raises(ValidationError) as exc:
            field._load(None)
        assert exc.value.messages == {"name": ["needed"]}
