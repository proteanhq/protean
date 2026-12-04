"""A ``UUID`` lookup on a custom model's native UUID column and string column."""

from uuid import uuid4

import pytest
from sqlalchemy import Column, Integer, String, Uuid, create_engine
from sqlalchemy.orm import DeclarativeBase, Session

from protean.adapters.database.sqlalchemy import Exact, IContains, In

pytestmark = [pytest.mark.sqlite, pytest.mark.no_test_domain]


class Base(DeclarativeBase):
    pass


class Row(Base):
    __tablename__ = "row"

    pk = Column(Integer, primary_key=True)
    native = Column(Uuid())
    text = Column(String(36))


@pytest.fixture
def saved():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    value = uuid4()
    with Session(engine) as session:
        session.add(Row(pk=1, native=value, text=str(value)))
        session.add(Row(pk=2, native=uuid4(), text=str(uuid4())))
        session.commit()
        yield session, value


def _pks(session, lookup):
    return {row.pk for row in session.query(Row).filter(lookup.as_expression())}


def test_exact_with_a_uuid_finds_the_row(saved):
    session, value = saved

    assert _pks(session, Exact("native", value, database_model_cls=Row)) == {1}


def test_in_with_a_uuid_finds_the_row(saved):
    session, value = saved

    assert _pks(session, In("native", [value], database_model_cls=Row)) == {1}


def test_icontains_with_a_uuid_on_a_string_column_finds_the_row(saved):
    session, value = saved

    assert _pks(session, IContains("text", value, database_model_cls=Row)) == {1}


def test_in_with_a_uuid_and_none_on_a_string_column_finds_the_row(saved):
    session, value = saved

    assert _pks(session, In("text", [value, None], database_model_cls=Row)) == {1}
