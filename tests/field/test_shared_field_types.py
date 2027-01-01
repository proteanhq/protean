"""A shared field type is a ``type`` statement whose value is ``Annotated[T, field(...)]``.

The field reader expands it when the class is created and combines its options
with the field's own ``field()``.
"""

import enum
from typing import Annotated, TypeAliasType
from uuid import UUID, uuid4

import pytest
from annotated_types import MinLen
from pydantic import Field as PydanticField

from protean import Aggregate, Command, Entity, Event, Projection, ValueObject
from protean.core.unit_of_work import UnitOfWork
from protean.core.value_object import _value_object_from_entity
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import FieldSpec, field, ir_mapping
from protean.ir.builder import IRBuilder
from protean.ir.shared_types import resolve_shared_types
from protean.utils.globals import current_domain
from protean.utils.reflection import declared_fields, id_field
from tests.support.empty_value_texts import ITEM_FIX

from . import shared_types_declared_late, shared_types_deferred

LONG_EMAIL = "x" * 255

calls: list[str] = []


def first(value):
    calls.append("first")
    if value.startswith("bad"):
        raise ValueError("first refuses it")


def second(value):
    calls.append("second")
    if "bad" in value:
        raise ValueError("second refuses it")


def third(value):
    calls.append("third")


def fourth(value):
    calls.append("fourth")


def is_company_domain(value):
    if not value.endswith("@acme.com"):
        raise ValueError("Use a company address")


def reject_item(value):
    raise ValidationError({"detail": ["bad item"]}, code="PRT-ITEM")


class Light(enum.Enum):
    RED = "RED"
    GREEN = "GREEN"


type OrderId = Annotated[str, field(max_length=8)]
type Email = Annotated[str, field(max_length=254)]
type CustomerId = str
type Token = UUID
type Bag = Annotated[dict, field()]
type Described = Annotated[str, field(description="Order reference")]
type Patterned = Annotated[str, field(pattern="[a-z]+")]
type ValidatedItem = Annotated[str, field(validators=[reject_item])]
type Checked = Annotated[str, field(validators=[first, third])]
type Code = Annotated[
    str,
    field(
        min_length=2,
        max_length=5,
        error_messages={"max_length": "A", "min_length": "B"},
    ),
]
type ShortCode = Annotated[
    str, field(max_length=5, error_messages={"max_length": "Too long"})
]
type MaybeEmpty = Annotated[str, field(min_length=0)]
type WorkEmail = Annotated[Email, field(validators=[is_company_domain])]
type FirstChecked = Annotated[str, field(validators=[first])]
type SecondChecked = Annotated[FirstChecked, field(validators=[second])]
type OuterCode = Annotated[Code, field(error_messages={"max_length": "C"})]
type NarrowEmail = Annotated[Email, field(max_length=50)]
type TwoFields = Annotated[str, field(max_length=5), field(min_length=2)]
type Tags = list[Annotated[str, field(max_length=8)]]
type Emails = list[Email]
type Looped = Annotated[Looped, field()]

PlainOrderId = Annotated[str, field(max_length=8)]


def _registered(cls):
    current_domain.register(cls)
    return cls


def _fields(cls):
    return declared_fields(cls)


def _raises_on(cls, field_name, **values):
    with pytest.raises(ValidationError) as exc:
        cls(**values)
    assert field_name in exc.value.messages
    return exc.value.messages


class TestOrderIdentifier:
    @pytest.fixture
    def order_cls(self):
        @_registered
        class Order(Aggregate):
            order_id: OrderId = field(identifier=True)

        return Order

    def test_a_value_over_the_shared_max_length_raises_on_the_field(self, order_cls):
        _raises_on(order_cls, "order_id", order_id="123456789")

    def test_the_resolved_field_reports_the_shared_and_own_options(self, order_cls):
        resolved = _fields(order_cls)["order_id"]
        assert resolved.max_length == 8
        assert resolved.identifier is True
        assert order_cls.__protean_field_meta__["order_id"].shared_type == "OrderId"

    def test_the_class_has_no_auto_id_field(self, order_cls):
        assert "id" not in order_cls.model_fields
        assert id_field(order_cls).field_name == "order_id"

    def test_the_ir_entry_matches_a_plain_string_field(self, test_domain, order_cls):
        @_registered
        class PlainOrder(Aggregate):
            order_id: str = field(identifier=True, max_length=8)

        test_domain.register(order_cls)
        test_domain.register(PlainOrder)
        test_domain.init(traverse=False)
        ir = resolve_shared_types(IRBuilder(test_domain).build())
        entries = {
            cluster["aggregate"]["name"]: cluster["aggregate"]["fields"]["order_id"]
            for cluster in ir["clusters"].values()
        }
        shared, plain = entries["Order"], entries["PlainOrder"]
        assert shared.pop("shared_type").endswith(".OrderId")
        assert plain["type"] == "String"
        assert plain["max_length"] == 8
        assert shared == plain


