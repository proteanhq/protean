"""The rule keywords of ``field()`` and the check that each fits the annotated type."""

import decimal
import enum
from typing import Optional

import pytest

from protean import Aggregate, Domain, ValueObject
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import Integer, field
from protean.fields.resolved import ResolvedField
from protean.utils.reflection import id_field


class OrderStatus(str, enum.Enum):  # noqa: UP042 - the mixin form the rule must refuse
    DRAFT = "DRAFT"
    PLACED = "PLACED"


def _reject_x(value):
    if "x" in value:
        raise ValueError("no x allowed")


class Product(Aggregate):
    sku: str = field(
        max_length=20,
        min_length=3,
        unique=True,
        description="Stock code",
        renamed_from="code",
    )


class Plain(Aggregate):
    name: str = field()


class Tagged(Aggregate):
    name: str = field(validators=[_reject_x])


class Cart(Aggregate):
    count: int = field(min_value=1, max_value=5)


class Price(Aggregate):
    price: decimal.Decimal = field(precision=5, scale=2)


class LegacyWithDeprecatedCode(Aggregate):
    code: str = field(deprecated="0.20")


class Book(Aggregate):
    isbn: str = field(identifier=True, max_length=13)


class BookWithoutIdentifier(Aggregate):
    isbn: str = field(max_length=13)


class Invoice(Aggregate):
    code: str | None = field(max_length=5, pattern=r"[A-Z]+")
    amount: decimal.Decimal | None = field(greater_than=0)


class LegacyWithIntegerFactory(Aggregate):
    count = Integer(max_length=5)


class Flags(Aggregate):
    flag: bool = field(unique=True, description="A flag")


class Basket(Aggregate):
    count: int = field(min_value=1, less_than=10)


class Line(Aggregate):
    unit_price: decimal.Decimal = field(greater_than=0)
    count: int = field(less_than=10)


class ProfileWithUnsetSanitize(Aggregate):
    bio: str = field()


class ProfileWithSanitizeOff(Aggregate):
    bio: str = field(sanitize=False)


class ProfileWithSanitizeOn(Aggregate):
    bio: str = field(sanitize=True)


class Money(ValueObject):
    currency: str = field(max_length=3)


class ProductWithQuotedType(Aggregate):
    code: Optional["str"] = field(description="Code", default=None)


def _ready(domain, cls: type) -> type:
    """Register ``cls`` with ``domain`` so it can build objects."""
    domain.register(cls)
    domain.init(traverse=False)
    return cls


def _declare(name: str = "Product", **annotations_and_values) -> type:
    """Return an aggregate class built from ``{field: (annotation, value)}``."""
    namespace = {
        "__module__": __name__,
        "__annotations__": {k: v[0] for k, v in annotations_and_values.items()},
    }
    namespace.update({k: v[1] for k, v in annotations_and_values.items()})
    return type(name, (Aggregate,), namespace)


class TestKeywordsReachFieldSpec:
    def test_string_rules_map_to_the_spec_and_bound_the_value(self, test_domain):
        _ready(test_domain, Product)
        spec = Product.__protean_field_meta__["sku"]
        assert spec.max_length == 20
        assert spec.min_length == 3
        assert spec.unique is True
        assert spec.description == "Stock code"
        assert spec.renamed_from == ["code"]

        Product(sku="A" * 20)
        with pytest.raises(ValidationError) as exc:
            Product(sku="A" * 21)
        assert list(exc.value.messages) == ["sku"]

    def test_a_bare_field_call_builds_the_same_spec_as_before(self):
        spec = Plain.__protean_field_meta__["name"]
        assert spec.required is True
        assert spec.sanitize is None
        assert spec.unique is False
        assert spec.identifier is False
        assert spec.description == ""
        assert spec.validators == []
        assert spec.pattern is None
        assert spec.greater_than is None
        assert spec.less_than is None

    def test_validators_report_their_message_under_the_field(self, test_domain):
        _ready(test_domain, Tagged)
        with pytest.raises(ValidationError) as exc:
            Tagged(name="axe")
        assert exc.value.messages == {"name": ["no x allowed"]}
        assert Tagged(name="abc").name == "abc"

    def test_value_bounds_are_inclusive(self, test_domain):
        _ready(test_domain, Cart)
        assert Cart(count=1).count == 1
        assert Cart(count=5).count == 5
        for bad in (0, 6):
            with pytest.raises(ValidationError) as exc:
                Cart(count=bad)
            assert list(exc.value.messages) == ["count"]

    def test_precision_and_scale_bound_a_decimal(self, test_domain):
        _ready(test_domain, Price)
        assert Price(price=decimal.Decimal("123.45")).price == decimal.Decimal("123.45")
        with pytest.raises(ValidationError) as exc:
            Price(price=decimal.Decimal("1234.5"))
        assert list(exc.value.messages) == ["price"]

    def test_deprecated_reaches_the_spec(self):
        assert LegacyWithDeprecatedCode.__protean_field_meta__["code"].deprecated == {
            "since": "0.20"
        }

    @pytest.mark.parametrize("keyword", ["max_digits", "decimal_places"])
    def test_pydantic_digit_keywords_raise_type_error(self, keyword):
        with pytest.raises(TypeError):
            field(**{keyword: 2})

    def test_repr_lists_the_keywords_set(self):
        def check(value):
            pass

        declaration = field(default="x", max_length=5, validators=[check])

        assert (
            repr(declaration) == "field(default='x', max_length=5, validators=[check])"
        )


