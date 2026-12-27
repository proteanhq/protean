"""SQLite stores a unique digest for each unique value object field."""

from collections import defaultdict, deque
from collections.abc import Hashable, Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, NewType, TypedDict

import pytest
import sqlalchemy as sa
from pydantic import AfterValidator, BaseModel, PlainSerializer, PlainValidator

from protean import Aggregate, DatabaseModel, ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import Custom, String, field
from protean.fields import ValueObject as ValueObjectField
from tests.shared import provider_adapter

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


class Casket[T]:
    """A generic type with no JSON form."""


class Locket[T]:
    """A generic type that writes its own items."""

    def to_dict(self) -> dict[str, str]:
        return {"item": "wax"}


class WaxLabel(TypedDict):
    wax: Wax


WaxType = NewType("WaxType", Wax)
type WaxAlias = list[Wax]
type ItemsAlias[T] = list[T]
type WaxTree = dict[str, WaxTree | Wax]
type DateTree = dict[str, DateTree | date]


def _as_given(value: Any) -> Any:
    return value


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
@pytest.mark.parametrize(
    "custom_type",
    [
        list[Wax],
        dict[str, Wax],
        Wax | None,
        Annotated[Wax, AfterValidator(lambda wax: wax)],
        Annotated[Wax, PlainSerializer(lambda wax: "wax", return_type=str)],
        list[Annotated[Wax, PlainSerializer(lambda wax: "wax", return_type=str)]],
        Sequence[Wax],
        Mapping[str, Wax],
        defaultdict[str, Wax],
        WaxType,
        WaxAlias,
        ItemsAlias[Wax],
        WaxTree,
    ],
    ids=[
        "list",
        "dict",
        "optional",
        "validated",
        "serialized",
        "serialized-list",
        "sequence",
        "mapping",
        "defaultdict",
        "new-type",
        "alias",
        "generic-alias",
        "recursive-alias",
    ],
)
def test_a_class_with_no_json_form_is_refused_inside_another_type(
    test_domain, custom_type
):
    class Stamp(ValueObject):
        marks = Custom(custom_type, validators=[PlainValidator(_as_given)])

    class Parchment(Aggregate):
        stamp = ValueObjectField(Stamp, unique=True)

    test_domain.register(Stamp)
    test_domain.register(Parchment)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert "its field `marks` holds `Wax`" in str(exc.value)


@pytest.mark.sqlite
@pytest.mark.parametrize(
    ("custom_type", "class_name"),
    [
        (Casket[int], "Casket"),
        (Casket[int] | None, "Casket"),
        (list[Casket[int]], "Casket"),
        (deque[int], "deque"),
    ],
    ids=["generic", "optional-generic", "generic-list", "deque"],
)
def test_a_class_with_type_arguments_and_no_json_form_is_refused(
    test_domain, custom_type, class_name
):
    class Stamp(ValueObject):
        mark = Custom(custom_type, validators=[PlainValidator(_as_given)])

    class Parchment(Aggregate):
        stamp = ValueObjectField(Stamp, unique=True)

    test_domain.register(Stamp)
    test_domain.register(Parchment)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert f"its field `mark` holds `{class_name}`" in str(exc.value)


@pytest.mark.sqlite
def test_a_class_with_no_json_form_in_a_typed_dict_fails_the_save(test_domain):
    class Stamp(ValueObject):
        label = Custom(WaxLabel, validators=[PlainValidator(_as_given)])

    class Parchment(Aggregate):
        stamp = ValueObjectField(Stamp, unique=True)

    test_domain.register(Stamp)
    test_domain.register(Parchment)
    test_domain.init(traverse=False)
    repo = test_domain.repository_for(Parchment)
    repo._dao
    provider = provider_adapter(test_domain, "default")
    provider._metadata.create_all(provider._engine)

    with pytest.raises(TypeError):
        repo.add(Parchment(stamp=Stamp(label={"wax": Wax()})))


@pytest.mark.sqlite
@pytest.mark.parametrize(
    "annotation",
    [list[Seal], list[Seal] | None, dict[str, Seal]],
    ids=["list", "optional-list", "dict"],
)
def test_a_class_with_no_json_form_is_refused_in_a_collection_of_value_objects(
    test_domain, annotation
):
    class Bundle(ValueObject):
        seals: annotation

    class Parchment(Aggregate):
        bundle: Bundle = field(unique=True)

    for element_cls in (Seal, Bundle, Parchment):
        test_domain.register(element_cls)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert "its field `seals.mark` holds `Wax`" in str(exc.value)


class Postage(BaseModel):
    paid_on: date
    price: Decimal


@pytest.mark.sqlite
@pytest.mark.parametrize(
    "custom_type",
    [
        Any,
        list[date],
        Postage,
        Sequence,
        Sequence[int],
        Hashable,
        Locket[Wax],
        DateTree,
    ],
    ids=[
        "any",
        "dates",
        "pydantic",
        "bare-sequence",
        "sequence",
        "hashable",
        "generic-with-to-dict",
        "recursive-alias",
    ],
)
def test_a_type_with_a_json_form_is_accepted_at_init(test_domain, custom_type):
    class Stamp(ValueObject):
        mark = Custom(custom_type, validators=[PlainValidator(_as_given)])

    class Parchment(Aggregate):
        stamp = ValueObjectField(Stamp, unique=True)

    test_domain.register(Stamp)
    test_domain.register(Parchment)

    test_domain.init(traverse=False)

    test_domain.repository_for(Parchment)._dao
    provider = provider_adapter(test_domain, "default")
    provider._metadata.create_all(provider._engine)
    columns = sa.inspect(provider._engine).get_columns("parchment")
    assert "stamp_digest" in {column["name"] for column in columns}


@pytest.mark.sqlite
def test_the_same_value_object_is_accepted_when_the_field_is_not_unique(test_domain):
    for element_cls in (Seal, Envelope, OpenLetter):
        test_domain.register(element_cls)

    test_domain.init(traverse=False)

    assert OpenLetter(envelope=Envelope(seal=Seal(mark=Wax()))).envelope is not None