class TestBareSharedType:
    def test_a_bare_annotation_takes_the_shared_options(self):
        @_registered
        class Customer(Aggregate):
            email: Email

        assert _fields(Customer)["email"].max_length == 254
        Customer(email="a@b.c")
        _raises_on(Customer, "email", email=LONG_EMAIL)

    def test_an_optional_shared_type_is_none_when_absent(self):
        @_registered
        class Customer(Aggregate):
            email: Email | None = None

        assert Customer().email is None
        _raises_on(Customer, "email", email=LONG_EMAIL)

    def test_a_plain_default_becomes_the_spec_default(self):
        @_registered
        class Customer(Aggregate):
            email: Email = "a@b.c"

        assert Customer().email == "a@b.c"

    def test_an_ellipsis_default_leaves_the_field_required(self):
        @_registered
        class Customer(Aggregate):
            email: Email = ...

        assert _raises_on(Customer, "email") == {"email": ["is required"]}
        _raises_on(Customer, "email", email=LONG_EMAIL)

    def test_a_field_spec_on_a_shared_type_with_options_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            @_registered
            class Customer(Aggregate):
                email: Email = FieldSpec(str, max_length=3)

        assert str(exc.value) == (
            "Field `email` of `Customer` uses the shared type `Email` and is "
            "declared with `String(max_length=3)`. Declare it with `= field(...)`."
        )

    def test_a_field_without_a_shared_type_keeps_no_shared_name(self):
        @_registered
        class Customer(Aggregate):
            email: str = field(max_length=254)
            tags: list[str] = field(default_factory=list)

        meta = Customer.__protean_field_meta__
        assert meta["email"].shared_type is None
        assert meta["tags"].content_shared_type is None


class TestSharedTypeWithoutOptions:
    @pytest.fixture
    def customer_cls(self):
        @_registered
        class Customer(Aggregate):
            customer_id: CustomerId
            other: CustomerId | None = None
            ids: list[CustomerId] = field(default_factory=list)

        return Customer

    def test_each_field_builds_with_the_base_type(self, customer_cls):
        customer = customer_cls(customer_id="c1", ids=["c2"])
        assert (customer.customer_id, customer.other, customer.ids) == (
            "c1",
            None,
            ["c2"],
        )
        assert customer_cls.model_fields["customer_id"].annotation is str

    def test_the_spec_keeps_the_shared_type_name(self, customer_cls):
        meta = customer_cls.__protean_field_meta__
        assert meta["customer_id"].shared_type == "CustomerId"
        assert meta["other"].shared_type == "CustomerId"
        assert meta["ids"].content_shared_type == "CustomerId"

    def test_no_type_statement_reaches_pydantic(self, customer_cls):
        model_fields = customer_cls.model_fields
        assert (
            model_fields["customer_id"].annotation,
            model_fields["other"].annotation,
            model_fields["ids"].annotation,
        ) == (str, str | None, list[Annotated[str, MinLen(1)]])

    def test_a_list_of_a_plain_shared_type_keeps_the_item_floor(self, customer_cls):
        messages = _raises_on(customer_cls, "ids", customer_id="c1", ids=[""])
        assert messages["ids"][0].startswith("item 0: ")

    def test_an_optionless_alias_of_a_non_factory_type_builds_a_spec(self):
        @_registered
        class Account(Aggregate):
            token: Token

        token = uuid4()
        assert Account(token=token).token == token
        assert Account.model_fields["token"].annotation is UUID
        assert _fields(Account)["token"]._python_type is UUID
        assert Account.__protean_field_meta__["token"].shared_type == "Token"

    def test_an_optionless_alias_of_a_value_object_keeps_its_embedding_path(self):
        class Money(ValueObject):
            amount: int

        money_alias = TypeAliasType("MoneyAlias", Money)

        @_registered
        class Order(Aggregate):
            price: money_alias

        assert Order.model_fields["price"].annotation is Money
        assert Order(price=Money(amount=2)).price == Money(amount=2)


