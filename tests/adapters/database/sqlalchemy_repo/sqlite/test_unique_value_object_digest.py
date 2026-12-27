"""SQLite stores a unique digest for each unique value object field."""

from typing import Any

import pytest
import sqlalchemy as sa

from protean import Aggregate, DatabaseModel, ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import Custom, String, field
from protean.fields import ValueObject as ValueObjectField

from ..unique_value_object_cases import (
    Phone,
    UniqueContact,
    UniqueValueObjectCases,
    registered,
)


@pytest.fixture
def sql_domain(test_domain):
    return registered(test_domain)


@pytest.mark.sqlite
class TestSqliteUniqueValueObjects(UniqueValueObjectCases):
    pass


@pytest.mark.sqlite
def test_a_model_that_renames_a_field_to_the_digest_column_raises(test_domain):
    class ContactModel(DatabaseModel, part_of=UniqueContact, database_type="sqlite"):
        name = sa.Column("phone_digest")

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.register(Phone)
        test_domain.register(UniqueContact)
        test_domain.register(ContactModel)
        test_domain.init(traverse=False)

    assert "stores `name` under `phone_digest`" in str(exc.value)


class QuotedContact(Aggregate):
    name: String(max_length=20)
    phone: "LatePhone" = field(unique=True)


class LatePhone(ValueObject):
    number: String(max_length=15)


@pytest.mark.sqlite
def test_the_rename_check_reads_a_quoted_value_object_name(test_domain):
    class QuotedModel(DatabaseModel, part_of=QuotedContact, database_type="sqlite"):
        name = sa.Column("phone_digest")

    test_domain.register(QuotedContact)
    test_domain.register(QuotedModel)
    test_domain.register(LatePhone)
    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert "stores `name` under `phone_digest`" in str(exc.value)


class Wax:
    """A type with no JSON form."""

    @classmethod
    def __get_pydantic_core_schema__(cls, source: Any, handler: Any) -> Any:
        from pydantic_core import core_schema

        return core_schema.is_instance_schema(cls)


class Seal(ValueObject):
    mark = Custom(Wax)


class Envelope(ValueObject):
    seal = ValueObjectField(Seal)


class SealedLetter(Aggregate):
    envelope = ValueObjectField(Envelope, unique=True)


class OpenLetter(Aggregate):
    envelope = ValueObjectField(Envelope)


@pytest.mark.sqlite
def test_a_unique_value_object_with_no_json_form_is_refused_at_init(test_domain):
    for element_cls in (Seal, Envelope, SealedLetter):
        test_domain.register(element_cls)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert "`SealedLetter.envelope` is a unique value object" in str(exc.value)
    assert "its field `seal.mark` holds `Wax`" in str(exc.value)


@pytest.mark.sqlite
def test_the_same_value_object_is_accepted_when_the_field_is_not_unique(test_domain):
    for element_cls in (Seal, Envelope, OpenLetter):
        test_domain.register(element_cls)

    test_domain.init(traverse=False)

    assert OpenLetter(envelope=Envelope(seal=Seal(mark=Wax()))).envelope is not None
