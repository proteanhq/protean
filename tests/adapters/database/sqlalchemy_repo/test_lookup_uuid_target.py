"""The value a SQLAlchemy lookup binds for a ``UUID`` target."""

from uuid import uuid4

import pytest
from sqlalchemy import Column, String
from sqlalchemy.orm import DeclarativeBase, aliased

from protean.adapters.database.sqlalchemy import GUID, Exact, In

pytestmark = pytest.mark.no_test_domain


class Base(DeclarativeBase):
    pass


class Row(Base):
    __tablename__ = "row"

    id = Column(GUID(), primary_key=True)
    batch = Column(String(36))


def test_a_uuid_target_on_a_string_column_binds_as_its_string():
    value = uuid4()

    assert Exact("batch", value, database_model_cls=Row).process_target() == str(value)


def test_uuid_items_in_a_list_target_bind_as_strings():
    value = uuid4()

    target = In("batch", [value, "plain", 7], database_model_cls=Row).process_target()

    assert target == [str(value), "plain", 7]


def test_a_tuple_target_stays_a_tuple():
    value = uuid4()

    target = In("batch", (value,), database_model_cls=Row).process_target()

    assert target == (str(value),)


def test_a_uuid_target_on_a_guid_column_stays_a_uuid():
    value = uuid4()

    assert Exact("id", value, database_model_cls=Row).process_target() is value


def test_uuid_items_on_a_guid_column_stay_uuids():
    value = uuid4()
    target = [value]

    assert In("id", target, database_model_cls=Row).process_target() is target


def test_an_aliased_model_reads_the_guid_column_type():
    value = uuid4()

    lookup = Exact("id", value, database_model_cls=aliased(Row))

    assert lookup.process_target() is value