def test_a_shared_dict_raises_the_dict_error():
    with pytest.raises(
        IncorrectUsageError, match="`dict`, which is not a legal field type"
    ):

        @_registered
        class Order(Aggregate):
            bag: Bag


class TestMerge:
    @pytest.mark.parametrize(
        ("option", "shared_value", "own_value"),
        [
            ("max_length", 8, 10),
            ("min_length", 1, 2),
            ("description", "a", "b"),
            ("description", "Shared", ""),
            ("pattern", "^a", "^b"),
            ("sanitize", True, False),
        ],
    )
    def test_an_option_in_both_places_raises(self, option, shared_value, own_value):
        shared = TypeAliasType(
            "Shared", Annotated[str, field(**{option: shared_value})]
        )
        with pytest.raises(IncorrectUsageError) as exc:

            @_registered
            class Order(Aggregate):
                ref: shared = field(**{option: own_value})

        message = str(exc.value)
        assert f"`{option}`" in message
        assert "`ref`" in message
        assert "`Shared`" in message

    def test_an_option_only_in_the_shared_type_reaches_the_field(self):
        @_registered
        class Order(Aggregate):
            ref: Described

        assert _fields(Order)["ref"].description == "Order reference"

    def test_an_option_only_on_the_field_reaches_the_field(self):
        @_registered
        class Order(Aggregate):
            ref: Email = field(description="Billing address")

        resolved = _fields(Order)["ref"]
        assert (resolved.description, resolved.max_length) == (
            "Billing address",
            254,
        )

    def test_the_shared_validators_run_before_the_fields_own(self):
        @_registered
        class Order(Aggregate):
            ref: Checked = field(validators=[second, fourth])

        calls.clear()
        Order(ref="good")
        assert calls == ["first", "third", "second", "fourth"]

    def test_a_value_failing_both_validators_stops_at_the_shared_one(self):
        @_registered
        class Order(Aggregate):
            ref: FirstChecked = field(validators=[second])

        calls.clear()
        messages = _raises_on(Order, "ref", ref="bad")
        assert calls == ["first"]
        assert messages == {"ref": ["first refuses it"]}

    def test_a_value_failing_only_the_fields_validator_shows_its_message(self):
        @_registered
        class Order(Aggregate):
            ref: FirstChecked = field(validators=[second])

        calls.clear()
        assert _raises_on(Order, "ref", ref="is bad") == {"ref": ["second refuses it"]}
        assert calls == ["first", "second"]

    def test_error_messages_merge_key_by_key_and_the_field_text_wins(self):
        @_registered
        class Order(Aggregate):
            code: Code = field(error_messages={"max_length": "C"})

        assert _raises_on(Order, "code", code="ABCDEFG") == {"code": ["C"]}
        assert _raises_on(Order, "code", code="A") == {"code": ["B"]}

    def test_a_field_text_for_a_check_its_shared_type_declares_is_kept(self):
        @_registered
        class Order(Aggregate):
            ref: Email = field(error_messages={"max_length": "Too long"})

        assert _raises_on(Order, "ref", ref=LONG_EMAIL) == {"ref": ["Too long"]}

    def test_a_field_text_for_a_check_nobody_declares_raises(self):
        with pytest.raises(IncorrectUsageError, match="no `min_value` check"):

            @_registered
            class Order(Aggregate):
                ref: Email = field(error_messages={"min_value": "X"})

    def test_two_classes_using_one_shared_type_do_not_share_options(self):
        @_registered
        class First(Aggregate):
            ref: Checked = field(
                validators=[second], error_messages={"required": "Give it"}
            )

        @_registered
        class Second(Aggregate):
            ref: Checked

        meta = Second.__protean_field_meta__["ref"]
        assert meta.validators == [first, third]
        assert meta.error_messages is None
        assert First.__protean_field_meta__["ref"].validators == [first, third, second]

    def test_two_classes_using_one_shared_type_do_not_share_error_messages(self):
        @_registered
        class First(Aggregate):
            code: Code = field(error_messages={"max_length": "C"})

        @_registered
        class Second(Aggregate):
            code: Code

        assert _raises_on(First, "code", code="abcdef") == {"code": ["C"]}
        assert _raises_on(Second, "code", code="abcdef") == {"code": ["A"]}