class TestIdentifier:
    def test_identifier_through_the_decorator_adds_no_id(self, test_domain):
        @test_domain.aggregate
        class Book:
            isbn: str = field(identifier=True, max_length=13)

        test_domain.init(traverse=False)

        assert id_field(Book).field_name == "isbn"
        assert "id" not in Book.__container_fields__

    def test_identifier_on_a_subclass_adds_no_id(self, test_domain):
        test_domain.register(Book)
        test_domain.init(traverse=False)

        assert id_field(Book).field_name == "isbn"
        assert "id" not in Book.__container_fields__

    def test_a_field_without_identifier_keeps_the_added_id(self, test_domain):
        test_domain.register(BookWithoutIdentifier)

        test_domain.init(traverse=False)

        assert id_field(BookWithoutIdentifier).field_name == "id"


# Every keyword that carries a type rule, a value that keyword accepts, and the
# types the keyword fits.
_RULES = {
    "max_length": (5, {str}),
    "min_length": (1, {str}),
    "pattern": (r"\d+", {str}),
    "sanitize": (True, {str}),
    "min_value": (0, {int, float, decimal.Decimal}),
    "max_value": (9, {int, float, decimal.Decimal}),
    "greater_than": (0, {int, float, decimal.Decimal}),
    "less_than": (9, {int, float, decimal.Decimal}),
    "precision": (5, {decimal.Decimal}),
    "scale": (2, {decimal.Decimal}),
}
# The keywords a field declares together with another one.
_PARTNERS = {"precision": {"scale": 2}, "scale": {"precision": 5}}
_TYPES = [str, int, float, bool, decimal.Decimal, OrderStatus]

_MISFITS = [
    pytest.param(keyword, tp, optional, id=f"{keyword}-{tp.__name__}-{optional}")
    for keyword, (_, fits) in _RULES.items()
    for tp in _TYPES
    if tp not in fits
    for optional in (False, True)
]
_FITS = [
    pytest.param(keyword, tp, optional, id=f"{keyword}-{tp.__name__}-{optional}")
    for keyword, (_, fits) in _RULES.items()
    for tp in _TYPES
    if tp in fits
    for optional in (False, True)
]


