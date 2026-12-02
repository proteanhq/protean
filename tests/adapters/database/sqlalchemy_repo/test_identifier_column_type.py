"""The column type of an identifier whose type the domain cannot resolve, and
of a link whose target is still a class name."""

from enum import Enum

import pytest
from sqlalchemy import types as sa_types
from sqlalchemy.dialects import postgresql

from protean.adapters.database.sqlalchemy import (
    GUID,
    _identifier_column_type,
    _identity_type_column,
    _IntegerIdentity,
    _link_column_type,
)
from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.domain import Domain
from protean.exceptions import ConfigurationError
from protean.fields import Auto, Integer, Reference, String
from protean.utils.reflection import attributes, fields

pytestmark = pytest.mark.no_test_domain

DOMAIN_COLUMNS = {"string": sa_types.String, "integer": _IntegerIdentity, "uuid": GUID}


class Code(Enum):
    LETTER = "a"
    NUMBER = 1


class Badge(BaseAggregate):
    code: String(identifier=True, choices=Code)


class Loan(BaseEntity):
    borrower = Reference("Borrower")


def test_an_identifier_with_choices_of_mixed_types_gets_a_string_column():
    assert _identifier_column_type(fields(Badge)["code"]) is sa_types.String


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


def test_an_integer_identifier_and_a_link_to_an_increment_bind_a_string_as_int():
    # PostgreSQL has no ``integer = character varying`` operator, so a value
    # that arrives as a string has to bind as an integer.
    domain = Domain(name="Binding")

    @domain.aggregate
    class Invoice(BaseAggregate):
        number: Integer(identifier=True)

    @domain.aggregate
    class Counter(BaseAggregate):
        seq: Auto(identifier=True, increment=True)

    @domain.aggregate
    class Tally(BaseAggregate):
        counter: Reference("Counter")

    domain.init(traverse=False)
    dialect = postgresql.dialect()
    with domain.domain_context():
        column_types = [
            _identifier_column_type(fields(Invoice)["number"])(),
            _link_column_type(attributes(Tally)["counter_seq"])(),
        ]

    for column_type in column_types:
        bind = column_type.bind_processor(dialect)
        assert bind is not None
        assert bind("7") == 7