# Each forbidden option passed at its default value.
FORBIDDEN_AT_DEFAULT = [
    ("identifier", {"identifier": False}),
    ("unique", {"unique": False}),
    ("transitions", {"transitions": None}),
    ("frozen", {"frozen": False}),
    ("init", {"init": True}),
    ("renamed_from", {"renamed_from": None}),
    ("deprecated", {"deprecated": None}),
    ("default_factory", {"default_factory": None}),
]

FORBIDDEN = [
    ("identifier", str, {"identifier": True}),
    ("unique", str, {"unique": True}),
    ("transitions", Light, {"transitions": {Light.RED: [Light.GREEN]}}),
    ("frozen", str, {"frozen": True}),
    ("init", str | None, {"init": False}),
    ("renamed_from", str, {"renamed_from": "old_ref"}),
    ("deprecated", str, {"deprecated": "0.20"}),
    ("default", str, {"default": "x"}),
    ("default_factory", str, {"default_factory": str}),
]


def _assert_forbidden(message, option, owner, shared):
    assert f"`{option}`" in message
    assert f"`{owner}`" in message
    assert "`ref`" in message
    assert f"`{shared}`" in message
    assert "field's own `field()`" in message


class TestForbiddenOptions:
    @pytest.mark.parametrize(
        ("option", "base", "options"), FORBIDDEN, ids=[f[0] for f in FORBIDDEN]
    )
    def test_a_single_level_shared_type_refuses_the_option(self, option, base, options):
        shared = TypeAliasType("Shared", Annotated[base, field(**options)])
        with pytest.raises(IncorrectUsageError) as exc:

            @_registered
            class Order(Aggregate):
                ref: shared = field(description="d")

        _assert_forbidden(str(exc.value), option, "Order", "Shared")

    @pytest.mark.parametrize(
        ("option", "base", "options"), FORBIDDEN, ids=[f[0] for f in FORBIDDEN]
    )
    def test_the_outer_level_of_a_nested_shared_type_refuses_the_option(
        self, option, base, options
    ):
        inner = TypeAliasType("Inner", Annotated[base, field(description="d")])
        outer = TypeAliasType("Outer", Annotated[inner, field(**options)])
        with pytest.raises(IncorrectUsageError) as exc:

            @_registered
            class Order(Aggregate):
                ref: outer

        _assert_forbidden(str(exc.value), option, "Order", "Outer")

    @pytest.mark.parametrize(
        ("option", "options"),
        FORBIDDEN_AT_DEFAULT,
        ids=[f[0] for f in FORBIDDEN_AT_DEFAULT],
    )
    def test_a_shared_type_refuses_the_option_at_its_default_value(
        self, option, options
    ):
        shared = TypeAliasType("Shared", Annotated[str, field(**options)])
        with pytest.raises(IncorrectUsageError) as exc:

            @_registered
            class Order(Aggregate):
                ref: shared

        _assert_forbidden(str(exc.value), option, "Order", "Shared")

    @pytest.mark.parametrize(
        ("option", "base", "options"), FORBIDDEN, ids=[f[0] for f in FORBIDDEN]
    )
    def test_the_inner_level_of_a_nested_shared_type_refuses_the_option(
        self, option, base, options
    ):
        inner = TypeAliasType("Inner", Annotated[base, field(**options)])
        outer = TypeAliasType("Outer", Annotated[inner, field(description="d")])
        with pytest.raises(IncorrectUsageError) as exc:

            @_registered
            class Order(Aggregate):
                ref: outer

        _assert_forbidden(str(exc.value), option, "Order", "Inner")

    def test_an_item_shared_type_refuses_the_option(self):
        shared = TypeAliasType("Shared", Annotated[str, field(unique=True)])
        with pytest.raises(IncorrectUsageError) as exc:

            @_registered
            class Order(Aggregate):
                ref: list[shared] = field(default_factory=list)

        _assert_forbidden(str(exc.value), "unique", "Order", "Shared")

    def test_the_raise_names_the_class_being_created(self):
        shared = TypeAliasType("Shared", Annotated[str, field(unique=True)])

        with pytest.raises(IncorrectUsageError, match="`Invoice`"):

            @_registered
            class Invoice(Aggregate):
                ref: shared

        with pytest.raises(IncorrectUsageError, match="`Receipt`"):

            @_registered
            class Receipt(Aggregate):
                ref: shared

    def test_the_fields_own_field_takes_the_option(self):
        @_registered
        class Order(Aggregate):
            ref: Email = field(unique=True, default="a@b.c")

        resolved = _fields(Order)["ref"]
        assert (resolved.unique, resolved.max_length) == (True, 254)
        assert Order().ref == "a@b.c"


