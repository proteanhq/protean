from enum import Enum
from uuid import UUID

import pytest
from sqlalchemy import types as sa_types
from sqlalchemy.dialects import postgresql

from protean import Aggregate, Entity
from protean.adapters.database.sqlalchemy import (
    GUID,
    _identifier_column_type,
    _identity_type_column,
    _IntegerIdentity,
    _link_column_type,
)
from protean.domain import Domain
from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.fields import field
from protean.fields.association import _Reference
from protean.utils.reflection import attributes, fields

pytestmark = pytest.mark.no_test_domain

DOMAIN_COLUMNS = {"string": sa_types.String, "integer": _IntegerIdentity, "uuid": GUID}


class Code(Enum):
    LETTER = "a"
    NUMBER = 1


class Loan(Entity):
    borrower = _Reference("Borrower")


class Invoice(Aggregate):
    number: int = field(identifier=True)


class Counter(Aggregate):
    seq: int = field(identifier=True)
    tallies: list["Tally"] = field(via="counter_seq", default_factory=list)


class Tally(Entity, part_of=Counter):
    total: int | None = None


def test_an_identifier_with_choices_of_mixed_types_raises():
    with pytest.raises(IncorrectUsageError) as exc:

        class Badge(Aggregate):
            code: str = field(
                identifier=True,
                max_length=20,
                choices=[member.value for member in Code],
            )

    assert "`code`" in str(exc.value)
    assert "choice 1," in str(exc.value)


@pytest.mark.parametrize("identity_type", DOMAIN_COLUMNS)
def test_a_link_to_an_unresolved_class_takes_the_domain_identity_type(identity_type):
    domain = Domain(name="Links", config={"identity_type": identity_type})
    link = attributes(Loan)["borrower_id"]
    assert isinstance(link.reference.to_cls, str)

    with domain.domain_context():
        assert _link_column_type(link) is DOMAIN_COLUMNS[identity_type]


def test_an_unknown_identity_type_is_refused():
    with pytest.raises(ConfigurationError, match="Unknown Identity Type bigint"):
        _identity_type_column("bigint")


def test_an_integer_identifier_and_a_link_to_one_bind_a_string_as_int():
    # PostgreSQL has no ``integer = character varying`` operator, so a value
    # that arrives as a string has to bind as an integer.
    domain = Domain(name="Binding")
    dialect = postgresql.dialect()
    try:
        for element in (Invoice, Counter, Tally):
            domain.register(element)

        domain.init(traverse=False)
        with domain.domain_context():
            column_types = [
                _identifier_column_type(fields(Invoice)["number"])(),
                _link_column_type(attributes(Tally)["counter_seq"])(),
            ]
    finally:
        domain.close()

    for column_type in column_types:
        bind = column_type.bind_processor(dialect)
        assert bind is not None
        assert bind("7") == 7


class TextKeyed(Aggregate):
    ref: str = field(identifier=True, max_length=20)


class NumberKeyed(Aggregate):
    ref: int = field(identifier=True)


class UUIDKeyed(Aggregate):
    ref: UUID = field(identifier=True)


@pytest.mark.parametrize(
    ("element", "column_type"),
    [(TextKeyed, sa_types.String), (NumberKeyed, _IntegerIdentity), (UUIDKeyed, GUID)],
)
def test_a_field_identifier_takes_the_column_of_its_annotation(element, column_type):
    domain = Domain(name="Columns", config={"identity_type": "string"})
    try:
        domain.register(element)
        domain.init(traverse=False)
        with domain.domain_context():
            assert _identifier_column_type(fields(element)["ref"]) is column_type
    finally:
        domain.close()
