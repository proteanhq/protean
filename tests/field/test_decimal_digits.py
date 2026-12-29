"""``precision`` and ``scale`` of a ``Decimal`` are declared together or not at all."""

import decimal
from typing import Annotated, Any, NewType

import pytest

from protean import Aggregate, Command, Domain, Entity, Event, Projection, ValueObject
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import Custom, Decimal, FieldSpec, List, field
from protean.ir.builder import IRBuilder
from protean.utils.reflection import declared_fields

from . import decimal_declared_late

type Precise = Annotated[decimal.Decimal, field(precision=19)]
type Scaled = Annotated[decimal.Decimal, field(scale=4)]
type PreciseAndScaled = Annotated[Precise, field(scale=4)]
type Unsized = Annotated[decimal.Decimal, field(min_value=0)]
type Amount = decimal.Decimal
type Tree = dict[str, Tree]

Price = NewType("Price", decimal.Decimal)

ELEMENTS = [Aggregate, Entity, ValueObject, Projection, Command, Event]
ONE_ARGUMENT = pytest.mark.parametrize(
    ("declared", "missing"),
    [({"precision": 19}, "scale"), ({"scale": 0}, "precision")],
    ids=["precision-only", "scale-only"],
)
ONE_ARGUMENT_TYPE = pytest.mark.parametrize(
    ("item", "missing"),
    [(Precise, "scale"), (Scaled, "precision")],
    ids=["precision-only", "scale-only"],
)


def _declare(
    base: type, annotations: dict[str, Any] | None = None, **values: Any
) -> type:
    """Create a class ``Product`` of ``base`` with the given annotations and values."""
    annotations = dict(annotations or {})
    if base is Projection:
        annotations["id"] = str
        values["id"] = field(identifier=True, max_length=255)
    namespace = {"__module__": __name__, "__annotations__": annotations, **values}
    return type("Product", (base,), namespace)


def _assert_names(exc: pytest.ExceptionInfo, owner: str, name: str, missing: str):
    message = str(exc.value)
    assert f"Field `{name}` of `{owner}`" in message
    assert f"and no `{missing}`" in message


class TestOneArgument:
    @pytest.mark.parametrize("base", ELEMENTS)
    @ONE_ARGUMENT
    def test_field_raises_on_every_element(self, base, declared, missing):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare(base, {"price": decimal.Decimal}, price=field(**declared))

        _assert_names(exc, "Product", "price", missing)

    @pytest.mark.parametrize("base", ELEMENTS)
    @ONE_ARGUMENT
    def test_the_field_function_raises_on_every_element(self, base, declared, missing):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare(base, price=Decimal(**declared))

        _assert_names(exc, "Product", "price", missing)

    @ONE_ARGUMENT
    def test_an_optional_field_raises(self, declared, missing):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare(
                Aggregate,
                {"price": decimal.Decimal | None},
                price=field(default=None, **declared),
            )

        _assert_names(exc, "Product", "price", missing)

    @pytest.mark.parametrize("builder", [FieldSpec, Custom])
    @pytest.mark.parametrize(
        "python_type",
        [
            decimal.Decimal,
            decimal.Decimal | None,
            Price,
            Annotated[decimal.Decimal, "exact"],
            Amount,
        ],
        ids=["decimal", "or-none", "new-type", "annotated", "alias"],
    )
    @ONE_ARGUMENT
    def test_a_builder_that_takes_the_type_raises(
        self, builder, python_type, declared, missing
    ):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare(Aggregate, price=builder(python_type, **declared))

        _assert_names(exc, "Product", "price", missing)

    @ONE_ARGUMENT_TYPE
    def test_a_field_of_a_shared_type_raises(self, item, missing):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare(Aggregate, {"price": item})

        _assert_names(exc, "Product", "price", missing)

    @pytest.mark.parametrize(
        "collection",
        [lambda x: list[x], lambda x: set[x], lambda x: dict[str, x]],
        ids=["list", "set", "dict"],
    )
    @ONE_ARGUMENT_TYPE
    def test_a_collection_item_of_a_shared_type_raises(self, collection, item, missing):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare(Aggregate, {"prices": collection(item)})

        _assert_names(exc, "Product", "prices", missing)

    @pytest.mark.parametrize("nested", [False, True], ids=["list", "nested-list"])
    @ONE_ARGUMENT
    def test_a_content_type_raises(self, nested, declared, missing):
        content_type = Decimal(**declared)
        if nested:
            content_type = List(content_type=content_type)

        with pytest.raises(IncorrectUsageError) as exc:
            _declare(Aggregate, prices=List(content_type=content_type))

        _assert_names(exc, "Product", "prices", missing)

    @pytest.mark.no_test_domain
    def test_a_type_that_resolves_at_domain_init_raises_there(self):
        domain = Domain(name="Late")
        try:
            domain.register(decimal_declared_late.LatePrice)
            with pytest.raises(IncorrectUsageError) as exc:
                domain.init(traverse=False)
        finally:
            domain.close()

        _assert_names(exc, "LatePrice", "amount", "scale")

    def test_another_type_keeps_its_own_message(self):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare(Aggregate, {"name": str}, name=field(precision=19))

        assert "`precision` fits only" in str(exc.value)