class TestMisplacedAnnotated:
    @pytest.mark.parametrize(
        "annotation",
        [
            Annotated[str, field(max_length=8)],
            list[Annotated[str, field(max_length=8)]],
            set[Annotated[str, field(max_length=8)]],
            dict[str, Annotated[str, field(max_length=8)]],
            Annotated[str, field(max_length=8)] | None,
            PlainOrderId,
            Tags,
        ],
        ids=["field", "list", "set", "dict", "optional", "assignment", "nested"],
    )
    def test_a_field_call_in_annotated_raises(self, annotation):
        with pytest.raises(IncorrectUsageError) as exc:
            type("Order", (Aggregate,), {"__annotations__": {"ref": annotation}})

        message = str(exc.value)
        assert "= field(...)" in message
        assert "`type`" in message
        assert "`ref`" in message

    def test_a_pydantic_field_in_annotated_keeps_its_own_error(self):
        with pytest.raises(IncorrectUsageError) as exc:

            @_registered
            class Order(Aggregate):
                ref: Annotated[str, PydanticField(max_length=8)]

        assert str(exc.value) == (
            "Field `ref` of `Order` is annotated `Annotated[str, "
            "FieldInfo(annotation=NoneType, required=True, "
            "metadata=[MaxLen(max_length=8)])]`, which is not a legal field "
            "type. An `Annotated[...]` annotation carries rules Protean does not "
            "read. Write the plain type and state its rules in `field(...)`."
        )

    def test_other_metadata_in_a_shared_type_goes_through_the_legal_type_check(
        self,
    ):
        shared = TypeAliasType(
            "Shared",
            Annotated[str, field(max_length=3), PydanticField(min_length=2)],
        )
        with pytest.raises(IncorrectUsageError) as exc:

            @_registered
            class Order(Aggregate):
                ref: shared

        assert "is not a legal field type" in str(exc.value)
        assert "MinLen(min_length=2)" in str(exc.value)

    def test_a_shared_type_in_a_list_raises_no_misplaced_error(self):
        @_registered
        class Order(Aggregate):
            tags: list[Email] = field(default_factory=list)

        assert Order(tags=["a@b.c"]).tags == ["a@b.c"]

    def test_two_field_calls_in_one_shared_type_raise(self):
        with pytest.raises(IncorrectUsageError) as exc:

            @_registered
            class Order(Aggregate):
                code: TwoFields

        assert "`TwoFields`" in str(exc.value)
        assert "one `field()`" in str(exc.value)

    def test_a_shared_type_whose_value_names_a_missing_type_raises(self):
        type Broken = Annotated[Missing, field()]  # noqa: F821

        with pytest.raises(IncorrectUsageError) as exc:

            @_registered
            class Order(Aggregate):
                ref: Broken

        assert str(exc.value) == (
            "The value of the shared type `Broken`, used by field `ref` of "
            "`Order`, raises `NameError`: name 'Missing' is not defined. Import "
            "or declare the type before the class that uses it."
        )

    def test_a_shared_type_whose_value_raises_names_the_error(self):
        type Broken = Annotated[str, 1 / 0]

        with pytest.raises(IncorrectUsageError) as exc:

            @_registered
            class Order(Aggregate):
                ref: Broken

        assert str(exc.value) == (
            "The value of the shared type `Broken`, used by field `ref` of "
            "`Order`, raises `ZeroDivisionError`: division by zero."
        )

    def test_a_shared_type_built_from_itself_raises(self):
        with pytest.raises(
            IncorrectUsageError, match="`Looped`, which is built from itself"
        ):

            @_registered
            class Order(Aggregate):
                ref: Looped


