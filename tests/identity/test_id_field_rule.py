from typing import ClassVar

import pytest

from protean import Aggregate, Command, Entity, Event, Projection, ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import FieldSpec, field
from protean.utils.reflection import _FIELDS, id_field


class Address(ValueObject):
    street: str = field()


def _message(owner: str) -> str:
    return (
        f"`{owner}` declares a field named `id` that is not its identifier. "
        "On an aggregate, an entity or a projection, `id` is the identifier. "
        "Mark `id` with `identifier=True`, or rename the field."
    )


class TestAnIdWithNoRole:
    @pytest.mark.parametrize("base", [Aggregate, Entity])
    def test_an_id_with_no_role_raises(self, base):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(base):
                id: str = field(max_length=20)

        assert str(exc.value) == _message("Order")

    @pytest.mark.parametrize("base", [Aggregate, Entity])
    def test_a_bare_id_annotation_raises(self, base):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(base):
                id: str

        assert str(exc.value) == _message("Order")

    @pytest.mark.parametrize("base", [Aggregate, Entity])
    def test_an_id_declared_with_a_field_spec_raises(self, base):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(base):
                id = FieldSpec(str, max_length=20)

        assert str(exc.value) == _message("Order")

    @pytest.mark.parametrize("base", [Aggregate, Entity, Projection])
    def test_an_id_declared_with_a_descriptor_field_raises(self, base):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(base):
                id: Address | None = None

        assert str(exc.value) == _message("Order")

    def test_an_id_annotated_with_an_identifier_spec_and_no_flag_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(Aggregate):
                id: FieldSpec(str, field_kind="identifier")

        assert str(exc.value) == _message("Order")

    @pytest.mark.parametrize("base", [Aggregate, Entity])
    def test_auto_add_id_field_false_still_raises(self, base):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(base, auto_add_id_field=False):
                id: str = field()

        assert str(exc.value) == _message("Order")

    @pytest.mark.parametrize("base", [Aggregate, Entity])
    def test_an_id_beside_another_identifier_raises(self, base):
        with pytest.raises(IncorrectUsageError) as exc:

            class Book(base):
                isbn: str = field(identifier=True, max_length=13)
                id: str = field(max_length=20)

        assert str(exc.value) == _message("Book")

    def test_an_id_on_a_projection_with_another_identifier_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Summary(Projection):
                ref: str = field(identifier=True, max_length=50)
                id: str = field()

        assert str(exc.value) == _message("Summary")

    @pytest.mark.parametrize("base", [Aggregate, Projection])
    def test_an_abstract_class_with_an_id_with_no_role_raises(self, base):
        with pytest.raises(IncorrectUsageError) as exc:

            class Base(base, abstract=True):
                id: str = field()

        assert str(exc.value) == _message("Base")

    def test_an_abstract_projection_with_an_id_marked_as_the_identifier_builds(self):
        class Base(Projection, abstract=True):
            id: str = field(identifier=True, max_length=50)

        assert getattr(Base, _FIELDS)["id"].identifier is True

    def test_a_class_var_named_id_builds(self, test_domain):
        class Order(Aggregate):
            id: ClassVar[str] = "order"
            name: str

        test_domain.register(Order)

        assert Order.id == "order"
        assert "id" not in getattr(Order, _FIELDS)

    def test_an_id_marked_as_the_identifier_keeps_its_options(self, test_domain):
        class Order(Aggregate):
            id: str = field(identifier=True, max_length=36)

        test_domain.register(Order)

        assert id_field(Order).field_name == "id"
        assert getattr(Order, _FIELDS)["id"].max_length == 36

    def test_a_subclass_of_an_aggregate_with_the_added_id_builds(self, test_domain):
        class Order(Aggregate):
            name: str

        class RushOrder(Order):
            pass

        test_domain.register(RushOrder)

        assert id_field(RushOrder).field_name == "id"


class TestMessagesAreExempt:
    @pytest.mark.parametrize("base", [Command, Event])
    def test_an_id_with_no_role_builds(self, test_domain, base):
        class Order(Aggregate):
            name: str

        class OrderTouched(base, part_of=Order):
            id: str = field()

        test_domain.register(Order)
        test_domain.register(OrderTouched)
        test_domain.init(traverse=False)

        assert OrderTouched(id="o-1").id == "o-1"
