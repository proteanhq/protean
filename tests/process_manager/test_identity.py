"""A process manager has no added ``id`` field in either declaration form, and a
started instance compares equal by its correlation value."""

import operator

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.process_manager import BaseProcessManager
from protean.exceptions import ConfigurationError
from protean.fields import Identifier, String
from protean.utils.mixins import handle
from protean.utils.reflection import declared_fields


class Order(BaseAggregate):
    name = String()


class Placed(BaseEvent):
    order_id = Identifier(required=True)


class WithBase(BaseProcessManager):
    order_id = Identifier()
    state = String(default="new")

    @handle(Placed, start=True, correlate="order_id")
    def on_placed(self, event: Placed) -> None: ...


class DecoratorOnly:
    order_id = Identifier()
    state = String(default="new")

    @handle(Placed, start=True, correlate="order_id")
    def on_placed(self, event: Placed) -> None: ...


@pytest.fixture
def pm_classes(test_domain):
    test_domain.register(Order)
    test_domain.register(Placed, part_of=Order)
    with_base = test_domain.register(WithBase, aggregates=[Order])
    decorator_only = test_domain.process_manager(aggregates=[Order])(DecoratorOnly)
    test_domain.init(traverse=False)
    return [with_base, decorator_only]


class TestDeclaredFields:
    def test_both_forms_declare_only_their_own_fields(self, pm_classes):
        assert len(pm_classes) == 2
        for cls in pm_classes:
            assert sorted(declared_fields(cls)) == ["order_id", "state"]

    def test_decorator_form_instance_has_no_id_attribute(self, pm_classes):
        pm = pm_classes[1]._load_or_create("o-1", is_start=True)

        assert getattr(pm, "id", None) is None

    def test_auto_add_id_field_is_not_an_option(self, test_domain):
        with pytest.raises(ConfigurationError) as exc:

            @test_domain.process_manager(aggregates=[Order], auto_add_id_field=True)
            class WithOption:
                order_id = Identifier()

        assert "auto_add_id_field" in str(exc.value)


class TestStartedInstanceEquality:
    def test_started_instances_compare_by_correlation_value(self, pm_classes):
        assert len(pm_classes) == 2
        for cls in pm_classes:
            a = cls._load_or_create("o-1", is_start=True)
            b = cls._load_or_create("o-1", is_start=True)
            c = cls._load_or_create("o-2", is_start=True)

            assert operator.eq(a, a)
            assert a == b
            assert hash(a) == hash(b)
            assert a != c