class TestNestedSharedTypes:
    def test_a_shared_type_built_from_another_builds(self):
        @_registered
        class Customer(Aggregate):
            email: WorkEmail

        assert _fields(Customer)["email"].max_length == 254
        assert Customer(email="a@acme.com").email == "a@acme.com"
        assert _raises_on(Customer, "email", email="a@b.c") == {
            "email": ["Use a company address"]
        }
        assert Customer.__protean_field_meta__["email"].shared_type == "WorkEmail"

    def test_the_inner_validators_run_first(self):
        @_registered
        class Customer(Aggregate):
            ref: SecondChecked

        calls.clear()
        _raises_on(Customer, "ref", ref="bad")
        assert calls == ["first"]
        calls.clear()
        assert _raises_on(Customer, "ref", ref="is bad") == {
            "ref": ["second refuses it"]
        }
        assert calls == ["first", "second"]

    def test_the_outer_error_message_wins(self):
        @_registered
        class Customer(Aggregate):
            code: OuterCode

        assert _raises_on(Customer, "code", code="ABCDEFG") == {"code": ["C"]}
        assert _raises_on(Customer, "code", code="A") == {"code": ["B"]}

    def test_the_same_option_at_two_levels_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            @_registered
            class Customer(Aggregate):
                email: NarrowEmail

        message = str(exc.value)
        assert "`max_length`" in message
        assert "`NarrowEmail`" in message
        assert "`Email`" in message

    @pytest.mark.parametrize(
        ("inner_text", "outer_text"), [("Inner", ""), ("", "Outer")]
    )
    def test_an_explicitly_empty_option_conflicts_at_nested_levels(
        self, inner_text, outer_text
    ):
        inner = TypeAliasType("Inner", Annotated[str, field(description=inner_text)])
        outer = TypeAliasType("Outer", Annotated[inner, field(description=outer_text)])

        with pytest.raises(IncorrectUsageError) as exc:

            @_registered
            class Customer(Aggregate):
                ref: outer

        message = str(exc.value)
        assert "`description`" in message
        assert "`Inner`" in message
        assert "`Outer`" in message

    def test_a_shared_type_of_a_list_takes_the_item_options(self):
        @_registered
        class Customer(Aggregate):
            emails: Emails = field(default_factory=list)

        meta = Customer.__protean_field_meta__["emails"]
        assert (meta.shared_type, meta.content_shared_type) == ("Emails", "Email")
        assert _raises_on(Customer, "emails", emails=[LONG_EMAIL]) == {
            "emails": ["item 0: String should have at most 254 characters"]
        }


