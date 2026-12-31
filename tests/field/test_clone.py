import copy
from unittest.mock import MagicMock

import pytest

from protean.fields import FieldSpec, ValueObjectList


class TestFieldSpecCopy:
    def test_copy_basic_fieldspec(self):
        field = FieldSpec(
            str,
            field_kind="text",
            description="Test Text",
            identifier=True,
            default="default_value",
            unique=True,
            choices=None,
            validators=[],
            error_messages={"invalid": "Invalid value"},
        )

        cloned = copy.copy(field)

        assert cloned is not field, "The copied field should be a new instance"
        assert cloned.description == field.description
        assert cloned.identifier == field.identifier
        assert cloned.default == field.default
        assert cloned.required == field.required
        assert cloned.unique == field.unique
        assert cloned.choices == field.choices
        assert cloned.validators == field.validators
        assert cloned.error_messages == field.error_messages

    def test_copy_with_choices(self):
        choices_mock = MagicMock()
        field = FieldSpec(
            str,
            field_kind="text",
            description="Test Text",
            identifier=False,
            default=None,
            required=False,
            unique=False,
            choices=choices_mock,
            validators=[],
            error_messages={"invalid_choice": "Invalid choice"},
        )

        cloned = copy.copy(field)

        assert cloned is not field, "The copied field should be a new instance"
        assert cloned.choices == field.choices, (
            "Choices should be identical in the copy"
        )

    def test_copy_with_validators(self):
        validators = [lambda x: x > 0]
        field = FieldSpec(
            str,
            field_kind="text",
            description="Test Text",
            identifier=False,
            default=None,
            required=False,
            unique=False,
            choices=None,
            validators=validators,
            error_messages={"required": "This field is required"},
        )

        cloned = copy.copy(field)

        assert cloned is not field, "The copied field should be a new instance"
        assert cloned.validators == field.validators, (
            "Validators should be identical in the copy"
        )

    def test_copy_with_default_callable(self):
        field = FieldSpec(
            str,
            field_kind="text",
            description="Test Text",
            identifier=False,
            default=lambda: "dynamic_default",
            required=False,
            unique=False,
            choices=None,
            validators=[],
            error_messages={"invalid": "Invalid value"},
        )

        cloned = copy.copy(field)

        assert cloned is not field, "The copied field should be a new instance"
        assert cloned.default is field.default, (
            "Default callable should be identical in the copy"
        )


@pytest.mark.parametrize("unique", [False, True])
def test_a_clone_keeps_whether_the_author_wrote_unique(unique):
    cloned = ValueObjectList(content_type=str, identifier=True, unique=unique)._clone()

    assert cloned.unique is True
    assert cloned._declared_unique is unique
