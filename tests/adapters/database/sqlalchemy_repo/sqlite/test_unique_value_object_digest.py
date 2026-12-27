"""SQLite stores a unique digest for each unique value object field."""

import pytest
import sqlalchemy as sa

from protean import DatabaseModel
from protean.exceptions import IncorrectUsageError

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