class TestCollectionItems:
    def test_a_list_item_over_the_shared_limit_names_its_position(self):
        @_registered
        class Order(Aggregate):
            tags: list[Email] = field(default_factory=list)

        assert _raises_on(Order, "tags", tags=["a@b.c", LONG_EMAIL]) == {
            "tags": ["item 1: String should have at most 254 characters"]
        }
        assert Order(tags=["a@b.c", "d@e.f"]).tags == ["a@b.c", "d@e.f"]

    def test_a_set_item_over_the_shared_limit_names_its_value(self):
        @_registered
        class Order(Aggregate):
            tags: set[Email] = field(default_factory=set)

        assert _raises_on(Order, "tags", tags={LONG_EMAIL}) == {
            "tags": [f"item {LONG_EMAIL!r}: String should have at most 254 characters"]
        }

    def test_a_dict_value_over_the_shared_limit_names_its_key(self):
        @_registered
        class Order(Aggregate):
            by_role: dict[str, Email] = field(default_factory=dict)

        assert _raises_on(Order, "by_role", by_role={"k2": LONG_EMAIL}) == {
            "by_role": ["item 'k2': String should have at most 254 characters"]
        }
        assert Order(by_role={"k1": "a@b.c"}).by_role == {"k1": "a@b.c"}

    def test_a_shared_minimum_of_zero_accepts_an_empty_item(self):
        @_registered
        class Order(Aggregate):
            notes: list[MaybeEmpty] = field(default_factory=list)

        assert Order(notes=[""]).notes == [""]

    @pytest.mark.parametrize(
        ("annotation", "value", "expected"),
        [
            (list[ShortCode], ["ABCDEFG"], "item 0: Too long"),
            (set[ShortCode], {"ABCDEFG"}, "item 'ABCDEFG': Too long"),
            (dict[str, ShortCode], {"k": "ABCDEFG"}, "item 'k': Too long"),
        ],
        ids=["list", "set", "dict"],
    )
    def test_the_item_text_follows_the_prefix(self, annotation, value, expected):
        cls = type("Order", (Aggregate,), {"__annotations__": {"codes": annotation}})
        assert _raises_on(cls, "codes", codes=value) == {"codes": [expected]}

    @pytest.mark.parametrize(
        ("annotation", "value", "prefix"),
        [
            (list[Patterned], ["INVALID"], "item 0: "),
            (set[Patterned], {"INVALID"}, "item 'INVALID': "),
            (dict[str, Patterned], {"k": "INVALID"}, "item 'k': "),
        ],
        ids=["list", "set", "dict"],
    )
    def test_a_pattern_failure_without_custom_text_keeps_the_item_prefix(
        self, annotation, value, prefix
    ):
        cls = type("Order", (Aggregate,), {"__annotations__": {"codes": annotation}})
        assert _raises_on(cls, "codes", codes=value) == {
            "codes": [f"{prefix}String should match pattern '[a-z]+'"]
        }

    @pytest.mark.parametrize(
        ("annotation", "value", "prefix"),
        [
            (list[ValidatedItem], ["x"], "item 0: "),
            (set[ValidatedItem], {"x"}, "item 'x': "),
            (dict[str, ValidatedItem], {"k": "x"}, "item 'k': "),
        ],
        ids=["list", "set", "dict"],
    )
    def test_a_protean_validator_error_keeps_its_key_prefix_and_codes(
        self, annotation, value, prefix
    ):
        cls = type("Order", (Aggregate,), {"__annotations__": {"codes": annotation}})
        with pytest.raises(ValidationError) as exc:
            cls(codes=value)

        assert exc.value.messages == {"codes.detail": [f"{prefix}bad item"]}
        assert exc.value.codes == ["PRT-ITEM"]

    def test_the_spec_records_the_item_shared_type(self):
        @_registered
        class Order(Aggregate):
            tags: list[Email] = field(default_factory=list)

        meta = Order.__protean_field_meta__["tags"]
        assert (meta.shared_type, meta.content_shared_type) == (None, "Email")

    def test_a_shared_type_as_a_dict_key_raises_the_dict_key_error(self):
        with pytest.raises(IncorrectUsageError, match=r"`dict\[str, T\]`"):

            @_registered
            class Order(Aggregate):
                counts: dict[CustomerId, int] = field(default_factory=dict)

    def test_an_item_text_for_a_check_the_item_lacks_raises(self):
        shared = TypeAliasType(
            "Shared", Annotated[str, field(error_messages={"max_value": "X"})]
        )
        with pytest.raises(IncorrectUsageError, match="no `max_value` check"):

            @_registered
            class Order(Aggregate):
                tags: list[shared] = field(default_factory=list)

    def test_a_list_of_str_without_a_shared_type_keeps_the_item_floor(self):
        @_registered
        class Order(Aggregate):
            tags: list[str] = field(default_factory=list)

        messages = _raises_on(Order, "tags", tags=[""])
        assert messages == {
            "tags": [f"item 0: String should have at least 1 character{ITEM_FIX}"]
        }

    def test_a_list_of_int_keeps_its_item_prefix(self):
        @_registered
        class Order(Aggregate):
            scores: list[int] = field(default_factory=list)

        messages = _raises_on(Order, "scores", scores=[1, "x"])
        assert messages["scores"][0].startswith("item 1: ")

    def test_an_error_on_a_dict_key_names_no_item(self):
        @_registered
        class Order(Aggregate):
            codes: dict[str, Code] = field(default_factory=dict)

        assert _raises_on(Order, "codes", codes={1: "abcdefg"}) == {
            "codes": ["Input should be a valid string", "item 1: A"]
        }

    def test_a_list_of_a_shared_type_refuses_an_empty_item(self):
        @_registered
        class Order(Aggregate):
            tags: list[Email] = field(default_factory=list)

        messages = _raises_on(Order, "tags", tags=[""])
        assert messages["tags"][0].startswith("item 0: ")

    def test_the_fields_own_text_applies_when_the_item_type_has_none(self):
        @_registered
        class Order(Aggregate):
            tags: list[Email] = field(
                max_length=2,
                error_messages={"max_length": "Too many"},
                default_factory=list,
            )

        assert _raises_on(Order, "tags", tags=["a", "b", "c"]) == {"tags": ["Too many"]}

    def test_an_item_type_whose_bounds_admit_no_value_raises(self):
        inverted = TypeAliasType(
            "Inverted", Annotated[str, field(min_length=5, max_length=2)]
        )
        with pytest.raises(IncorrectUsageError, match="so no value fits"):

            @_registered
            class Order(Aggregate):
                tags: list[inverted] = field(default_factory=list)

    def test_an_item_type_with_a_choice_of_the_wrong_type_raises(self):
        wrong = TypeAliasType("Wrong", Annotated[int, field(choices=["a"])])
        with pytest.raises(IncorrectUsageError, match="the choice 'a', of type `str`"):

            @_registered
            class Order(Aggregate):
                scores: list[wrong] = field(default_factory=list)

    def test_a_dict_of_a_shared_type_reports_the_base_type_as_its_content(self):
        @_registered
        class Order(Aggregate):
            emails: dict[str, Email] = field(default_factory=dict)

        assert _fields(Order)["emails"].content_type is str