class TestTypesThatTakeNeither:
    """A union of several types, or a collection, that holds ``Decimal``."""

    @pytest.mark.parametrize("builder", [FieldSpec, Custom])
    @pytest.mark.parametrize(
        ("python_type", "shown"),
        [
            (decimal.Decimal | int, "decimal.Decimal | int"),
            (int | decimal.Decimal | None, "int | decimal.Decimal | None"),
            # Python before 3.14 prints this union as ``Union[str, Annotated[...]]``.
            (
                str | Annotated[decimal.Decimal, "exact"],
                "Annotated[decimal.Decimal, 'exact']",
            ),
        ],
        ids=["decimal-first", "decimal-last", "annotated-arm"],
    )
    @pytest.mark.parametrize(
        ("declared", "named"),
        [
            ({"precision": 5}, "precision"),
            ({"scale": 2}, "scale"),
            ({"precision": 5, "scale": 2}, "precision"),
        ],
        ids=["precision-only", "scale-only", "both"],
    )
    def test_a_union_of_several_types_raises(
        self, builder, python_type, shown, declared, named
    ):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare(Aggregate, price=builder(python_type, **declared))

        message = str(exc.value)
        assert message.startswith(
            f"Field `price` of `Product` declares `{named}`, and its type is `"
        )
        assert shown in message
        assert message.endswith(
            "`precision` and `scale` fit only `Decimal`, alone or with `| None`. "
            "A field that holds several types takes neither."
        )

    @pytest.mark.parametrize(
        "build",
        [
            lambda **digits: List(content_type=decimal.Decimal, **digits),
            lambda **digits: List(content_type=Decimal(), **digits),
            lambda **digits: List(content_type=List(content_type=Decimal()), **digits),
            lambda **digits: FieldSpec(list[decimal.Decimal], **digits),
            lambda **digits: FieldSpec(dict[str, Price] | None, **digits),
        ],
        ids=[
            "list-of-type",
            "list-of-field",
            "nested-list",
            "spec",
            "dict-of-new-type",
        ],
    )
    @pytest.mark.parametrize(
        "declared",
        [{"precision": 5}, {"scale": 2}, {"precision": 5, "scale": 2}],
        ids=["precision-only", "scale-only", "both"],
    )
    def test_a_collection_raises(self, build, declared):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare(Aggregate, prices=build(**declared))

        message = str(exc.value)
        assert f"Field `prices` of `Product` declares `{next(iter(declared))}`" in (
            message
        )
        assert message.endswith(
            "To limit each item, use a shared type such as `type Price = "
            "Annotated[Decimal, field(precision=19, scale=4)]` as the item type."
        )


class TestAcceptedDeclarations:
    def test_the_field_adds_the_argument_its_shared_type_leaves_out(self):
        product = _declare(Aggregate, {"price": Precise}, price=field(scale=4))

        price = declared_fields(product)["price"]
        assert (price.precision, price.scale) == (19, 4)

    @pytest.mark.no_test_domain
    def test_the_ir_builds_for_a_combined_declaration(self):
        domain = Domain(name="Combined")
        try:
            domain.register(
                _declare(Aggregate, {"price": Precise}, price=field(scale=4))
            )
            domain.init(traverse=False)
            ir = IRBuilder(domain).build()
        finally:
            domain.close()

        (cluster,) = ir["clusters"].values()
        assert cluster["aggregate"]["fields"]["price"]["scale"] == 4

    def test_nested_shared_types_that_set_one_argument_each_build(self):
        product = _declare(Aggregate, {"price": PreciseAndScaled})

        price = declared_fields(product)["price"]
        assert (price.precision, price.scale) == (19, 4)

    def test_a_scale_of_zero_counts_as_declared(self):
        product = _declare(
            Aggregate, {"price": decimal.Decimal}, price=field(precision=19, scale=0)
        )

        price = declared_fields(product)["price"]
        assert (price.precision, price.scale) == (19, 0)

    @pytest.mark.parametrize("builder", [FieldSpec, Custom])
    def test_a_type_that_accepts_none_keeps_both_numbers(self, builder):
        product = _declare(
            Aggregate,
            price=builder(decimal.Decimal | None, precision=5, scale=2),
        )

        price = declared_fields(product)["price"]
        assert (price.precision, price.scale) == (5, 2)
        with pytest.raises(ValidationError) as exc:
            product(price=decimal.Decimal("1.234"))
        assert list(exc.value.messages) == ["price"]

    @pytest.mark.parametrize(
        "python_type",
        [Price, Annotated[decimal.Decimal, "exact"], Amount],
        ids=["new-type", "annotated", "alias"],
    )
    def test_a_named_or_annotated_decimal_keeps_both_numbers(self, python_type):
        product = _declare(Aggregate, price=Custom(python_type, precision=5, scale=2))

        price = declared_fields(product)["price"]
        assert (price.precision, price.scale) == (5, 2)
        with pytest.raises(ValidationError) as exc:
            product(price=decimal.Decimal("1.234"))
        assert list(exc.value.messages) == ["price"]

    @pytest.mark.parametrize(
        "python_type", [int, list[int], Tree], ids=["int", "list", "recursive"]
    )
    def test_a_type_with_no_decimal_in_it_builds(self, python_type):
        product = _declare(Aggregate, price=Custom(python_type, precision=5))

        assert "price" in declared_fields(product)

    def test_a_shared_item_type_limits_each_item(self):
        product = _declare(Aggregate, {"prices": list[PreciseAndScaled]})

        with pytest.raises(ValidationError) as exc:
            product(prices=["1.23456"])
        assert list(exc.value.messages) == ["prices"]

    @pytest.mark.parametrize("base", ELEMENTS)
    def test_neither_argument_builds_on_every_element(self, base):
        product = _declare(
            base,
            {
                "price": decimal.Decimal,
                "prices": list[decimal.Decimal],
                "floors": list[Unsized],
            },
        )

        price = declared_fields(product)["price"]
        assert (price.precision, price.scale) == (None, None)
        assert {"prices", "floors"} <= set(declared_fields(product))
