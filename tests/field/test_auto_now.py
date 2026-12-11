"""``tests/aggregate/test_pre_persist_lifecycle.py`` covers the save-time stamping of ``auto_now`` and ``auto_now_add``."""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.exceptions import ValidationError
from protean.fields import Date, DateTime, Integer, String
from protean.utils.reflection import fields


class Widget(BaseAggregate):
    name: String(max_length=50)
    created_at: DateTime(auto_now_add=True)
    updated_at: DateTime(auto_now=True)
    on_date: Date(auto_now=True)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Widget)
    test_domain.init(traverse=False)


def test_auto_now_metadata_is_carried_onto_the_resolved_field():
    widget_fields = fields(Widget)

    assert widget_fields["created_at"].auto_now_add is True
    assert widget_fields["created_at"].auto_now is False
    assert widget_fields["updated_at"].auto_now is True
    assert widget_fields["updated_at"].auto_now_add is False
    assert widget_fields["on_date"].auto_now is True


def test_plain_fields_default_to_no_auto_now():
    assert fields(Widget)["name"].auto_now is False
    assert fields(Widget)["name"].auto_now_add is False


def test_auto_now_fields_are_optional_and_unset_before_save():
    # The framework stamps the values at save time, so a new in-memory instance
    # holds None. A ``default=utc_now`` field gets its value at construction.
    widget = Widget(name="gadget")

    assert widget.created_at is None
    assert widget.updated_at is None
    assert widget.on_date is None


@pytest.mark.parametrize("factory", [String, Integer])
def test_auto_now_rejected_on_non_temporal_fields(factory):
    with pytest.raises(ValidationError):
        factory(auto_now=True)

    with pytest.raises(ValidationError):
        factory(auto_now_add=True)


def test_auto_now_and_auto_now_add_are_mutually_exclusive():
    with pytest.raises(ValidationError):
        DateTime(auto_now=True, auto_now_add=True)


def test_auto_now_fields_cannot_be_required():
    # The framework stamps the value at save time, so nobody could construct a
    # required auto_now field.
    with pytest.raises(ValidationError):
        DateTime(auto_now=True, required=True)

    with pytest.raises(ValidationError):
        DateTime(auto_now_add=True, required=True)


def test_auto_now_allowed_on_date_fields():
    assert Date(auto_now=True) is not None
    assert Date(auto_now_add=True) is not None


def test_resolved_field_defaults_auto_now_when_metadata_is_non_dict():
    # A raw Pydantic FieldInfo can carry a callable json_schema_extra in place
    # of a dict. ResolvedField then uses its defaults.
    from pydantic.fields import FieldInfo

    from protean.fields.resolved import ResolvedField

    field_info = FieldInfo(annotation=str, json_schema_extra=lambda schema: None)
    resolved = ResolvedField("x", field_info, str)

    assert resolved.auto_now is False
    assert resolved.auto_now_add is False