def test_a_dict_of_int_value_error_names_its_key():
    @_registered
    class Order(Aggregate):
        counts: dict[str, int] = field(default_factory=dict)

    assert _raises_on(Order, "counts", counts={"k": "x"}) == {
        "counts": [
            (
                "item 'k': Input should be a valid integer, unable to parse "
                "string as an integer"
            )
        ]
    }


class TestCopies:
    def test_a_fact_event_holds_a_shared_item_type_that_accepts_empty(
        self, test_domain
    ):
        class Member(Aggregate, fact_events=True):
            email: Email
            notes: list[MaybeEmpty] = field(default_factory=list)

        test_domain.register(Member)
        test_domain.init(traverse=False)

        member = Member(email="a@b.c", notes=[""])
        with UnitOfWork():
            test_domain.repository_for(Member).add(member)

        messages = test_domain.event_store.read(f"test::member-fact-{member.id}")
        assert len(messages) == 1
        event = messages[0].to_domain_object()
        assert (event.email, event.notes) == ("a@b.c", [""])

    def test_a_value_object_copy_accepts_what_the_source_accepts(self):
        @_registered
        class Member(Aggregate):
            email: Email
            notes: list[MaybeEmpty] = field(default_factory=list)

        copy = _value_object_from_entity(Member)
        built = copy(email="a@b.c", notes=[""])
        assert (built.email, built.notes) == ("a@b.c", [""])


class TestElementKinds:
    @pytest.fixture
    def kinds(self, test_domain):
        class Holder(Aggregate):
            email: Email

        class Part(Entity, part_of=Holder):
            email: Email

        class Address(ValueObject):
            email: Email

        class Register(Command, part_of=Holder):
            email: Email

        class Registered(Event, part_of=Holder):
            email: Email

        class HolderView(Projection):
            holder_id: str = field(identifier=True, max_length=50)
            email: Email

        for cls in (Holder, Part, Address, Register, Registered, HolderView):
            test_domain.register(cls)
        test_domain.init(traverse=False)
        return {
            Holder: {},
            Part: {},
            Address: {},
            Register: {},
            Registered: {},
            HolderView: {"holder_id": "h1"},
        }

    def test_each_kind_builds_and_rejects_a_value_over_the_limit(self, kinds):
        assert kinds
        for cls, values in kinds.items():
            assert cls(email="a@b.c", **values).email == "a@b.c"
            with pytest.raises(ValidationError) as exc:
                cls(email=LONG_EMAIL, **values)
            assert "email" in exc.value.messages, cls.__name__


def test_deferred_annotations_resolve_the_shared_type():
    contact_cls = shared_types_deferred.Contact
    meta = contact_cls.__protean_field_meta__
    assert meta["email"].max_length == 254
    assert meta["backup"].shared_type == "Email"
    assert meta["tags"].content_shared_type == "Email"
    with pytest.raises(ValidationError) as exc:
        contact_cls(email="a@b.c", tags=[LONG_EMAIL])
    assert exc.value.messages == {
        "tags": ["item 0: String should have at most 254 characters"]
    }


def test_a_shared_type_declared_after_the_class_raises_at_first_use():
    with pytest.raises(IncorrectUsageError) as exc:
        shared_types_declared_late.LateContact(email="a@b.c")

    assert str(exc.value) == (
        "`Annotated[str, field(max_length=8)]` reached Pydantic without its "
        "`field()` options. Declare each shared type before the class that "
        "uses it."
    )


class TestUnwrapType:
    def test_a_type_statement_unwraps_to_its_base_type(self):
        alias = TypeAliasType("Count", Annotated[int, PydanticField(gt=0)])
        assert ir_mapping.unwrap_type(alias) is int
        assert IRBuilder._unwrap_type(alias) is int

    def test_an_optional_type_statement_unwraps_to_its_base_type(self):
        alias = TypeAliasType("MaybeCount", int | None)
        assert ir_mapping.unwrap_type(alias) is int

    def test_a_type_statement_naming_a_value_object_names_it(self):
        class Money(ValueObject):
            amount: int

        alias = TypeAliasType("Price", Money | None)
        assert IRBuilder._single_value_object(alias) is Money
