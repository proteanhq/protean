"""What ``process_target`` returns for a ``UUID`` target in a SQLAlchemy lookup."""

from collections import namedtuple
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Column, ForeignKey, Integer, String, Uuid
from sqlalchemy.orm import DeclarativeBase, aliased, relationship

from protean.adapters.database.sqlalchemy import GUID, Exact, IContains, In

pytestmark = pytest.mark.no_test_domain


class Base(DeclarativeBase):
    pass


class Row(Base):
    __tablename__ = "row"

    id = Column(GUID(), primary_key=True)
    batch = Column(String(36))
    native = Column(Uuid())
    count = Column(Integer)
    parent_id = Column(GUID(), ForeignKey("row.id"))
    parent = relationship("Row", remote_side=[id])


def _is_the_uuid(result, value):
    return isinstance(result, UUID) and result == value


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


def test_a_namedtuple_target_binds_as_a_tuple_of_strings():
    Pair = namedtuple("Pair", ["first", "second"])
    value = uuid4()

    target = In("batch", Pair(value, "plain"), database_model_cls=Row).process_target()

    assert target == (str(value), "plain")


def test_icontains_wraps_the_string_of_a_uuid_target():
    value = uuid4()

    target = IContains("batch", value, database_model_cls=Row).process_target()

    assert target == f"%{value}%"


def test_a_uuid_target_on_a_guid_column_stays_a_uuid():
    value = uuid4()

    result = Exact("id", value, database_model_cls=Row).process_target()

    assert _is_the_uuid(result, value)


def test_uuid_items_on_a_guid_column_stay_uuids():
    value = uuid4()

    result = In("id", [value], database_model_cls=Row).process_target()

    assert len(result) == 1
    assert _is_the_uuid(result[0], value)


def test_an_aliased_model_reads_the_guid_column_type():
    value = uuid4()

    result = Exact("id", value, database_model_cls=aliased(Row)).process_target()

    assert _is_the_uuid(result, value)


def test_a_uuid_target_on_a_native_uuid_column_stays_a_uuid():
    value = uuid4()

    result = Exact("native", value, database_model_cls=Row).process_target()

    assert _is_the_uuid(result, value)


def test_a_uuid_target_on_an_integer_column_stays_a_uuid():
    value = uuid4()

    result = Exact("count", value, database_model_cls=Row).process_target()

    assert _is_the_uuid(result, value)


def test_a_target_on_a_relationship_attribute_passes_through():
    assert Exact("parent", None, database_model_cls=Row).process_target() is None
