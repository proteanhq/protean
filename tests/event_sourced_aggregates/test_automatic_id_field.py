import datetime

from protean import Aggregate
from protean.fields import auto, field
from protean.fields.resolved import ResolvedField
from protean.utils import _utcnow_func
from protean.utils.reflection import declared_fields, fields, id_field


class User(Aggregate):
    name: str | None = None
    age: int | None = None


class Order(Aggregate):
    order_id: str = auto(identifier=True)
    placed_at: datetime.datetime | None = None


class TimeStamped(Aggregate, event_sourced=True, auto_add_id_field=False):
    created_at: datetime.datetime = field(default_factory=_utcnow_func)
    updated_at: datetime.datetime = field(default_factory=_utcnow_func)


def test_auto_id_field_generation():
    assert "id" in fields(User)

    field_obj = fields(User)["id"]
    assert isinstance(field_obj, ResolvedField)
    assert field_obj.identifier is True

    assert id_field(User) == field_obj


def test_no_auto_id_field_generation_when_an_identifier_is_provided():
    assert "id" not in fields(Order)

    field_obj = id_field(Order)
    assert field_obj.field_name == "order_id"


def test_that_an_aggregate_can_opt_to_have_no_id_field_by_default(test_domain):
    test_domain.register(TimeStamped)

    assert "id" not in declared_fields(TimeStamped)