class TestFitCheck:
    @pytest.mark.parametrize(("keyword", "tp", "optional"), _MISFITS)
    def test_a_misfit_raises_naming_class_field_keyword_and_type(
        self, keyword, tp, optional
    ):
        annotation = tp | None if optional else tp
        value = _RULES[keyword][0]

        with pytest.raises(IncorrectUsageError) as exc:
            _declare("Widget", amount=(annotation, field(**{keyword: value})))

        message = str(exc.value)
        assert "Widget" in message
        assert "`amount`" in message
        assert f"`{keyword}`" in message
        assert tp.__name__ in message

    @pytest.mark.parametrize(("keyword", "tp", "optional"), _FITS)
    def test_a_fitting_keyword_builds_the_class(self, keyword, tp, optional):
        annotation = tp | None if optional else tp

        rules = {keyword: _RULES[keyword][0], **_PARTNERS.get(keyword, {})}

        cls = _declare("Widget", amount=(annotation, field(**rules)))

        assert "amount" in cls.__protean_field_meta__

    def test_min_value_on_str_names_every_part(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Person(Aggregate):
                name: str = field(min_value=1)

        message = str(exc.value)
        for part in ("Person", "name", "min_value", "str"):
            assert part in message

    @pytest.mark.parametrize(
        ("name", "annotation", "kwargs"),
        [
            ("count", int, {"max_length": 5}),
            ("count", int, {"precision": 3}),
            ("rate", float, {"scale": 2}),
            ("flag", bool, {"min_value": 0}),
            ("count", int, {"pattern": r"\d+"}),
            ("count", int, {"sanitize": True}),
            ("status", OrderStatus, {"max_length": 10}),
        ],
    )
    def test_named_misfits_raise(self, name, annotation, kwargs):
        with pytest.raises(IncorrectUsageError):
            _declare(**{name: (annotation, field(**kwargs))})

    def test_optional_annotations_take_their_rules(self):
        meta = Invoice.__protean_field_meta__
        assert meta["code"].max_length == 5
        assert meta["amount"].greater_than == 0

    def test_a_type_named_factory_keeps_its_behaviour(self, test_domain):
        _ready(test_domain, LegacyWithIntegerFactory)
        assert LegacyWithIntegerFactory(count=3).count == 3

    def test_unique_and_description_fit_any_type(self):
        assert Flags.__protean_field_meta__["flag"].unique is True


class TestTwoBoundsOnOneSide:
    @pytest.mark.parametrize(
        ("kwargs", "keywords"),
        [
            ({"min_value": 1, "greater_than": 0}, ("min_value", "greater_than")),
            ({"max_value": 5, "less_than": 6}, ("max_value", "less_than")),
        ],
    )
    def test_both_bounds_on_one_side_raise(self, kwargs, keywords):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare("Basket", count=(int, field(**kwargs)))

        message = str(exc.value)
        assert "Basket" in message
        assert "`count`" in message
        for keyword in keywords:
            assert f"`{keyword}`" in message

    def test_an_inclusive_and_an_exclusive_bound_on_opposite_sides_pass(
        self, test_domain
    ):
        _ready(test_domain, Basket)
        assert Basket(count=1).count == 1
        assert Basket(count=9).count == 9
        for bad in (0, 10):
            with pytest.raises(ValidationError):
                Basket(count=bad)


class TestExclusiveBounds:
    def test_the_bound_fails_and_the_next_value_passes(self, test_domain):
        _ready(test_domain, Line)
        line = Line(unit_price=decimal.Decimal("0.01"), count=9)
        assert line.unit_price == decimal.Decimal("0.01")
        assert line.count == 9

        with pytest.raises(ValidationError) as exc:
            Line(unit_price=decimal.Decimal(0), count=9)
        assert list(exc.value.messages) == ["unit_price"]

        with pytest.raises(ValidationError) as exc:
            Line(unit_price=decimal.Decimal(1), count=10)
        assert list(exc.value.messages) == ["count"]

    @pytest.mark.parametrize(
        ("tp", "bound", "inside"),
        [
            (int, 0, 1),
            (float, 0.5, 0.51),
            (decimal.Decimal, decimal.Decimal("0.5"), decimal.Decimal("0.51")),
        ],
    )
    def test_greater_than_per_type(self, test_domain, tp, bound, inside):
        cls = _ready(
            test_domain, _declare("Reading", value=(tp, field(greater_than=bound)))
        )

        assert cls(value=inside).value == inside
        with pytest.raises(ValidationError):
            cls(value=bound)

    @pytest.mark.parametrize(
        ("tp", "bound", "inside"),
        [
            (int, 10, 9),
            (float, 0.5, 0.49),
            (decimal.Decimal, decimal.Decimal("0.5"), decimal.Decimal("0.49")),
        ],
    )
    def test_less_than_per_type(self, test_domain, tp, bound, inside):
        cls = _ready(
            test_domain, _declare("Reading", value=(tp, field(less_than=bound)))
        )

        assert cls(value=inside).value == inside
        with pytest.raises(ValidationError):
            cls(value=bound)

    @pytest.mark.parametrize(
        ("name", "annotation", "kwargs", "key", "message"),
        [
            (
                "count",
                int,
                {"greater_than": float("inf")},
                "greater_than",
                "must be a finite number, not inf",
            ),
            (
                "ratio",
                float,
                {"less_than": float("nan")},
                "less_than",
                "must be a finite number, not nan",
            ),
        ],
    )
    def test_a_non_finite_bound_raises_keyed_on_its_keyword(
        self, name, annotation, kwargs, key, message
    ):
        with pytest.raises(ValidationError) as exc:
            _declare(**{name: (annotation, field(**kwargs))})

        assert exc.value.messages == {key: [message]}

    def test_resolved_field_reads_the_exclusive_bounds(self):
        price = Line.__container_fields__["unit_price"]
        count = Line.__container_fields__["count"]
        assert isinstance(price, ResolvedField)
        assert (price.greater_than, price.min_value) == (0, None)
        assert (count.less_than, count.max_value) == (10, None)


class TestSanitize:
    def test_an_unset_sanitize_follows_the_domain_setting(self):
        domain = Domain(
            name="FieldSanitizeOn", config={"field_defaults": {"sanitize": True}}
        )
        try:
            domain.register(ProfileWithUnsetSanitize)
            domain.init(traverse=False)

            with domain.domain_context():
                assert (
                    ProfileWithUnsetSanitize(bio="<script>x</script>").bio
                    == "&lt;script&gt;x&lt;/script&gt;"
                )
        finally:
            domain.close()

    def test_sanitize_false_wins_over_the_domain_setting(self):
        domain = Domain(
            name="FieldSanitizeOff", config={"field_defaults": {"sanitize": True}}
        )
        try:
            domain.register(ProfileWithSanitizeOff)
            domain.init(traverse=False)

            with domain.domain_context():
                assert (
                    ProfileWithSanitizeOff(bio="<script>x</script>").bio
                    == "<script>x</script>"
                )
        finally:
            domain.close()

    def test_sanitize_true_wins_with_no_domain_setting(self):
        domain = Domain(name="FieldSanitizeExplicit")
        try:
            domain.register(ProfileWithSanitizeOn)
            domain.init(traverse=False)

            with domain.domain_context():
                assert (
                    ProfileWithSanitizeOn(bio="<script>x</script>").bio
                    == "&lt;script&gt;x&lt;/script&gt;"
                )
        finally:
            domain.close()


class TestValueObjectRefusesIdentity:
    @pytest.mark.parametrize("keyword", ["unique", "identifier"])
    def test_a_subclass_refuses_the_keyword(self, keyword):
        with pytest.raises(IncorrectUsageError) as exc:

            class Money(ValueObject):
                currency: str = field(**{keyword: True})

        assert str(exc.value) == (
            f"Value Objects cannot contain fields marked '{keyword}' (field 'currency')"
        )

    @pytest.mark.parametrize("keyword", ["unique", "identifier"])
    def test_the_decorator_refuses_the_keyword(self, test_domain, keyword):
        with pytest.raises(IncorrectUsageError) as exc:

            @test_domain.value_object
            class Money:
                currency: str = field(**{keyword: True})

        assert str(exc.value) == (
            f"Value Objects cannot contain fields marked '{keyword}' (field 'currency')"
        )

    def test_a_field_without_them_builds(self):
        assert Money(currency="USD").currency == "USD"


class TestBoolBound:
    @pytest.mark.parametrize(
        "keyword", ["min_value", "max_value", "greater_than", "less_than"]
    )
    def test_a_bool_bound_raises(self, keyword):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare(count=(int, field(**{keyword: True})))

        assert str(exc.value) == (
            f"Field `count` of `Product` declares `{keyword}` as `True`. A bound "
            f"takes a number."
        )


class TestQuotedType:
    def test_a_rule_on_a_quoted_type_that_does_not_resolve_raises_naming_it(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Product(Aggregate):
                code: Optional["Later"] = field(max_length=3, default=None)  # noqa: F821

        assert str(exc.value) == (
            "Field `code` of `Product` declares `max_length`, and its annotation "
            "holds the quoted type `'Later'`. Write the type without quotes, so "
            "`max_length` can be checked against it."
        )

    def test_a_rule_on_a_quoted_type_that_resolves_is_checked_against_it(self):
        class Product(Aggregate):
            code: Optional["str"] = field(max_length=3, default=None)

        assert Product.__protean_field_meta__["code"].max_length == 3

        with pytest.raises(IncorrectUsageError, match="fits only"):

            class Stock(Aggregate):
                count: Optional["int"] = field(max_length=3, default=None)

    def test_a_keyword_that_fits_any_type_builds(self):
        assert (
            ProductWithQuotedType.__protean_field_meta__["code"].description == "Code"
        )
