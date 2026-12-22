from typing import Annotated, ClassVar

import pytest

from protean import Aggregate, Command, Entity, Event, Projection, ValueObject
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import Identifier, String, field
from protean.fields import ValueObject as ValueObjectField
from protean.utils.reflection import _FIELDS, id_field


class Address(ValueObject):
    street: str = field()


def _message(owner: str) -> str:
    return (
        f"`{owner}` declares a field named `id` that is not its identifier. "
        "On an aggregate, an entity or a projection, `id` is the identifier. "
        "Mark `id` with `identifier=True`, or rename the field."
    )


class TestSubclassPath:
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
    def test_an_id_declared_with_a_field_class_raises(self, base):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(base):
                id = String(max_length=20)

        assert str(exc.value) == _message("Order")

    @pytest.mark.parametrize("base", [Aggregate, Entity, Projection])
    def test_an_id_declared_with_a_descriptor_field_raises(self, base):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(base):
                id = ValueObjectField(Address)

        assert str(exc.value) == _message("Order")

    def test_an_id_annotated_with_identifier_and_no_flag_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(Aggregate):
                id: Identifier()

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


class TestDecoratorPath:
    @pytest.mark.parametrize("kind", ["aggregate", "entity"])
    def test_an_id_with_no_role_raises(self, test_domain, kind):
        decorator = getattr(test_domain, kind)
        options = {"part_of": "Basket"} if kind == "entity" else {}

        with pytest.raises(IncorrectUsageError) as exc:

            @decorator(**options)
            class Order:
                id: str = field(max_length=20)

        assert str(exc.value) == _message("Order")

    @pytest.mark.parametrize("kind", ["aggregate", "entity"])
    def test_a_bare_id_annotation_raises(self, test_domain, kind):
        decorator = getattr(test_domain, kind)
        options = {"part_of": "Basket"} if kind == "entity" else {}

        with pytest.raises(IncorrectUsageError) as exc:

            @decorator(**options)
            class Order:
                id: str

        assert str(exc.value) == _message("Order")

    @pytest.mark.parametrize("kind", ["aggregate", "entity"])
    def test_an_id_declared_with_a_field_class_raises(self, test_domain, kind):
        decorator = getattr(test_domain, kind)
        options = {"part_of": "Basket"} if kind == "entity" else {}

        with pytest.raises(IncorrectUsageError) as exc:

            @decorator(**options)
            class Order:
                id = String(max_length=20)

        assert str(exc.value) == _message("Order")

    @pytest.mark.parametrize("kind", ["aggregate", "entity", "projection"])
    def test_an_id_declared_with_a_descriptor_field_raises(self, test_domain, kind):
        decorator = getattr(test_domain, kind)
        options = {"part_of": "Basket"} if kind == "entity" else {}

        with pytest.raises(IncorrectUsageError) as exc:

            @decorator(**options)
            class Order:
                id = ValueObjectField(Address)

        assert str(exc.value) == _message("Order")

    def test_an_id_annotated_with_identifier_and_no_flag_raises(self, test_domain):
        with pytest.raises(IncorrectUsageError) as exc:

            @test_domain.aggregate
            class Order:
                id: Identifier()

        assert str(exc.value) == _message("Order")

    @pytest.mark.parametrize("kind", ["aggregate", "entity"])
    def test_auto_add_id_field_false_still_raises(self, test_domain, kind):
        decorator = getattr(test_domain, kind)
        options = {"part_of": "Basket"} if kind == "entity" else {}

        with pytest.raises(IncorrectUsageError) as exc:

            @decorator(auto_add_id_field=False, **options)
            class Order:
                id: str = field()

        assert str(exc.value) == _message("Order")

    @pytest.mark.parametrize("kind", ["aggregate", "entity"])
    def test_an_id_beside_another_identifier_raises(self, test_domain, kind):
        decorator = getattr(test_domain, kind)
        options = {"part_of": "Basket"} if kind == "entity" else {}

        with pytest.raises(IncorrectUsageError) as exc:

            @decorator(**options)
            class Book:
                isbn: str = field(identifier=True, max_length=13)
                id: str = field(max_length=20)

        assert str(exc.value) == _message("Book")

    def test_an_id_on_a_projection_with_another_identifier_raises(self, test_domain):
        with pytest.raises(IncorrectUsageError) as exc:

            @test_domain.projection
            class Summary:
                ref: str = field(identifier=True, max_length=50)
                id: str = field()

        assert str(exc.value) == _message("Summary")

    def test_an_annotated_id_marked_as_the_identifier_gets_the_annotated_error(
        self, test_domain
    ):
        with pytest.raises(IncorrectUsageError) as exc:

            @test_domain.aggregate
            class Order:
                id: Annotated[str, field(identifier=True)]

        assert "holds a `field()` call in `Annotated[...]`" in str(exc.value)

    def test_an_id_marked_as_the_identifier_keeps_its_options(self, test_domain):
        @test_domain.aggregate
        class Order:
            id: str = field(identifier=True, max_length=36)

        test_domain.init(traverse=False)

        assert id_field(Order).field_name == "id"
        assert getattr(Order, _FIELDS)["id"].max_length == 36
        with pytest.raises(ValidationError):
            Order(id="x" * 37)


class TestMessagesAreExempt:
    @pytest.mark.parametrize("base", [Command, Event])
    def test_an_id_with_no_role_builds(self, test_domain, base):
        class Order(Aggregate):
            name: str

        class OrderTouched(base):
            id: str = field()

        test_domain.register(Order)
        test_domain.register(OrderTouched, part_of=Order)
        test_domain.init(traverse=False)

        assert OrderTouched(id="o-1").id == "o-1"
